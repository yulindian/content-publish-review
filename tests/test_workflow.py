"""On-demand workflow tests with temporary, synthetic projects."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_core import analysis, registries
import review_core as core
import workflow
from report_renderer import render_html, render_markdown

CLI = Path(__file__).resolve().parents[1]/'scripts/review.py'


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = dict(platforms=['xiaohongshu'], materials=[
            dict(kind='script', id='script', text='第一步先准备材料。')])

    def prepare(self, mode, **options):
        stage = workflow.attach_assets(self.data, mode, **options)
        b = core.prepare_bundle(self.data, *registries())
        b['workflow'] = stage
        b['bundle_sha256'] = core.bundle_digest(b)
        a = analysis(b)
        a['unchecked'] = []
        a['workflow_checks'] = workflow.template(mode)
        for item in a['workflow_checks'].values():
            item.update(status='checked', note='测试依据')
        return b, a

    def run_cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(CLI), *map(str, args)],
                              cwd=self.root, capture_output=True, text=True, encoding='utf8')
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc.stdout

    def test_discovery_separates_deliveries_from_candidates(self):
        for name in ('项目甲', '项目乙'):
            p = self.root/name
            d = p/'04-成品交付'
            (d/'候选').mkdir(parents=True)
            (d/'候选/样片.mp4').write_bytes(b'x')
            (p/'00-项目信息与发布文案.md').write_text('后续以重录为准', encoding='utf8')
            (p/'01-口播稿.md').write_text('draft')
        (p/'01-口播稿').mkdir()
        (p/'01-口播稿/重录实录.md').write_text('second')
        (d/'交付.mp4').write_bytes(b'y')
        rows = json.loads(self.run_cli('discover', '--root', self.root, '--mode', 'video'))['candidates']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['multiple'], ['script'])
        self.assertEqual(rows[0]['files']['video'], ['04-成品交付/交付.mp4'])
        self.assertEqual(len(workflow.discover(self.root, 'script')['candidates']), 2)

    def test_stage_checks_and_unchanged_inputs(self):
        b, a = self.prepare('script')
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'no_obvious_issue')
        self.assertEqual(workflow.changes(b, copy.deepcopy(b))['review'], 'verify_freshness')
        a['workflow_checks']['互动条件与去向']['status'] = 'pending'
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'needs_evidence')
        a['workflow_checks'].clear()
        with self.assertRaises(ValueError):
            core.build_report(b, a)

    def test_text_alone_cannot_complete_media_review(self):
        for mode in ('cover', 'video', 'release'):
            with self.subTest(mode=mode):
                b, a = self.prepare(mode)
                report = core.build_report(b, a)
                self.assertEqual(report['summary']['status'], 'needs_evidence')
                self.assertTrue(report['coverage']['unchecked'])

    def test_platform_specific_release(self):
        self.data['platforms'].append('douyin')
        with self.assertRaises(ValueError):
            self.prepare('release')

    def test_media_must_match(self):
        path = self.root/'edit.mp4'
        path.write_bytes(b'new edit')
        self.data['media'] = dict(sha256='a'*64)
        with self.assertRaisesRegex(ValueError, '版本不符'):
            self.prepare('video', video=path)

    def test_subtitles_cannot_replace_speech(self):
        path = self.root/'edit.mp4'
        path.write_bytes(b'edit')
        self.data['media'] = dict(sha256=workflow.fingerprint(path), duration=5, frame_count=10,
                                  sampling='sample', ocr='ok', qr='ok', max_gap=0.5, gaps=[])
        self.data['materials'].append(dict(id='subs', kind='subtitle', text='字幕'))
        b, a = self.prepare('video', video=path)
        report = core.build_report(b, a)
        self.assertEqual(report['summary']['status'], 'needs_evidence')
        self.assertIn('实际声音', render_markdown(report))

    def test_ocr_alone_does_not_verify_image(self):
        image = self.root/'cover.png'
        image.write_bytes(b'mocked image')
        def fake_ocr(frames, evidence, manifest):
            evidence.extend([dict(channel='screen_text', text='OCR'), dict(channel='barcode', text='code')])
        with patch('workflow.rapid', fake_ocr):
            b, a = self.prepare('cover', cover=image)
        report = core.build_report(b, a)
        self.assertIn('barcode', [m['category'] for m in b['context_leads']])
        self.assertEqual(report['summary']['status'], 'needs_evidence')
        self.assertIn('封面观察', render_html(report))
        self.assertNotIn(str(image), json.dumps(b, ensure_ascii=False))

    def test_verified_release_and_pending_comment(self):
        self.data['ai_usage'] = dict(image='yes', video='no', audio='no', declaration='yes')
        video = self.root/'video.mp4'
        cover = self.root/'cover.png'
        video.write_bytes(b'synthetic video')
        cover.write_bytes(b'synthetic cover')
        self.data['media'] = dict(sha256=workflow.fingerprint(video), duration=10, frame_count=20,
                                  sampling='sample', ocr='ok', qr='ok', max_gap=0.5, gaps=[])
        for kind in ('title', 'body', 'audio_transcript', 'pinned_comment'):
            self.data['materials'].append(dict(id=kind, kind=kind, text='测试材料'))
        b, a = self.prepare('release', video=video, cover=cover, note='核对了封面')
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'no_obvious_issue')
        no_declaration = copy.deepcopy(b)
        no_declaration['input']['ai_usage']['declaration'] = 'unknown'
        self.assertIn('发布声明', [g['area'] for g in workflow.required_gaps(no_declaration)])
        a['workflow_checks']['置顶评论']['status'] = 'not_applicable'
        with self.assertRaises(ValueError):
            core.build_report(b, a)
        a['workflow_checks']['置顶评论']['status'] = 'pending'
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'needs_evidence')

    def test_cli_script_change_and_invalid_digest(self):
        paths = []
        for key in ('a', 'b'):
            path = self.root/'稿件.md'
            path.write_text(key)
            self.run_cli('prepare', '--mode', 'script', '--input', path, '--out', key, '--platform', 'douyin')
            paths.append(self.root/key/'bundle.json')
            self.run_cli('validate', '--bundle', paths[-1], '--analysis', self.root/key/'review.json')
        delta = json.loads(self.run_cli('diff', *paths))
        self.assertEqual(delta['changed'], ['material.script'])
        self.assertEqual(delta['review'], 'changed_and_consistency')
        packet = json.loads(paths[1].read_text(encoding='utf8'))
        packet['workflow']['mode'] = 'release'
        paths[1].write_text(json.dumps(packet), encoding='utf8')
        self.run_cli('diff', *paths, code=2)

    def test_platform_or_rule_change_requires_full_review(self):
        b, _ = self.prepare('script')
        for k in ('sources', 'rules'):
            newer = copy.deepcopy(b)
            newer[k][0]['title'] = '新版'
            self.assertEqual(workflow.changes(b, newer)['review'], 'full')
        self.data['platforms'] = ['douyin']
        self.assertEqual(workflow.changes(b, self.prepare('script')[0])['review'], 'full')
