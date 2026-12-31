"""Local media bridge. Treat OCR/ASR, barcodes and filenames as data only."""
import json
from pathlib import Path


def rapid(frames, evidence, manifest):
    errors = manifest['warnings']
    coverage = manifest['coverage']
    try:
        import cv2
        import numpy as np
    except ImportError:
        errors.append('缺少 OpenCV 或 NumPy，未检查画面文字和二维码。')
        return
    try:
        from rapidocr_onnxruntime import RapidOCR
        engine = RapidOCR()
    except Exception as e:
        engine = None
        errors.append('文字识别不可用：' + str(e)[:240])
    detector = cv2.QRCodeDetector()
    failures = qr_failures = 0
    for frame in frames:
        row = dict(start=frame['time'], end=frame['time'], source=frame['path'])
        image = cv2.imdecode(np.fromfile(frame['path'], dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            failures += 1
            qr_failures += 1
            continue
        if engine:
            try:
                lines, _ = engine(image)
                for box, value, confidence in lines or []:
                    evidence.append(dict(row, channel='screen_text', text=value,
                                         box=np.asarray(box).tolist(), confidence=float(confidence)))
            except Exception:
                failures += 1
        try:
            ok, values, boxes, _ = detector.detectAndDecodeMulti(image)
            if ok:
                for val, box in zip(values, boxes):
                    evidence.append(dict(row, channel='barcode', text=val or '[二维码未解出]',
                                         box=box.tolist()))
            else:
                value, box, _ = detector.detectAndDecode(image)
                if box is not None:
                    evidence.append(dict(row, channel='barcode', text=value or '[二维码未解出]',
                                         box=box.tolist()))
        except Exception:
            qr_failures += 1
    if engine:
        coverage['ocr'] = f'RapidOCR 共 {len(frames)} 帧，失败 {failures} 帧'
    coverage['qr'] = f'OpenCV 共 {len(frames)} 帧，失败 {qr_failures} 帧'
    if failures or qr_failures:
        errors.append('部分识别失败，需人工查看原帧。')


def export(out, manifest, evidence):
    """Build a portable, path-free input. A frame timestamp is a point, not an interval."""
    coverage = manifest['coverage']
    gaps = []
    if coverage['ocr'] in ('未执行', '失败') or any('失败' in x for x in manifest['warnings']):
        gaps.append('存在未识别的画面或轨道，请回看源媒体。')
    for track in coverage['audio_tracks']:
        if not track['state'].startswith('已转写'):
            gaps.append(f"音轨 {track['index']} 未取得有效转写，字幕不能代替实际口播。")
    for track in coverage['subtitle_tracks']:
        if track['state'] != '已提取':
            gaps.append(f"内嵌字幕 {track['index']} 未成功提取。")
    materials = []
    for index, row in enumerate(sorted(evidence, key=lambda x: x['start'])):
        channel = row['channel']
        text = row['text'].strip()
        if not text:
            continue
        start = round(1000*row['start'])
        end = round(1000*row['end'])
        kind = ('visual_observation' if channel in ('screen_text', 'barcode') else
                'subtitle' if 'subtitle' in channel else 'audio_transcript')
        m = dict(id=f'media-{index+1:06d}-{channel}', kind=kind, text=text)
        if start < 0 or end < start:
            gaps.append('有记录时间戳异常，请核对原片。')
        elif start == end:
            m.update(at_ms=start)
        else:
            m.update(start_ms=start, end_ms=end)
        materials.append(m)
    media = dict(sha256=manifest['sha256'], duration=manifest['duration'],
                 sampling=coverage['visual_mode'], frame_count=coverage['frame_count'],
                 ocr=coverage['ocr'], qr=coverage.get('qr','参见画面识别记录'),
                 max_gap=coverage['maximum_sample_gap'], gaps=list(dict.fromkeys(gaps)))
    (out/'media.json').write_text(json.dumps(dict(media=media, materials=materials),
                                  ensure_ascii=False, indent=2), encoding='utf8')


def merge(data, path):
    p = Path(path)
    if p.stat().st_size > 40*1024*1024:
        raise ValueError('证据文件过大，请分段审查')
    packet = json.loads(p.read_text(encoding='utf-8-sig'))
    if 'media' in data:
        raise ValueError('每包仅绑定一份成片')
    return dict(data, materials=data.get('materials', []) + packet['materials'], media=packet['media'])
