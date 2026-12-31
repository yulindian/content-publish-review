import copy
import json
import sys
import tempfile
import unittest
from unittest import mock
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import review_core as core


def registries():
    sources = [{'id': 'S1', 'title': '测试用来源', 'url': 'https://example.org/rules',
                'evidence_status': 'verified', 'last_verified_at': date.today().isoformat()}]
    rules = [{'id': 'R1', 'title': '核对承诺', 'platforms': ['*'],
              'scenarios': ['ordinary', 'commercial', 'commerce'], 'status': 'active',
              'source_ids': ['S1'], 'summary': '测试规则，不是实际平台规则。'}]
    return rules, sources


def bundle():
    rules, sources = registries()
    return core.prepare_bundle({'platforms': ['douyin'], 'materials': [
        {'id': 'title', 'kind': 'title', 'text': '第一步先创建目录'},
        {'id': 'body', 'kind': 'body', 'text': '工具需要登录配置。'}]}, rules, sources)


def analysis(b, complete=True):
    return {'schema_version': '1.0', 'input_sha256': b['input_sha256'],
            'bundle_sha256': b['bundle_sha256'], 'reviewer': '测试审阅者',
            'reviewed_at': date.today().isoformat(), 'analysis_complete': complete,
            'checked_material_ids': [m['id'] for m in b['input']['materials']] if complete else [],
            'unchecked': [{'area': '最终视频', 'reason': '未提供'}],
            'rule_checks': [{'rule_id': r['id'], 'platform': p, 'status': 'checked',
                             'note': '已检查当前提供的文字。'}
                            for r, p in core.rule_pairs(b)] if complete else [],
            'findings': [], 'notes': []}


def finding(**changes):
    f = {'id': 'F1', 'platforms': ['douyin'], 'severity': 'medium', 'basis': 'official',
         'material_id': 'body', 'quote': '需要登录配置', 'rule_ids': ['R1'],
         'explanation': '测试问题', 'suggestion': '测试改法', 'verification': '对照材料复核'}
    f.update(changes)
    return f


class CoreTests(unittest.TestCase):
    def test_normalization_preserves_text_and_no_universal_sequence_ban(self):
        b = bundle()
        self.assertEqual(b['input']['materials'][0]['text'], '第一步先创建目录')
        self.assertEqual(b['mechanical_leads'], [])

    def test_rejects_empty_duplicate_and_unsupported_input(self):
        for data in [{'platforms': ['douyin'], 'materials': []},
                     {'platforms': ['unavailable'], 'materials': [{'id': 'x', 'kind': 'body', 'text': '文字'}]},
                     {'platforms': ['douyin'], 'materials': [{'id': 'x', 'kind': 'body', 'text': ' '}]}]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                core.normalize_input(data)
        d = copy.deepcopy(bundle()['input']); d['materials'].append(d['materials'][0])
        with self.assertRaises(ValueError): core.normalize_input(d)

    def test_srt_retains_real_times_and_rejects_malformed(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / '片段.srt'
            p.write_text('1\n00:00:01,250 --> 00:00:02,500\n这是字幕\n', encoding='utf-8')
            d = core.load_input(p, ['douyin'])
            self.assertEqual(d['materials'][0]['start_ms'], 1250)
            self.assertEqual(d['materials'][0]['end_ms'], 2500)
            p.write_text('不是有效字幕', encoding='utf-8')
            with self.assertRaises(ValueError): core.load_input(p, ['douyin'])

    def test_mechanical_matches_are_leads_and_never_semantic_clearance(self):
        rules, sources = registries()
        b = core.prepare_bundle({'platforms': ['douyin'], 'materials': [
            {'id': 'x', 'kind': 'body', 'text': '100%提升效率，官网 https://example.org'}]}, rules, sources)
        self.assertTrue(b['mechanical_leads'])
        self.assertEqual(core.build_report(b, analysis(b, False))['summary']['status'], 'incomplete')

    def test_input_and_rule_revision_invalidate_analysis(self):
        b = bundle(); a = analysis(b)
        changed = copy.deepcopy(b); changed['input']['materials'][0]['text'] += '改动'
        with self.assertRaises(ValueError): core.build_report(changed, a)
        changed = copy.deepcopy(b); changed['rules'][0]['summary'] = '更换依据'
        with self.assertRaises(ValueError): core.build_report(changed, a)

    def test_finding_requires_exact_quote_and_real_offsets(self):
        b = bundle(); a = analysis(b)
        a['findings'] = [finding(quote='不存在的证据')]
        with self.assertRaises(ValueError): core.build_report(b, a)
        a['findings'] = [finding(start=0, end=1)]
        with self.assertRaises(ValueError): core.build_report(b, a)

    def test_official_requires_verified_current_applicable_sources(self):
        b = bundle(); a = analysis(b); a['findings'] = [finding()]
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'revise')
        rules, sources = registries(); sources[0]['evidence_status'] = 'navigation_only'
        b = core.prepare_bundle(bundle()['input'], rules, sources); a = analysis(b)
        a['rule_checks'][0]['status'] = 'pending'; a['findings'] = [finding()]
        with self.assertRaises(ValueError): core.build_report(b, a)

    def test_stale_source_does_not_create_current_policy_clearance(self):
        rules, sources = registries(); sources[0]['last_verified_at'] = '2000-01-01'
        b = core.prepare_bundle(bundle()['input'], rules, sources); a = analysis(b)
        a['rule_checks'][0]['status'] = 'pending'
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'needs_evidence')

    def test_editorial_and_personal_findings_do_not_become_policy_failures(self):
        b = bundle(); a = analysis(b)
        for basis in ['editorial', 'personal']:
            a['findings'] = [finding(basis=basis, severity='high', rule_ids=[])]
            self.assertEqual(core.build_report(b, a)['summary']['status'], 'no_obvious_issue')

    def test_complete_review_requires_material_and_rule_coverage(self):
        b = bundle(); a = analysis(b); a['checked_material_ids'] = ['title']
        with self.assertRaises(ValueError): core.build_report(b, a)
        a = analysis(b); a['rule_checks'] = []
        with self.assertRaises(ValueError): core.build_report(b, a)

    def test_incomplete_and_pending_are_distinct(self):
        b = bundle(); a = analysis(b, False)
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'incomplete')
        a = analysis(b); a['rule_checks'][0]['status'] = 'pending'
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'needs_evidence')

    def test_platform_and_scenario_are_applied(self):
        rules, sources = registries(); rules[0]['scenarios'] = ['commercial']
        b = core.prepare_bundle(bundle()['input'], rules, sources)
        self.assertEqual(core.rule_pairs(b), [])
        a = analysis(b)
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'needs_evidence')
        a['findings'] = [finding()]
        with self.assertRaises(ValueError): core.build_report(b, a)

    def test_invalid_analysis_types_and_unfounded_probability_rejected(self):
        b = bundle(); a = analysis(b); a['analysis_complete'] = 'true'
        with self.assertRaises(ValueError): core.build_report(b, a)
        a = analysis(b); a['pass_probability'] = 95
        with self.assertRaises(ValueError): core.build_report(b, a)

    def test_input_evidence_and_time_fields_validated(self):
        d = copy.deepcopy(bundle()['input']); d['materials'][0]['start_ms'] = 100
        with self.assertRaises(ValueError): core.normalize_input(d)
        d['materials'][0]['end_ms'] = 50
        with self.assertRaises(ValueError): core.normalize_input(d)
        d = copy.deepcopy(bundle()['input']); d['evidence'] = [{'id': 'p', 'description': '证据', 'url': 'javascript:alert(1)'}]
        with self.assertRaises(ValueError): core.normalize_input(d)

    def test_output_collision_is_all_or_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); (root / 'report.html').write_text('original', encoding='utf-8')
            with self.assertRaises(FileExistsError):
                core.write_outputs(root, {'report.json': '{}', 'report.html': 'new'})
            self.assertFalse((root / 'report.json').exists())
            self.assertEqual((root / 'report.html').read_text(encoding='utf-8'), 'original')

    def test_template_is_incomplete_and_cannot_inherit_clearance(self):
        b = bundle(); a = core.review_template(b)
        self.assertFalse(a['analysis_complete'])
        self.assertEqual(core.build_report(b, a)['summary']['status'], 'incomplete')

    def test_later_file_failure_rolls_back_only_created_outputs(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); original_link = core.os.link; calls = []
            def fail_second(src, target):
                calls.append(target)
                if len(calls) == 2: raise OSError('simulated filesystem failure')
                return original_link(src, target)
            with mock.patch.object(core.os, 'link', side_effect=fail_second), self.assertRaises(OSError):
                core.write_outputs(root, {'report.json': '{}', 'report.html': 'new'})
            self.assertEqual(list(root.iterdir()), [])

    def test_cached_bundle_cannot_freeze_source_freshness_forever(self):
        b = bundle(); a = analysis(b)
        real_date = date
        with mock.patch.object(core, 'date') as clock:
            clock.today.return_value = real_date.today() + timedelta(days=31)
            clock.fromisoformat.side_effect = real_date.fromisoformat
            with self.assertRaises(ValueError): core.build_report(b, a)
            a['rule_checks'][0]['status'] = 'pending'
            report = core.build_report(b, a)
            self.assertEqual(report['summary']['status'], 'needs_evidence')
            self.assertEqual(report['source_status'][0]['freshness'], 'stale')

    def test_every_cited_rule_must_match_at_least_one_finding_platform(self):
        rules, sources = registries()
        rules.append(dict(rules[0], id='MP', title='公众号专属', platforms=['wechat_mp']))
        inp = bundle()['input']; inp['platforms'] = ['douyin', 'wechat_mp']
        b = core.prepare_bundle(inp, rules, sources); a = analysis(b)
        a['findings'] = [finding(rule_ids=['R1', 'MP'])]
        with self.assertRaises(ValueError): core.build_report(b, a)

    def test_multi_platform_finding_keeps_explicit_rule_mapping(self):
        rules, sources = registries()
        rules[0]['platforms'] = ['douyin']
        rules.append(dict(rules[0], id='MP', title='公众号专属', platforms=['wechat_mp']))
        inp = bundle()['input']; inp['platforms'] = ['douyin', 'wechat_mp']
        b = core.prepare_bundle(inp, rules, sources); a = analysis(b)
        a['findings'] = [finding(platforms=['douyin', 'wechat_mp'], rule_ids=['R1', 'MP'])]
        mapping = core.build_report(b, a)['findings'][0]['platform_basis']
        self.assertEqual(mapping['douyin']['rule_ids'], ['R1'])
        self.assertEqual(mapping['wechat_mp']['rule_ids'], ['MP'])


if __name__ == '__main__':
    unittest.main()
