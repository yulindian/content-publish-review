"""On-demand review stages. Discovery never selects or modifies a project."""
import hashlib
import re
from pathlib import Path

from media_input import rapid


MODES = {'script': '口播稿', 'cover': '封面', 'video': '成片', 'release': '发布前综合审核'}
AREAS = {
    'script': ['口播主张与依据', '互动条件与去向'],
    'cover': ['封面原图与文字'],
    'video': ['实际声音', '字幕', '原帧抽查', '音画一致性'],
}
AREAS['release'] = (AREAS['cover'] + AREAS['video'] +
                    ['正文与标签', '置顶评论', '标题封面与成片兑现', 'AI 使用与发布声明'])
OPTIONAL = {'实际声音', '字幕', '正文与标签', '置顶评论'}


def discover(root, mode):
    """List direct delivery files only. A changed file date does not prove approval."""
    root = Path(root).expanduser().resolve(strict=True)
    index = '00-项目信息与发布文案.md'
    projects = [root] if (root/index).is_file() else sorted(root.iterdir(), reverse=True)
    rows = []
    for project in projects:
        if not project.is_dir() or project.resolve() != project:
            continue
        info = project/index
        if not info.is_file() or info.resolve().parent != project:
            continue
        delivery = project/'04-成品交付'

        def files(folder, pattern):
            if not folder.is_dir() or not folder.resolve().is_relative_to(project):
                return []
            return [p.relative_to(project).as_posix() for p in sorted(folder.iterdir())
                    if re.fullmatch(pattern, p.name, re.I) and p.is_file()
                    and p.resolve().is_relative_to(project) and p.stat().st_size]

        items = {
            'script': files(project, r'01-口播稿\.(md|txt)') +
                      files(project/'01-口播稿', r'(01-口播稿|.*(?:重录.*实录|定稿|终稿))\.(md|txt)'),
            'cover': files(delivery/'封面', r'.+\.(png|jpe?g|webp)'),
            'video': files(delivery, r'.+\.(mp4|mov|mkv|m4v)'),
            'copy': files(delivery/'发布文案', r'.+-发布文案\.(md|txt)'),
        }
        if not (any(items.values()) if mode == 'release' else items[mode]):
            continue
        with info.open(encoding='utf-8-sig', errors='replace') as f:
            excerpt = f.read(16384)
        cues = [line[:240] for line in excerpt.splitlines()
                if re.search('定稿|重录|为准|待发布|已发布|交付记录|历史参考', line)]
        rows.append(dict(project=project.name, files=items, cues=cues[:8],
                         multiple=[k for k, v in items.items() if k != 'copy' and len(v) > 1]))
    return dict(root=str(root), mode=mode, candidates=rows)


def fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def attach_assets(data, mode, cover=None, video=None, note=None, ocr=False):
    """Bind real files. Never treat OCR text as a visual inspection."""
    if not mode:
        if cover or video or note or ocr:
            raise ValueError('绑定原件请指定 --mode')
        return None
    if mode == 'release' and len(data['platforms']) != 1:
        raise ValueError('发布前请逐平台准备，每包一个平台，避免混用标题、封面或标签')
    if not data.get('platforms'):
        raise ValueError('请指定 --platform')
    if (cover or note or ocr) and mode not in ('cover', 'release'):
        raise ValueError('封面原件仅用于 cover 或 release')
    if (video or 'media' in data) and mode not in ('video', 'release'):
        raise ValueError('成片证据仅用于 video 或 release')
    if (note or ocr) and not cover:
        raise ValueError('封面观察或识别必须关联 --cover 原图')
    result = dict(mode=mode, assets={}, warnings=[])
    if video:
        digest = fingerprint(video)
        if 'media' in data and digest != data['media']['sha256']:
            raise ValueError('成片与提取证据版本不符，请重新提取')
        result['assets']['video'] = digest
    if cover:
        image = Path(cover).resolve(strict=True)
        if image.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp') or not image.stat().st_size:
            raise ValueError('请提供非空 PNG、JPEG 或 WebP 封面')
        result['assets']['cover'] = fingerprint(image)
        result['cover_observed'] = bool(note and note.strip())
        materials = data.setdefault('materials', [])
        if note:
            materials.append(dict(id='cover-note', kind='visual_observation', text=note))
        if ocr or not note:
            evidence = []
            manifest = dict(warnings=result['warnings'], coverage={'ocr': '未执行', 'qr': '未执行'})
            rapid([dict(time=0, path=str(image))], evidence, manifest)
            result['recognition'] = manifest['coverage']
            for i, row in enumerate(evidence):
                if row['text'].strip():
                    kind = 'cover_text' if row['channel'] == 'screen_text' else 'visual_observation'
                    materials.append(dict(id=f"cover-{i}-{row['channel']}", kind=kind, text=row['text']))
        if not materials:
            raise ValueError('未提取到封面文字。查看原图后用 --cover-note 补充实际观察')
    return result


def required_gaps(bundle):
    stage = bundle.get('workflow')
    if not stage:
        return []
    mode, data = stage['mode'], bundle['input']
    kinds = {m['kind'] for m in data['materials']}
    gaps = []
    if mode == 'script' and not kinds.intersection({'script', 'audio_transcript', 'subtitle'}):
        gaps.append(('口播稿', '缺少口播稿、实录或字幕'))
    if mode in ('cover', 'release'):
        if 'cover' not in stage['assets']:
            gaps.append(('封面原图', '未绑定封面原图，文字不能代替画面'))
        elif not stage.get('cover_observed'):
            gaps.append(('封面观察', '仅识别文字不能证明画面已核，请查看原图并补充 --cover-note'))
        gaps.extend(('封面识别', warning) for warning in stage['warnings'])
    if mode in ('video', 'release'):
        if 'media' not in data:
            gaps.append(('成片证据', '未提取成片证据，原稿或字幕不能代替成片'))
        if 'video' not in stage['assets']:
            gaps.append(('成片版本', '未用 --video 核对本次原片指纹'))
    if mode == 'release' and 'title' not in kinds:
        gaps.append(('发布标题', '缺少该平台选定的标题'))
    if mode == 'release':
        usage = data['ai_usage']
        if any(usage[key] == 'unknown' for key in ('image', 'audio', 'video')):
            gaps.append(('AI 使用', '尚未核实图片、声音或视频的生成合成使用情况'))
        if usage['declaration'] == 'unknown' and 'yes' in usage.values():
            gaps.append(('发布声明', '存在生成合成材料，尚未核实实际声明状态'))
    return [dict(area=k, reason=v) for k, v in gaps]


def template(mode):
    return {area: dict(status='pending', note='') for area in AREAS[mode]}


def stage_results(bundle, analysis):
    stage = bundle.get('workflow')
    if not stage:
        if 'workflow_checks' in analysis:
            raise ValueError('此包未指定审核模式')
        return [], []
    areas = AREAS[stage['mode']]
    checks = analysis.get('workflow_checks', {})
    if not isinstance(checks, dict) or set(checks) != set(areas):
        raise ValueError('请逐项记录本轮 workflow_checks')
    gaps, records = required_gaps(bundle), []
    kinds = {m['kind'] for m in bundle['input']['materials']}
    evidence = {'实际声音': ({'audio_transcript'}, '未提供实际音轨转写，字幕不能代替声音'),
                '正文与标签': ({'body', 'caption', 'tags'}, '缺少该平台正文与标签材料'),
                '置顶评论': ({'pinned_comment'}, '缺少该平台置顶评论材料')}
    for area in areas:
        item = checks[area]
        if not isinstance(item, dict) or set(item) != {'status', 'note'}:
            raise ValueError('无效专项检查记录')
        status, note = item['status'], item['note']
        if status not in ('checked', 'pending') and not (status == 'not_applicable' and area in OPTIONAL):
            raise ValueError('无效专项状态：' + area)
        if not isinstance(note, str) or (analysis['analysis_complete'] and not note.strip()):
            raise ValueError('请说明实际查验依据或缺口：' + area)
        if status == 'not_applicable' and area in evidence and evidence[area][0] & kinds:
            raise ValueError('材料已提供，请核对：' + area)
        if status == 'checked' and area in evidence and not evidence[area][0] & kinds:
            gaps.append(dict(area=area, reason=evidence[area][1]))
        elif status == 'pending':
            gaps.append(dict(area=area, reason=note or '尚未审阅'))
        else:
            records.append(area + ('（不适用）' if status == 'not_applicable' else '') + ' · ' + note)
    return gaps, records


def changes(before, after):
    """Only suggest a scope. No verdicts or approval flags are inherited."""
    def snapshot(b):
        data = b['input']
        state = {k: v for k, v in data.items() if k != 'materials'}
        state['account_config'] = b.get('account', {}).get('config_sha256')
        for row in data['materials']:
            state.setdefault('material.' + row['kind'], []).append(row)
        if 'workflow' in b:
            stage = b['workflow']
            state['mode'] = stage['mode']
            state['video'] = stage['assets'].get('video')
            state['material.cover'] = {**stage, 'assets': stage['assets'].get('cover')}
        for key in ('rules', 'sources', 'rules_version', 'max_source_age_days', 'tool_version', 'checklist'):
            state[key] = b.get(key)
        return state
    a, b = snapshot(before), snapshot(after)
    changed = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    return dict(changed=changed, review='full' if any(not k.startswith('material.') for k in changed)
                else 'changed_and_consistency' if changed else 'verify_freshness')
