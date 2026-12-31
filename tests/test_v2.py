"""Integration checks with synthetic inputs only."""
import sys
import json
import unittest
import tempfile
import shutil
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from test_core import analysis
from test_spoken import make
from address import detect
from media_input import export, merge
from rule_diff import changes
import review_core as core
from report_renderer import render_html


def scope(platform, scene):
    return {r['id'] for r in make('测试',[platform],scene)['rules']}


class VersionTwo(unittest.TestCase):
    def test_post_is_not_paid_placement(self):
        self.assertNotIn('XHS-BOOST-CTA',scope('xiaohongshu','ordinary'))
        self.assertNotIn('XHS-BOOST-CTA',scope('xiaohongshu','commercial'))
        self.assertIn('XHS-BOOST-CTA',scope('xiaohongshu','boost'))
        self.assertIn('AD-LIVE',scope('douyin','live'))
        self.assertNotIn('AD-LIVE',scope('douyin','course'))

    def test_bili_course(self):
        self.assertNotIn('BILI-COURSE',scope('bilibili','ordinary'))
        self.assertIn('BILI-COURSE',scope('bilibili','course'))
        self.assertNotIn('BILI-COURSE',scope('wechat_channels','course'))

    def test_history_and_checklist(self):
        delta=changes(ROOT/'resources/history/1.1.0',ROOT/'resources')
        self.assertIn('BILI-CLASS',delta['sources']['added'])
        self.assertIn('AD-ABSOLUTE-CLAIMS',delta['rules']['changed'])
        self.assertEqual(make('测试')['checklist'],[f'C{i:02d}' for i in range(1,59)])

    def test_address_candidates(self):
        examples={'example 点 org':'suspected_url','editor@example.org':'email',
                  '192.0.2.1':'ip_address','一三八 零零零零 零零零零':'contact',
                  '示例路23号':'physical_address'}
        for value,kind in examples.items():
            with self.subTest(value=value):
                self.assertIn(kind,{x['kind'] for x in detect(value)})
        self.assertEqual(detect('第一步先打开工具。'),[])

    def test_normalization_keeps_evidence(self):
        b=make('第一步\nexample 点 org')
        self.assertEqual(b['context_leads'][0]['line'],2)
        self.assertEqual(b['input']['materials'][0]['text'].splitlines()[1],'example 点 org')

    def test_profile_cross_frame_and_time(self):
        inp=dict(platforms=['xiaohongshu','douyin'],profile={'platforms':['xiaohongshu'],
          'visual_flags':['suspected_url']},materials=[dict(id=str(i),at_ms=i*500,
          text=t,kind='visual_observation') for i,t in enumerate(['example.','org'])])
        b=core.prepare_bundle(inp,*core.load_registry(ROOT/'resources'))
        lead=next(v for v in b['context_leads'] if v['category']=='cross_frame')
        self.assertEqual(lead['related_ids'],['0','1'])
        self.assertEqual(lead['personal_platforms'],['xiaohongshu'])
        self.assertEqual(core.review_template(b)['findings'],[])
        self.assertIn('500 ms',render_html(core.build_report(b,core.review_template(b))))
        inp['materials'][1]['at_ms']=3100
        self.assertFalse(core.prepare_bundle(inp,*core.load_registry(ROOT/'resources'))['context_leads'])

    def test_gap_cannot_be_erased_by_reviewer(self):
        b=make('原稿')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            manifest=dict(sha256='a'*64,duration=2,warnings=[],coverage=dict(ocr='未执行',
               frame_count=1,visual_mode='抽样',maximum_sample_gap=0,
               audio_tracks=[dict(index=1,state='失败')],subtitle_tracks=[]))
            export(root,manifest,[dict(start=0,end=0,channel='screen_text',text='示例')])
            inp=merge(b['input'],root/'media.json')
            self.assertEqual(inp['materials'][-1]['at_ms'],0)
            b=core.prepare_bundle(inp,b['rules'],b['sources'])
            a=analysis(b)
            a['unchecked']=[]
            result=core.build_report(b,a)
            self.assertEqual(result['summary']['status'],'needs_evidence')
            self.assertIn('音轨 1',render_html(result))

    def test_bad_profile_or_time(self):
        data=make('第一步')['input']
        with self.assertRaises(ValueError):core.normalize_input(dict(data,profile={'visual_flags':['whatever']}))
        data['materials'][0].update(at_ms=0,start_ms=0,end_ms=1)
        with self.assertRaises(ValueError):core.normalize_input(data)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'requires ffmpeg and ffprobe')
    def test_local_video_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'subs.srt').write_text('1\n00:00:00,100 --> 00:00:00,500\n测试字幕\n',encoding='utf8')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=320x180:r=4:d=1',
                '-c:v','mpeg4',str(d/'demo.mp4')],check=True)
            subprocess.run([sys.executable,'-X','utf8', str(ROOT/'scripts/extract_video.py'),
                str(d/'demo.mp4'),'--out',str(d/'new'),'--fps','0','--skip-ocr','--skip-asr',
                '--subtitle',str(d/'subs.srt')],check=True,capture_output=True)
            packet=json.loads((d/'new/media.json').read_text(encoding='utf8'))
            self.assertEqual(packet['media']['frame_count'],4)
            self.assertEqual(packet['materials'][0]['start_ms'],100)
            self.assertTrue(packet['media']['gaps'])
