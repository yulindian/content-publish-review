import sys, unittest, os, tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import review_core as core
from report_renderer import render_html, render_markdown

def make(text, platforms=('xiaohongshu',), scene='ordinary'):
    rules, sources, version = core.load_registry(ROOT/'resources')
    # Fixture controls freshness independently from the release's real age.
    for s in sources:
        s['last_verified_at'] = date.today().isoformat()
    return core.prepare_bundle(dict(platforms=list(platforms),scenario=scene,
        materials=[dict(id='s',kind='script',text=text)]), rules,sources,version)

class SpokenTests(unittest.TestCase):
    def test_scopes(self):
        b = make('第一步打开 ChatGPT。你平时卡在哪一步？')
        self.assertFalse(b['mechanical_leads'])
        self.assertEqual({s['id'] for s in b['sources']},
            {'XHS-COVENANT','XHS-USER','XHS-COMMUNITY','XHS-FLOW','CAC-AI-LABEL','NET-ECO'})
        self.assertFalse(any(r['id'].startswith('AD-') for r in b['rules']))
        self.assertIn('AD-SHOPPING',{r['id'] for r in make('下单',scene='commerce')['rules']})

    def test_independent_platform_sources(self):
        for p, wanted, omitted in [('wechat_channels','WX-CHANNELS','WX-MP'),('wechat_mp','WX-MP','WX-CHANNELS')]:
            ids = {s['id'] for s in make('关注有礼',[p])['sources']}
            self.assertIn(wanted,ids)
            self.assertNotIn(omitted,ids)
            self.assertNotIn('DY-COMMUNITY',ids)

    def test_leads_do_not_decide(self):
        raw='别信月入三万。评论扣1，我发你。加主页微信。付定金。'
        b=make(raw)
        leads=b['mechanical_leads']
        self.assertTrue({'income','interaction','contact','promotion'} <= {a['category'] for a in leads})
        for lead in leads:
            self.assertEqual(raw[lead['start']:lead['end']],lead['quote'])
        report=core.build_report(b,core.review_template(b))
        self.assertEqual(report['summary']['status'],'incomplete')
        self.assertFalse(report['findings'])

    def test_clause_and_inference_scope(self):
        b=make('加我微信，私下付尾款。')
        a=core.review_template(b)
        a['checked_material_ids']=['s']
        a['rule_checks']=[dict(rule_id='XHS-TRADE',platform='xiaohongshu',status='checked',note='测试站外付款')]
        a['findings']=[dict(id='q',platforms=['xiaohongshu'],severity='high',basis='inference',
          material_id='s',quote='私下付尾款',rule_ids=['XHS-TRADE'],explanation='引导结算',
          suggestion='去掉私下结算安排',verification='核对收款路径')]
        report=core.build_report(b,a)
        for rendered in (render_html(report),render_markdown(report)):
            self.assertIn('3.2(4)',rendered.replace(chr(92),''))
            self.assertIn('XHS-FLOW',rendered)
        a['rule_checks'][0]['status']='pending'
        with self.assertRaises(ValueError):core.build_report(b,a)

    def test_optional_guidance_cannot_be_enforced(self):
        b=make('我用AI辅助润色。')
        a=core.review_template(b)
        a['checked_material_ids']=['s']
        a['rule_checks']=[dict(rule_id='XHS-AI-ASSIST',platform='xiaohongshu',status='checked',note='说明建议')]
        a['findings']=[dict(id='q',platforms=['xiaohongshu'],severity='high',basis='official',
          material_id='s',quote='辅助润色',rule_ids=['XHS-AI-ASSIST'],explanation='提醒',
          suggestion='可说明参与程度',verification='复核')]
        with self.assertRaisesRegex(ValueError,'编辑提醒'):core.build_report(b,a)
        a['findings'][0]['basis']='editorial'
        core.validate_analysis(b,a)

    @unittest.skipUnless(os.name=='nt','Windows only')
    def test_rename_fallback_preserves_racing_file(self):
        with tempfile.TemporaryDirectory() as d:
            def blocked(src,dst):
                if dst.name=='b':dst.write_text('existing')
                raise PermissionError()
            with patch.object(core.os,'link',side_effect=blocked), self.assertRaises(FileExistsError):
                core.write_outputs(d,{'a':'one','b':'two'})
            self.assertEqual([p.name for p in Path(d).iterdir()],['b'])
            self.assertEqual((Path(d)/'b').read_text(),'existing')
