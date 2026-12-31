"""Report presentation security and uncertainty regression tests (stdlib only)."""
import copy
import importlib.util
from html.parser import HTMLParser
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def renderer():
    path = ROOT / "scripts" / "report_renderer.py"
    assert path.is_file(), "Missing report renderer implementation"
    spec = importlib.util.spec_from_file_location("report_renderer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample():
    return {
        "schema_version": "1.0", "tool_version": "1.0", "reviewed_at": "2026-11-16",
        "reviewer": "Agent", "analysis_complete": True,
        "summary": {"status": "revise", "label": "建议修改", "scope": "仅所提供文本材料",
                    "platforms": ["xiaohongshu", "douyin"]},
        "materials": [{"id": "title", "kind": "title", "text": "保证100%有效"}],
        "coverage": {"checked_material_ids": ["title"], "unchecked": []},
        "findings": [{"id": "F1", "platforms": ["douyin"], "severity": "high",
            "basis": "inference", "material_id": "title", "quote": "保证100%有效",
            "explanation": "绝对效果表述需核实", "suggestion": "描述适用条件与真实体验",
            "verification": "核对产品依据", "rule_ids": ["R1"],
            "rule_titles": ["效果宣传"], "source_ids": ["S1"]}],
        "source_status": [{"id": "S1", "title": "规则来源", "url": "https://example.com/rules",
                           "evidence_status": "verified"}],
        "limitations": ["未检查最终视频"], "notes": [], "rule_checks": [],
    }


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "a":
            self.links.extend(v for k, v in attrs if k == "href")


class RendererTests(unittest.TestCase):
    def test_source_gaps_are_visible_before_detailed_risks(self):
        module = renderer(); report = sample()
        report['source_status'][0]['evidence_status'] = 'navigation_only'
        html = module.render_html(report); markdown = module.render_markdown(report)
        self.assertLess(html.index('来源待核'), html.index('平台风险与最小修改'))
        self.assertLess(markdown.index('来源待核'), markdown.index('平台风险与最小修改'))
        self.assertIn('已查材料：1份', html)

    def test_review_workbench_exposes_decision_scope_actions_and_comparison(self):
        module = renderer()
        report = sample()
        for output in (module.render_html(report), module.render_markdown(report)):
            for text in ("结论", "已查范围", "先改什么", "原句", "最小修改", "依据", "复检",
                         "小红书", "抖音", "保证100%有效", "描述适用条件与真实体验"):
                self.assertIn(text, output)

    def test_each_platform_displays_only_its_applicable_rule_references(self):
        report = sample()
        report["summary"]["platforms"] = ["douyin", "wechat_mp"]
        finding = report["findings"][0]
        finding.update(platforms=["douyin", "wechat_mp"],
                       rule_ids=["DY01", "MP01"], rule_titles=["抖音专属规则", "公众号专属规则"],
                       source_ids=["SRC-DY", "SRC-MP"],
                       platform_basis={
                           "douyin": {"rule_ids": ["DY01"], "rule_titles": ["抖音专属规则"], "source_ids": ["SRC-DY"]},
                           "wechat_mp": {"rule_ids": ["MP01"], "rule_titles": ["公众号专属规则"], "source_ids": ["SRC-MP"]},
                       })
        before = copy.deepcopy(report)
        module = renderer()
        html, md = module.render_html(report), module.render_markdown(report)
        for platform, own, other in (("抖音", ("DY01", "抖音专属规则", "SRC-DY"),
                                    ("MP01", "公众号专属规则", "SRC-MP")),
                                   ("微信公众号", ("MP01", "公众号专属规则", "SRC-MP"),
                                    ("DY01", "抖音专属规则", "SRC-DY"))):
            finding_html = html.split(f'<h3>{platform}</h3>', 1)[1].split('</article>', 1)[0]
            finding_md = md.split(f'### {platform}\n', 1)[1].split('**复检**', 1)[0]
            for section in (finding_html, finding_md):
                for reference in own:
                    self.assertIn(reference, section)
                for reference in other:
                    self.assertNotIn(reference, section)
        self.assertEqual(report, before)

    def test_missing_platform_mapping_falls_back_to_legacy_references(self):
        report = sample()
        # A mapping for a different platform must not suppress legacy details.
        report["findings"][0]["platform_basis"] = {"wechat_mp": {"rule_ids": ["MP01"]}}
        module = renderer()
        for output in (module.render_html(report), module.render_markdown(report)):
            self.assertIn("效果宣传", output)
            self.assertIn("R1", output)
            self.assertIn("S1", output)

    def test_html_text_and_attribute_injection_remain_text(self):
        report = sample()
        payload = '<script>alert("x")</script><img src=x onerror=alert(1)>'
        report["findings"][0]["quote"] = payload
        report["reviewer"] = '" onmouseover="alert(1)'
        report["source_status"][0]["url"] = 'https://example.com/" onclick="alert(1)'
        output = renderer().render_html(report)
        parser = Links()
        parser.feed(output)
        self.assertNotIn("script", parser.tags)
        self.assertNotIn("img", parser.tags)
        self.assertIn("&lt;script&gt;", output)
        self.assertNotIn('href="https://example.com/" onclick=', output)

    def test_only_http_and_https_source_links_are_clickable(self):
        report = sample()
        urls = ["javascript:alert(1)", "file:///C:/private.txt", "data:text/html,x",
                "//example.com", "https://example.com/a?x=1&y=2", "http://example.com/a"]
        report["source_status"] = [{"id": str(i), "title": "来源", "url": url,
                                     "evidence_status": "pending"} for i, url in enumerate(urls)]
        module = renderer()
        html = module.render_html(report)
        parser = Links()
        parser.feed(html)
        self.assertEqual(parser.links, urls[-2:])
        md = module.render_markdown(report)
        for url in urls[:4]:
            self.assertNotIn("](" + url, md)

    def test_markdown_escapes_injection_pipes_newlines_and_link_delimiters(self):
        report = sample()
        report["findings"][0]["quote"] = '<script>alert(1)</script> | [点击](javascript:x)\n下一行'
        report["source_status"][0]["title"] = '来源]坏链接( |\n下一行'
        report["source_status"][0]["url"] = "https://example.com/a)b|c"
        md = renderer().render_markdown(report)
        self.assertNotIn("<script>", md)
        self.assertNotIn("[点击](javascript:x)", md)
        self.assertIn("\\|", md)
        self.assertNotIn("](https://example.com/a)b", md)

    def test_empty_findings_with_incomplete_analysis_is_never_green(self):
        report = sample()
        report["analysis_complete"] = False
        report["findings"] = []
        report["summary"]["status"] = "no_obvious_issue"
        for output in (renderer().render_html(report), renderer().render_markdown(report)):
            self.assertIn("审核未完成", output)
            self.assertNotIn("当前范围未发现明确问题", output)
            self.assertIn("未形成问题清单", output)

    def test_missing_optional_sections_still_show_uncertainty(self):
        for output in (renderer().render_html({}), renderer().render_markdown({})):
            self.assertIn("审核未完成", output)
            self.assertIn("未提供来源状态", output)
            self.assertIn("待补", output)

    def test_missing_source_and_pending_checks_are_visible(self):
        report = sample()
        report["summary"]["status"] = "needs_evidence"
        report["source_status"][0]["evidence_status"] = "missing"
        report["rule_checks"] = [{"rule_id": "R2", "platform": "douyin", "status": "pending",
                                  "note": "需要补充现行规则"}]
        report["coverage"]["unchecked"] = [{"area": "最终视频", "reason": "未提供"}]
        for output in (renderer().render_html(report), renderer().render_markdown(report)):
            for text in ("待补证", "来源缺失", "需要补充现行规则", "最终视频", "未提供"):
                self.assertIn(text, output)

    def test_source_navigation_only_and_last_verified_date_are_not_clearance(self):
        report = sample()
        report["summary"]["status"] = "needs_evidence"
        report["source_status"][0].update(evidence_status="navigation_only", last_verified_at="2026-01-02")
        for output in (renderer().render_html(report), renderer().render_markdown(report)):
            self.assertIn("仅定位入口", output)
            self.assertIn("2026-01-02", output)

    def test_source_freshness_is_distinct_from_historical_verification(self):
        module = renderer()
        cases = [("current", "已核验（本次时效范围内）"),
                 ("stale", "历史已核验／需更新"),
                 ("unknown", "核验日期缺失或无效，时效待确认"),
                 ("not_verified", "未完成有效核验")]
        for freshness, expected in cases:
            with self.subTest(freshness=freshness):
                report = sample()
                report["source_status"][0]["freshness"] = freshness
                for output in (module.render_html(report), module.render_markdown(report)):
                    self.assertIn(expected, output)
                    if freshness == "stale":
                        self.assertNotIn("已核验（本次时效范围内）", output)

    def test_spaced_key_name_and_chinese_assignment_colon_are_redacted(self):
        report = sample()
        secret = "abcdefghij0123456789-private-value"
        report["notes"] = [f'api key：{secret}；价格129元，2026年，100%',
                           f'API Key : "{secret}"', f'secret：{secret}']
        for output in (renderer().render_html(report), renderer().render_markdown(report)):
            self.assertNotIn(secret, output)
            self.assertIn("已脱敏", output)
            self.assertIn("价格129元，2026年，100%", output)

    def test_key_like_values_are_redacted_but_ordinary_numbers_survive(self):
        report = sample()
        secrets = ["sk-abcdefghijklmnopqrstuvwxyz012345", "api_key=abcdef0123456789",
                   'secret: "my-private-password-value"', '"api_key": "nested-sensitive-value"']
        report["notes"] = ["；".join(secrets) + "；价格129元，2026年，100%"]
        report["source_status"][0]["url"] = "https://example.com/?api_key=abcdef0123456789"
        for output in (renderer().render_html(report), renderer().render_markdown(report)):
            for secret in ("abcdefghijklmnopqrstuvwxyz012345", "abcdef0123456789",
                           "my-private-password-value", "nested-sensitive-value"):
                self.assertNotIn(secret, output)
            self.assertIn("已脱敏", output)
            self.assertIn("价格129元，2026年，100%", output)

    def test_key_adjacent_to_chinese_is_redacted_without_changing_input(self):
        report = sample()
        secret = "sk-abcdefghijklmnopqrstuvwx"
        original = f"密钥是{secret}请勿公开"
        report["materials"][0]["text"] = original
        report["findings"][0]["quote"] = original
        report["notes"] = [original]
        before = copy.deepcopy(report)
        module = renderer()
        for output in (module.render_html(report), module.render_markdown(report)):
            self.assertNotIn(secret, output)
            self.assertIn("密钥是", output)
            self.assertIn("已脱敏", output)
            self.assertIn("请勿公开", output)
        self.assertEqual(report, before)

    def test_material_times_are_displayed_at_material_and_finding_without_mutation(self):
        module = renderer()
        for basis in ("inference", "editorial"):
            for start, end in ((0, 1987), (72345, 76543)):
                with self.subTest(basis=basis, start=start):
                    report = sample()
                    report["materials"][0].update(kind="subtitle", start_ms=start, end_ms=end)
                    report["findings"][0]["basis"] = basis
                    before = copy.deepcopy(report)
                    expected = f"材料时间定位：{start}–{end} ms"
                    html = module.render_html(report)
                    md = module.render_markdown(report)
                    finding_html = html.split('<article class="finding', 1)[1].split('</article>', 1)[0]
                    material_html = html.split('<div class="material">', 1)[1]
                    finding_md = md.split('#### F1', 1)[1].split('## 规则来源', 1)[0]
                    material_md = md.split('## 材料复核', 1)[1]
                    for section in (finding_html, material_html, finding_md, material_md):
                        self.assertIn(expected, section)
                    self.assertEqual(report, before)

    def test_untimed_material_does_not_receive_estimated_timestamps(self):
        report = sample()
        report["materials"][0]["kind"] = "subtitle"
        module = renderer()
        for output in (module.render_html(report), module.render_markdown(report)):
            self.assertNotIn("材料时间定位", output)

    def test_long_text_is_preserved_with_responsive_wrapping_and_print_styles(self):
        report = sample()
        long_text = "很长的无空格内容" * 1500
        report["findings"][0]["quote"] = long_text
        output = renderer().render_html(report)
        self.assertIn(long_text, output)
        for marker in ('name="viewport"', "overflow-wrap:anywhere", "@media print", "@media (max-width"):
            self.assertIn(marker, output)
        self.assertNotIn("<script", output)
        self.assertNotIn("@import", output)

    def test_editorial_findings_are_distinct_from_platform_risks(self):
        report = sample()
        editorial = copy.deepcopy(report["findings"][0])
        editorial.update(id="F2", basis="editorial", explanation="句子可以简练")
        report["findings"].append(editorial)
        html = renderer().render_html(report)
        self.assertIn("编辑与个人建议", html)
        self.assertIn("编辑建议", html)

    def test_editorial_advice_does_not_receive_risk_label_in_markdown(self):
        report = sample()
        report["findings"][0]["basis"] = "editorial"
        md = renderer().render_markdown(report)
        editorial_section = md.split("## 编辑与个人建议", 1)[1]
        self.assertNotIn("高风险", editorial_section)

    def test_complete_empty_report_keeps_narrow_scope_without_guarantee(self):
        report = sample()
        report["findings"] = []
        report["summary"]["status"] = "no_obvious_issue"
        for output in (renderer().render_html(report), renderer().render_markdown(report)):
            self.assertIn("当前范围未发现明确问题", output)
            self.assertIn("不代表平台审核结果", output)
            self.assertNotIn("审核通过", output)

    def test_renderer_does_not_mutate_input(self):
        report = sample()
        before = copy.deepcopy(report)
        module = renderer()
        module.render_html(report)
        module.render_markdown(report)
        self.assertEqual(report, before)


if __name__ == "__main__":
    unittest.main()
