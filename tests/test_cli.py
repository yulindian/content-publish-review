import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'scripts/review.py'), *map(str, args)],
                              cwd=cwd, capture_output=True, text=True, encoding='utf-8')

    def test_no_args_and_import_do_not_write_files(self):
        with tempfile.TemporaryDirectory() as t:
            result = self.run_cli(cwd=t)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('prepare', result.stdout)
            self.assertEqual(list(Path(t).iterdir()), [])
            code = "import sys;sys.path.insert(0," + repr(str(ROOT / 'scripts')) + ");import review,review_core,report_renderer"
            result = subprocess.run([sys.executable, '-c', code], cwd=t, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(Path(t).iterdir()), [])

    def test_prepare_template_and_incomplete_report_end_to_end(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); (root / 'draft.txt').write_text('第一步先创建目录。', encoding='utf-8')
            prepared = self.run_cli('prepare', '--input', root/'draft.txt', '--platform', 'douyin', '--out', root/'work')
            self.assertEqual(prepared.returncode, 0, prepared.stderr)
            bundle = json.loads((root/'work/bundle.json').read_text(encoding='utf-8'))
            review = root/'work/review.json'
            self.assertFalse(json.loads(review.read_text(encoding='utf-8'))['analysis_complete'])
            rendered = self.run_cli('render', '--bundle', root/'work/bundle.json', '--analysis', review, '--out', root/'result')
            self.assertEqual(rendered.returncode, 0, rendered.stderr)
            report = json.loads((root/'result/report.json').read_text(encoding='utf-8'))
            self.assertEqual(report['summary']['status'], 'incomplete')
            self.assertTrue((root/'result/report.html').exists())
            again = self.run_cli('render', '--bundle', root/'work/bundle.json', '--analysis', review, '--out', root/'result')
            self.assertNotEqual(again.returncode, 0)

    def test_bad_format_is_readable_failure_and_no_outputs(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); (root/'draft.mp4').write_bytes(b'not a movie')
            result = self.run_cli('prepare', '--input', root/'draft.mp4', '--platform', 'douyin', '--out', root/'work')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('错误', result.stderr)
            self.assertFalse((root/'work').exists())

    def test_windows_legacy_console_still_emits_readable_utf8(self):
        env = dict(os.environ, PYTHONIOENCODING='gbk')
        result = subprocess.run([sys.executable, str(ROOT/'scripts/review.py'), '--help'],
                                env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
        self.assertEqual(result.returncode, 0)
        self.assertIn('发布前文字预检', result.stdout)


if __name__ == '__main__': unittest.main()
