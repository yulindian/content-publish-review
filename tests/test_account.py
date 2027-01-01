import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import review
import review_core as core
import workflow
from report_renderer import render_html, render_markdown
from test_core import analysis, finding, registries


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((ROOT / 'examples/account.json').read_text(encoding='utf8'))

    def prepare(self, text='打开DemoDesk。', platforms=('douyin',), scene='ordinary', materials=None):
        data = dict(platforms=list(platforms), scenario=scene,
                    materials=materials or [dict(id='body', kind='script', text=text)])
        return core.prepare_bundle(data, *registries(), account=self.config)

    def test_scoped_matching_and_literal_offsets(self):
        text = 'MyDemoDesk DEMODESKtop\n在ＤＥＭＯ－Ｄｅｓｋ里用Demo\nDesk。#demodesk2.0'
        b = self.prepare(text, ('xiaohongshu', 'douyin'))
        hits = b['account']['leads']
        self.assertEqual([h['quote'] for h in hits], ['ＤＥＭＯ－Ｄｅｓｋ', 'Demo\nDesk', 'demodesk'])
        for hit in hits:
            self.assertEqual(hit['platform'], 'douyin')
            self.assertEqual(text[hit['start']:hit['end']], hit['quote'])
        self.assertEqual(hits[0]['line'], 2)
        self.assertFalse(self.prepare(platforms=['xiaohongshu'])['account']['leads'])
        self.assertNotIn('account', self.prepare(platforms=['wechat_channels']))

    def test_all_channels_and_multiple_platforms(self):
        ms = [dict(id=k, kind=k, text='Demo Desk，去搜') for k in core.KINDS]
        hits = self.prepare(platforms=['xiaohongshu', 'douyin'], materials=ms)['account']['leads']
        self.assertEqual({h['material_id'] for h in hits if h['action']=='avoid'}, set(core.KINDS))
        self.assertEqual(len(hits), 3*len(ms))

    def test_split_evidence_does_not_fabricate_one_quote(self):
        for kind in ('visual_observation', 'subtitle', 'audio_transcript'):
            ms = [dict(id='a', kind=kind, text='打开Demo', start_ms=0, end_ms=1000),
                  dict(id='b', kind='tags', text='其他内容'),
                  dict(id='c', kind=kind, text='Desk试试', at_ms=1050)]
            b = self.prepare(materials=ms)
            hit, = b['account']['leads']
            self.assertEqual(hit['quote'], 'Demo')
            self.assertEqual(hit['continuation']['quote'], 'Desk')
            self.assertEqual(hit['continuation']['material_id'], 'c')
            ms[-1]['at_ms'] = 4000
            self.assertFalse(self.prepare(materials=ms)['account']['leads'])

    def test_history_is_scoped_and_not_exported_as_policy(self):
        self.assertFalse(self.prepare('领取样表')['account']['leads'])
        b = self.prepare('领取样表', scene='commercial')
        hit, = b['account']['leads']
        self.assertEqual(hit['action'], 'history')
        a = analysis(b)
        a['account_checks'] = {'A001': dict(status='keep', note='已现场展示完整领取条件。', finding_id='')}
        r = core.build_report(b, a)
        self.assertNotIn(hit['hint'], json.dumps(r, ensure_ascii=False))
        self.assertEqual(r['summary']['status'], 'no_obvious_issue')
        self.assertEqual(r['summary']['account']['douyin'], {'revise':0, 'pending':0})
        self.assertIn('历史提醒', render_markdown(r))

    def test_revise_must_be_personal_with_the_right_platform_and_quote(self):
        b = self.prepare(platforms=('douyin', 'xiaohongshu'))
        a = analysis(b)
        with self.assertRaises(ValueError):
            core.build_report(b, a)
        a['account_checks'] = core.review_template(b)['account_checks']
        with self.assertRaises(ValueError):
            core.build_report(b, a)
        check = a['account_checks']['A001']
        check.update(status='keep', note='纯介绍')
        with self.assertRaises(ValueError):
            core.build_report(b, a)
        check.update(status='revise', finding_id='F1', note='核实为产品名称')
        for bad in [dict(quote='打开'), dict(platforms=['xiaohongshu']), dict(rule_ids=['R1']),
                    dict(basis='official', rule_ids=['R1'])]:
            f = finding(basis='personal', quote='DemoDesk', rule_ids=[])
            f.update(bad)
            a['findings'] = [f]
            with self.assertRaises(ValueError):
                core.build_report(b, a)
        a['findings'] = [finding(basis='personal', quote='打开DemoDesk。', rule_ids=[])]
        r = core.build_report(b, a)
        self.assertEqual(r['summary']['status'], 'no_obvious_issue')
        self.assertEqual(r['summary']['account']['douyin']['revise'], 1)
        self.assertEqual(r['summary']['account']['xiaohongshu']['revise'], 0)
        for out in [render_html(r), render_markdown(r)]:
            self.assertLess(out.index('抖音账号标准'), out.index('当前范围未发现明确问题'))
            self.assertNotIn('小红书账号标准 · 建议修改', out)
            self.assertIn('核实为产品名称', out)
            self.assertIn('测试改法', out)

    def test_pending_and_false_positive_have_independent_outcomes(self):
        b = self.prepare()
        a = analysis(b)
        a['account_checks'] = core.review_template(b)['account_checks']
        c = a['account_checks']['A001']
        c['note'] = '<script>需要原帧</script>'
        r = core.build_report(b, a)
        self.assertEqual(r['summary']['account']['douyin']['pending'], 1)
        self.assertNotIn('<script>', render_html(r))
        self.assertIn('待核 1 处', render_markdown(r))
        c.update(status='false_positive', note='已回看原图，识别错误')
        r = core.build_report(b, a)
        self.assertEqual(r['summary']['account']['douyin']['pending'], 0)
        self.assertFalse(r['findings'])

    def test_repeated_occurrence_cannot_borrow_a_different_location(self):
        b = self.prepare('DemoDesk和DemoDesk')
        a = analysis(b)
        a['account_checks'] = {hit['id']: dict(status='revise', note='真实口播', finding_id='F1')
                               for hit in b['account']['leads']}
        a['findings'] = [finding(basis='personal', quote='DemoDesk', rule_ids=[])]
        with self.assertRaises(ValueError):
            core.build_report(b, a)
        a['findings'].append(dict(a['findings'][0], id='F2', start=9, end=17))
        a['account_checks']['A002']['finding_id'] = 'F2'
        core.build_report(b, a)

    def test_literal_terms_longest_match_and_config_diff(self):
        self.config['rules'][0]['terms'] = ['小例', '小例助手', 'A+B']
        before = self.prepare('小例助手和 A+B。AAAB。')
        self.assertEqual([h['quote'] for h in before['account']['leads']], ['小例助手', 'A+B'])
        self.assertEqual(workflow.changes(before, self.prepare())['review'], 'changed_and_consistency')
        self.config['rules'][0]['action'] = 'review'
        after = self.prepare('小例助手和 A+B。AAAB。')
        self.assertEqual(workflow.changes(before, after)['review'], 'full')
        with self.assertRaises(ValueError):
            core.build_report(after, core.review_template(before))

    def test_malformed_config_does_not_silently_disable_checks(self):
        for change in [dict(terms=['--']), dict(action='official'), dict(platforms=[]),
                       dict(scenarios=['invalid']), dict(typo=True)]:
            with patch.dict(self.config['rules'][0], change), self.assertRaises(ValueError):
                self.prepare()
        with patch.dict(self.config['history'][0], {'action':'avoid'}), self.assertRaises(ValueError):
            self.prepare()

    def test_local_default_override_disable_and_legacy_profile(self):
        with tempfile.TemporaryDirectory() as t, patch.object(review, 'ROOT', Path(t)):
            root = Path(t)
            (root/'account.local.json').write_text(json.dumps(self.config), encoding='utf8')
            (root/'draft.txt').write_text('打开 DemoDesk', encoding='utf8')
            (root/'empty.json').write_text('{"rules":[]}', encoding='utf8')
            for name, options in [('default', []), ('off', ['--no-account']),
                                  ('override', ['--account', root/'empty.json'])]:
                with patch('builtins.print'):
                    code = review.main(list(map(str, ['prepare','--mode','script','--input',root/'draft.txt',
                        '--registry',ROOT/'resources','--platform','douyin','--profile',ROOT/'examples/profile.json',
                        '--out',root/name,*options])))
                self.assertEqual(code, 0)
                bundle = review.read_json(root/name/'bundle.json')
                self.assertIn('profile', bundle['input'])
                self.assertEqual('account' in bundle, name == 'default')
                if name == 'default':
                    self.assertEqual(bundle['account']['leads'][0]['quote'], 'DemoDesk')
                    self.assertFalse(core.build_report(bundle, review.read_json(root/name/'review.json'))['analysis_complete'])
