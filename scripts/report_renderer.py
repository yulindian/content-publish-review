"""Pure, offline HTML/Markdown presentation of an already validated report.

No file or network operations occur here. Display redaction is deliberately
separate from report validation and never changes the supplied report.
"""
import html
import re
from urllib.parse import quote, urlsplit


PLATFORMS = {"xiaohongshu": "小红书", "douyin": "抖音",
             "wechat_channels": "微信视频号", "wechat_mp": "微信公众号", "bilibili":"哔哩哔哩（B站）"}
STATUSES = {
    "revise": ("建议修改后复检", "优先处理已标出的风险，再核对修改后的完整材料。"),
    "needs_evidence": ("待补证后复检", "先补齐依据和待查内容，再判断是否需要修改。"),
    "no_obvious_issue": ("当前范围未发现明确问题", "结论仅适用于已查材料；发布前仍需核对最终成片与投稿信息。"),
    "incomplete": ("审核未完成", "当前材料或审核覆盖不足，暂不能形成完整结论。"),
}
BASIS = {"official": "规则依据", "inference": "结合规则推断", "pending": "待补证",
         "editorial": "编辑建议", "personal": "账号标准"}
SEVERITY = {"high": "高风险", "medium": "中风险", "low": "低风险"}
SOURCE_STATES = {"verified": "已核验", "pending": "待核验", "missing": "来源缺失",
                 "unverified": "未核验", "unavailable": "来源不可用",
                 "navigation_only": "仅定位入口，正文未核验",
                 "outdated": "需更新", "stale": "需更新"}
KINDS = {"title": "标题", "body": "正文", "caption": "配文", "tags": "话题标签", "script": "脚本", "pinned_comment": "置顶评论",
         "subtitle": "字幕", "cover_text": "封面文字", "visual_observation": "画面观察",
         "audio_transcript": "音频转写"}
_KEY = re.compile(
    r'''(?i)(["']?(?:api[\s_-]*key|secret|access[\s_-]*token|auth[\s_-]*token|client[\s_-]*secret)["']?\s*[:：=]\s*)'''
    r'''(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;&，；]+)''')
# Chinese letters count as Unicode word characters; use token-alphabet
# boundaries so Chinese prose adjacent to a key does not suppress redaction.
_SK = re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{16,}(?![A-Za-z0-9_-])")
_MD = re.compile(r"([\\`*_{}\[\]()#!>|~])")


def _plain(value):
    if value is None:
        return ""
    if isinstance(value, dict):
        return "；".join(f"{key}：{_plain(item)}" for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return "、".join(_plain(item) for item in value)
    return str(value)


def _redact(value):
    return _SK.sub("[疑似密钥已脱敏]", _KEY.sub(lambda m: m[1] + "[已脱敏]", _plain(value)))


def _h(value):
    return html.escape(_redact(value), quote=True)


def _md(value):
    # Escape literal Markdown and HTML before adding our own formatting.
    text = html.escape(_redact(value), quote=False).replace("\r\n", "\n").replace("\r", "\n")
    return _MD.sub(r"\\\1", text).replace("\n", "<br>")


def _list(value):
    return value if isinstance(value, list) else []


def _records(value):
    return [item for item in _list(value) if isinstance(item, dict)]


def _material_time(material):
    """Describe an existing material time range, never estimate quote timing."""
    if type(material.get("at_ms")) is int:
        return f"时间点：{material['at_ms']} ms"
    start, end = material.get("start_ms"), material.get("end_ms")
    if type(start) is int and type(end) is int and 0 <= start < end:
        return f"材料时间定位：{start}–{end} ms"
    return ""


def _safe_url(value):
    if not isinstance(value, str) or _redact(value) != value:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.username is not None or parsed.password is not None:
            return None
        # Parentheses and Markdown/HTML delimiters cannot terminate the link.
        return quote(value, safe="/:?&=%#@+;,$!~*'-_.")
    except ValueError:
        return None


def account_summary(report):
    if not report.get('analysis_complete'):
        return '账号检查未完成'
    parts = []
    for platform, counts in report['summary']['account'].items():
        actions = []
        if counts['revise']:
            actions.append(f"建议修改 {counts['revise']} 项")
        if counts['pending']:
            actions.append(f"待核 {counts['pending']} 处")
        if actions:
            parts.append(f"{PLATFORMS.get(platform, platform)}账号标准 · " + '，'.join(actions))
    return ' / '.join(parts) or '账号标准未发现需修改项'


def _account_notes(report, materials):
    labels = {'keep': '保留', 'pending': '待核', 'false_positive': '排除误报', 'revise': '建议修改'}
    for hit in _records(report.get('account', {}).get('checks')):
        def location(part):
            mid = part['material_id']
            timing = _material_time(materials.get(mid, {}))
            return f"{mid} 第{part['line']}行 {timing}「{part['quote']}」"
        where = location(hit)
        if hit.get('continuation'):
            where += ' / ' + location(hit['continuation'])
        label = labels[hit['status']]
        if hit.get('finding_id'):
            label += ' ' + hit['finding_id']
        group = ('历史提醒 · ' if hit['action'] == 'history' else '') + hit['group']
        yield f"{PLATFORMS[hit['platform']]} · {group} · {label} · {where} {hit['note']}"


def _view(report):
    summary = report.get("summary") or {}
    status = summary.get("status", "incomplete")
    if report.get("analysis_complete") is not True or status not in STATUSES:
        status = "incomplete"
    if status == "no_obvious_issue" and not isinstance(report.get("findings"), list):
        status = "incomplete"
    materials = _records(report.get("materials"))
    material_by_id = {material.get("id"): material for material in materials}
    # Attach display-only location to a fresh finding dict; preserve raw input.
    findings = [dict(finding, _material_time=_material_time(
                    material_by_id.get(finding.get("material_id"), {})))
                for finding in _records(report.get("findings"))]
    risks = [f for f in findings if f.get("basis") not in {"editorial", "personal"}]
    suggestions = [f for f in findings if f.get("basis") == "editorial"]
    personal = [f for f in findings if f.get("basis") == "personal"]
    for f in personal:
        f['_platform'] = '、'.join(PLATFORMS.get(p, p) for p in _list(f.get('platforms')))
    priority = {"high": 0, "medium": 1, "low": 2}
    risks = sorted(risks, key=lambda f: priority.get(f.get("severity"), 3))
    coverage = report.get("coverage") or {}
    pending = _records(coverage.get("unchecked"))
    for check in _records(report.get("rule_checks")):
        if check.get("status") == "pending":
            pending.append({"area": f'{PLATFORMS.get(check.get("platform"), check.get("platform", ""))} · {check.get("rule_id", "规则待查")}',
                            "reason": check.get("note", "未提供待查原因")})
    for f in risks:
        if f.get("basis") == "pending":
            pending.append({"area": f.get("id", "问题待补证"), "reason": f.get("explanation", "依据待补")})
    platforms = list(dict.fromkeys(_list(summary.get("platforms"))))
    for finding in findings:
        for platform in _list(finding.get("platforms")):
            if platform not in platforms:
                platforms.append(platform)
    account = account_summary(report) if summary.get('account') else ''
    attention = bool(personal or any(c.get('pending') for c in summary.get('account', {}).values()))
    label, guidance = STATUSES[status]
    if account:
        if attention and status == 'no_obvious_issue':
            label, guidance = account, '平台规则检查 · ' + label
        else:
            guidance = account
    return {"status": status, "label": label, "guidance": guidance,
            "tone": "needs_evidence" if attention and status == 'no_obvious_issue' else status,
            "personal": personal, "account_notes": list(_account_notes(report, material_by_id)),
            "priorities": risks + personal,
            "scope": summary.get("scope") or "未提供已查范围", "platforms": platforms,
            "checked": _list(coverage.get("checked_material_ids")), "pending": pending,
            "risks": risks, "suggestions": suggestions,
            "sources": _records(report.get("source_status")), "materials": materials}


def _checked_label(view):
    if not view['checked']:
        return '未提供覆盖记录'
    kinds = list(dict.fromkeys(KINDS.get(m.get('kind'), m.get('kind', '文字'))
                              for m in view['materials'] if m.get('id') in view['checked']))
    return f'{len(view["checked"])}份' + ('（' + '、'.join(kinds) + '）' if kinds else '')


def _source_gap_label(view):
    gaps = [s for s in view['sources'] if s.get('evidence_status') != 'verified'
            or s.get('freshness') in ('stale', 'unknown', 'not_verified')]
    if not gaps:
        return ''
    return '来源待核：' + '、'.join(s.get('title', s.get('id', '未命名来源')) for s in gaps) + '；相应范围尚未完成核验。'


def _basis(finding, platform=None):
    parts = [BASIS.get(finding.get("basis"), "依据类型未提供")]
    mapping = finding.get("platform_basis")
    references = mapping.get(platform) if isinstance(mapping, dict) else None
    if not isinstance(references, dict):
        references = finding
    if references.get("rule_ids"):
        parts.append("规则：" + _plain(references["rule_ids"]))
    if references.get("rule_titles"):
        parts.append(_plain(references["rule_titles"]))
    if references.get("sections"):
        parts.append("条款：" + _plain(references["sections"]))
    if references.get("source_ids"):
        parts.append("来源：" + _plain(references["source_ids"]))
    return " · ".join(parts)


def _source_state(source):
    state = source.get("evidence_status", source.get("status", "pending"))
    base = SOURCE_STATES.get(state, "待核验（" + _plain(state) + "）")
    freshness = source.get("freshness")
    if freshness == "not_verified":
        return base + "／未完成有效核验" if state != "verified" else "未完成有效核验"
    if freshness == "stale":
        return "历史已核验／需更新" if state == "verified" else base + "／需更新"
    if freshness == "unknown":
        prefix = "历史已核验" if state == "verified" else base
        return prefix + "／核验日期缺失或无效，时效待确认"
    if freshness == "current":
        return "已核验（本次时效范围内）" if state == "verified" else base
    return base + "／未提供时效状态"


CSS = """
:root{color-scheme:light;--ink:#203047;--muted:#56667b;--line:#dce3eb;--paper:#fff;--bg:#f3f5f8;--accent:#305aa0}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.7 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
main{max-width:1120px;margin:auto;padding:42px 28px 64px}h1,h2,h3,p{margin:0}h1{font-size:30px;line-height:1.3;letter-spacing:-.6px}h2{font-size:21px;line-height:1.4;margin-bottom:16px}h3{font-size:17px;line-height:1.5}
.eyebrow{color:var(--accent);font-size:12px;font-weight:700;letter-spacing:2px;margin-bottom:9px}.subtitle,.meta,.muted{color:var(--muted)}.subtitle{margin-top:12px;max-width:780px}.meta{font-size:12px;margin-top:14px}
.overview{display:grid;grid-template-columns:1.15fr 1fr 1fr;gap:16px;margin:28px 0 30px}.panel,section{background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:22px;min-width:0}.panel h2{font-size:13px;color:var(--muted);margin-bottom:12px}.decision{font-size:23px;font-weight:750;line-height:1.45}.panel p+p{margin-top:10px}.panel.revise{border-top:5px solid #b83439}.panel.needs_evidence{border-top:5px solid #a26610}.panel.incomplete{border-top:5px solid #64748b}.panel.no_obvious_issue{border-top:5px solid #2f7564}
section{margin-bottom:22px}.section-note{font-size:13px;color:var(--muted);margin:-7px 0 18px}.platform{border-top:1px solid var(--line);padding-top:18px;margin-top:18px}.platform:first-of-type{border-top:0;margin-top:0;padding-top:0}.platform>h3{margin-bottom:14px}.finding{border:1px solid var(--line);border-left:4px solid #c4872d;border-radius:8px;padding:18px;margin:12px 0;background:#fff}.finding.high{border-left-color:#b83439}.finding.low{border-left-color:#5576a2}.finding.editorial{border-left-color:#7b70a1}.finding-head{display:flex;gap:9px;align-items:baseline;flex-wrap:wrap;margin-bottom:10px}.badge{display:inline-block;border-radius:5px;padding:2px 8px;background:#edf1f7;color:#334c70;font-size:12px;font-weight:650}.high .badge.risk{background:#fbe8e8;color:#9d272c}.medium .badge.risk{background:#fff0d6;color:#855408}.low .badge.risk{background:#eaf0f9;color:#36557e}.finding p{white-space:pre-wrap}
.compare{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:15px 0}.compare>div{padding:14px;background:#f5f7fa;border:1px solid #e6ebf1;border-radius:7px;min-width:0}.compare>div:last-child{background:#f0f6f3}.field-label{font-size:12px;color:var(--muted);font-weight:650;margin-bottom:6px}.basis{font-size:12px;color:var(--muted);margin-top:14px;padding-top:10px;border-top:1px solid var(--line)}.verify{margin-top:12px}.source,.pending-item,.material{padding:14px 0;border-top:1px solid var(--line)}.source:first-of-type,.pending-item:first-of-type{border-top:0}.source p,.pending-item p{margin-top:5px}.source a{display:inline-block;margin-top:5px}a{color:#245da3;text-decoration-thickness:1px;text-underline-offset:3px}.source-state{font-size:12px;font-weight:700;color:#6a4c1a;margin-left:8px}.empty{background:#f5f7fa;padding:14px;border-radius:7px;color:var(--muted)}ul,ol{padding-left:22px;margin:8px 0}li+li{margin-top:6px}details{margin-top:12px}summary{cursor:pointer;color:#305a91;font-weight:600}.material p{white-space:pre-wrap;margin-top:8px}.footer{color:var(--muted);font-size:12px;margin-top:25px}.compact{font-size:13px}.pending-item strong,.source strong{font-weight:650}
@media (max-width:760px){main{padding:25px 14px 40px}h1{font-size:25px}.overview,.compare{grid-template-columns:1fr}.overview{gap:12px;margin-top:22px}.panel,section{padding:18px}.finding{padding:14px}.decision{font-size:21px}}
@media print{body{background:white;color:#172334;font-size:10pt}main{padding:0;max-width:none}.overview{gap:10px}.panel,section{border-radius:0;padding:14px}section{break-before:auto}.finding,.source,.pending-item,.panel{break-inside:avoid}a{color:#203047}details{display:block}details>summary{display:none}details>*{display:block}.footer{border-top:1px solid #ccc;padding-top:12px}h2,h3{break-after:avoid}}
"""


def _html_finding(finding, editorial=False, platform=None):
    severity = finding.get("severity", "low")
    css = "editorial" if editorial else (severity if severity in SEVERITY else "low")
    label = finding.get("_platform") or (BASIS.get(finding.get("basis"), "建议") if editorial else SEVERITY.get(severity, "风险等级未提供"))
    location = (f'<p class="muted compact">{_h(finding["_material_time"])}</p>'
                if finding.get("_material_time") else "")
    return (
        f'<article class="finding {css}"><div class="finding-head"><strong>{_h(finding.get("id", "问题"))}</strong>'
        f'<span class="badge risk">{_h(label)}</span><span class="badge">{_h(BASIS.get(finding.get("basis"), "依据待核"))}</span>'
        f'<span class="muted compact">材料 {_h(finding.get("material_id", "未标明"))}</span></div>'
        f'{location}'
        f'<p>{_h(finding.get("explanation", "未提供说明"))}</p><div class="compare">'
        f'<div><div class="field-label">原句</div><p>{_h(finding.get("quote", "未提供原句"))}</p></div>'
        f'<div><div class="field-label">最小修改</div><p>{_h(finding.get("suggestion", "未提供修改建议"))}</p></div></div>'
        f'<div class="verify"><div class="field-label">复检</div><p>{_h(finding.get("verification", "未提供复检方法"))}</p></div>'
        f'<p class="basis">依据 · {_h(_basis(finding, platform))}</p></article>')


def render_html(report: dict) -> str:
    """Return a self-contained, printable Chinese review workbench."""
    view = _view(report)
    chunks = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
              '<meta name="viewport" content="width=device-width,initial-scale=1">',
              '<meta name="referrer" content="no-referrer"><title>发布前审核报告</title>',
              f'<style>{CSS}</style></head><body><main>',
              '<header><p class="eyebrow">CONTENT REVIEW</p><h1>发布前审核报告</h1>',
              '<p class="subtitle">把需要修改的表述、尚缺的证据和已查边界放在一起，供发布前逐项复核。</p>',
              f'<p class="meta">审核日期：{_h(report.get("reviewed_at", "未提供"))} · 审核者：{_h(report.get("reviewer", "未提供"))}</p></header>',
              f'<div class="overview"><div class="panel {view["tone"]}"><h2>结论</h2><p class="decision">{_h(view["label"])}</p><p class="compact">{_h(view["guidance"])}</p></div>',
              f'<div class="panel"><h2>已查范围</h2><p>{_h(view["scope"])}</p>',
              f'<p class="compact muted">平台：{_h("、".join(PLATFORMS.get(p, p) for p in view["platforms"]) or "未提供")}</p>',
              f'<p class="compact muted">已查材料：{_h(_checked_label(view))}</p>'
              + (f'<p class="compact source-state">{_h(_source_gap_label(view))}</p>' if _source_gap_label(view) else '') + '</div>',
              '<div class="panel"><h2>先改什么</h2>']
    if view["priorities"]:
        chunks.append('<ol class="compact">' + ''.join(f'<li>{_h(f.get("suggestion", "补齐问题说明与修改建议"))}</li>' for f in view["priorities"][:3]) + '</ol>')
    else:
        chunks.append(f'<p class="compact">{"先补齐审核覆盖与待补资料，再形成修改清单。" if view["status"] != "no_obvious_issue" else "暂无明确修改项，核对待补证与最终发布版本。"}</p>')
    chunks.append('</div></div>')
    if view['personal'] or view['account_notes']:
        chunks.append('<section><h2>账号标准</h2>')
        chunks.extend(_html_finding(f, True) for f in view['personal'])
        if view['account_notes']:
            chunks.append('<details open><summary>逐处复核</summary><ul>')
            chunks.extend(f'<li>{_h(note)}</li>' for note in view['account_notes'])
            chunks.append('</ul></details>')
        chunks.append('</section>')
    chunks.append('<section><h2>平台风险与最小修改</h2><p class="section-note">风险与依据类型分别标注；推断和待补证均需继续核实。</p>')
    if not view["risks"]:
        chunks.append('<p class="empty">未形成问题清单；请结合审核状态、覆盖记录和待补证阅读。</p>')
    for platform in view["platforms"] + [None]:
        findings = [f for f in view["risks"] if platform in _list(f.get("platforms"))] if platform else [f for f in view["risks"] if not _list(f.get("platforms"))]
        if platform or findings:
            chunks.append(f'<div class="platform"><h3>{_h(PLATFORMS.get(platform, platform) if platform else "未标明平台")}</h3>')
            chunks.extend(_html_finding(f, platform=platform) for f in findings)
            if not findings:
                chunks.append('<p class="muted compact">本平台未列出风险项；请结合总状态与待查范围判断。</p>')
            chunks.append('</div>')
    chunks.append('</section><section><h2>待补证与未查范围</h2>')
    for item in view["pending"]:
        chunks.append(f'<div class="pending-item"><strong>{_h(item.get("area", "待补资料"))}</strong><p>{_h(item.get("reason", "未提供原因"))}</p></div>')
    if not view["pending"]:
        chunks.append('<p class="empty">未列出待补项；这不代表未提供的画面、声音或发布设置已检查。</p>')
    chunks.append('</section>')
    if view["suggestions"]:
        chunks.append('<section><h2>编辑与个人建议</h2><p class="section-note">这些建议单独展示，不作为平台合规结论。</p>')
        chunks.extend(_html_finding(f, True) for f in view["suggestions"])
        chunks.append('</section>')
    chunks.append('<section><h2>规则来源与状态</h2><p class="section-note">核验状态按本次报告记录展示，来源链接供继续查证。</p>')
    if not view["sources"]:
        chunks.append('<p class="empty">未提供来源状态；涉及现行规则的依据需待补核验。</p>')
    for source in view["sources"]:
        title = source.get("title", source.get("name", "未命名来源"))
        chunks.append(f'<div class="source"><strong>{_h(source.get("id", source.get("source_id", "来源")))} · {_h(title)}</strong><span class="source-state">{_h(_source_state(source))}</span>')
        for key, label in (("section", "范围"), ("effective_at", "生效日期"), ("note", "说明"), ("status_reason", "状态说明"), ("verified_at", "核验日期"), ("last_verified_at", "最近核验日期"), ("retrieved_at", "获取日期")):
            if source.get(key):
                chunks.append(f'<p class="compact">{label}：{_h(source[key])}</p>')
        url = _safe_url(source.get("url"))
        if url:
            chunks.append(f'<a href="{html.escape(url, quote=True)}" rel="noreferrer noopener">查看来源</a>')
        elif source.get("url"):
            chunks.append('<p class="compact muted">来源链接不可展示（协议不支持、格式不完整或含疑似密钥）。</p>')
        else:
            chunks.append('<p class="compact muted">未提供可访问来源链接</p>')
        chunks.append('</div>')
    chunks.append('</section><section><h2>审核边界与备注</h2>')
    boundaries = ["结论仅覆盖所提供且已检查的材料，不代表平台审核结果或传播效果。", "未提供的最终画面、声音、商品信息与投稿设置，需在发布前另行核对。"]
    boundaries.extend(_list(report.get("limitations")))
    boundaries.extend(_list(report.get("notes")))
    chunks.append('<ul>' + ''.join(f'<li>{_h(item)}</li>' for item in boundaries) + '</ul>')
    if view["materials"]:
        chunks.append('<details open><summary>材料复核</summary>')
        for material in view["materials"]:
            location = (f'<p class="muted compact">{_h(_material_time(material))}</p>'
                        if _material_time(material) else "")
            chunks.append(f'<div class="material"><strong>{_h(material.get("id", "材料"))} · {_h(KINDS.get(material.get("kind"), material.get("kind", "文本")))}</strong>{location}<p>{_h(material.get("text", "未提供文本"))}</p></div>')
        chunks.append('</details>')
    chunks.append('</section><p class="footer">此报告用于发布前复核。疑似密钥在显示层脱敏；原始材料请在受控环境中核对。</p></main></body></html>')
    return ''.join(chunks)


def _markdown_finding(finding, platform=None):
    is_advice = finding.get("basis") in {"editorial", "personal"}
    label = finding.get("_platform") or ("文字建议" if is_advice else SEVERITY.get(finding.get("severity"), "风险等级未提供"))
    location = ' · ' + _md(finding["_material_time"]) if finding.get("_material_time") else ""
    return [f'#### {_md(finding.get("id", "问题"))} · {_md(label)} · {_md(BASIS.get(finding.get("basis"), "依据待核"))}',
            '', f'材料：{_md(finding.get("material_id", "未标明"))}{location}', '',
            _md(finding.get("explanation", "未提供说明")), '',
            '| 原句 | 最小修改 |', '| --- | --- |',
            f'| {_md(finding.get("quote", "未提供原句"))} | {_md(finding.get("suggestion", "未提供修改建议"))} |', '',
            f'**依据**：{_md(_basis(finding, platform))}', '',
            f'**复检**：{_md(finding.get("verification", "未提供复检方法"))}', '']


def render_markdown(report: dict) -> str:
    """Return safe Markdown with the same evidence and scope as the HTML."""
    view = _view(report)
    lines = ['# 发布前审核报告', '', f'审核日期：{_md(report.get("reviewed_at", "未提供"))} · 审核者：{_md(report.get("reviewer", "未提供"))}', '',
             '## 结论', '', f'**{_md(view["label"])}**', '', _md(view["guidance"]), '',
             '## 已查范围', '', _md(view["scope"]), '',
             f'平台：{_md("、".join(PLATFORMS.get(p, p) for p in view["platforms"]) or "未提供")}', '',
             f'已查材料：{_md(_checked_label(view))}', '', _md(_source_gap_label(view)), '', '## 先改什么', '']
    if view["priorities"]:
        lines.extend(f'{i}. {_md(f.get("suggestion", "补齐问题说明与修改建议"))}' for i, f in enumerate(view["priorities"][:3], 1))
    else:
        lines.append('先核对审核覆盖、待补证与最终发布版本。')
    if view['personal'] or view['account_notes']:
        lines.extend(['', '## 账号标准', ''])
        for finding in view['personal']:
            lines.extend(_markdown_finding(finding))
        if view['account_notes']:
            lines.extend(['### 逐处复核', ''])
            lines.extend('- ' + _md(note) for note in view['account_notes'])
    lines.extend(['', '## 平台风险与最小修改', '', '风险与依据类型分别标注；推断和待补证均需继续核实。', ''])
    if not view["risks"]:
        lines.extend(['未形成问题清单；请结合审核状态、覆盖记录和待补证阅读。', ''])
    for platform in view["platforms"] + [None]:
        findings = [f for f in view["risks"] if platform in _list(f.get("platforms"))] if platform else [f for f in view["risks"] if not _list(f.get("platforms"))]
        if platform or findings:
            lines.extend([f'### {_md(PLATFORMS.get(platform, platform) if platform else "未标明平台")}', ''])
            for finding in findings:
                lines.extend(_markdown_finding(finding, platform))
            if not findings:
                lines.extend(['本平台未列出风险项；请结合总状态与待查范围判断。', ''])
    lines.extend(['## 待补证与未查范围', ''])
    lines.extend(f'- **{_md(item.get("area", "待补资料"))}**：{_md(item.get("reason", "未提供原因"))}' for item in view["pending"])
    if not view["pending"]:
        lines.append('未列出待补项；这不代表未提供的画面、声音或发布设置已检查。')
    if view["suggestions"]:
        lines.extend(['', '## 编辑与个人建议', '', '这些建议单独展示，不作为平台合规结论。', ''])
        for finding in view["suggestions"]:
            lines.extend(_markdown_finding(finding))
    lines.extend(['', '## 规则来源与状态', ''])
    if not view["sources"]:
        lines.append('未提供来源状态；涉及现行规则的依据需待补核验。')
    for source in view["sources"]:
        name = f'{source.get("id", source.get("source_id", "来源"))} · {source.get("title", source.get("name", "未命名来源"))}'
        url = _safe_url(source.get("url"))
        link = f'[{_md(name)}]({url})' if url else _md(name)
        lines.append(f'- {link} — {_md(_source_state(source))}')
        for key, label in (("section", "范围"), ("effective_at", "生效日期"), ("note", "说明"), ("status_reason", "状态说明"), ("verified_at", "核验日期"), ("last_verified_at", "最近核验日期"), ("retrieved_at", "获取日期")):
            if source.get(key):
                lines.extend(['', f'  {label}：{_md(source[key])}'])
        if not url:
            lines.extend(['', '  未提供可展示的来源链接（缺失、协议不支持或含疑似密钥）。'])
    lines.extend(['', '## 审核边界与备注', '', '- 结论仅覆盖所提供且已检查的材料，不代表平台审核结果或传播效果。',
                  '- 未提供的最终画面、声音、商品信息与投稿设置，需在发布前另行核对。'])
    lines.extend(f'- {_md(item)}' for item in _list(report.get("limitations")) + _list(report.get("notes")))
    if view["materials"]:
        lines.extend(['', '## 材料复核', ''])
        for material in view["materials"]:
            lines.extend([f'### {_md(material.get("id", "材料"))} · {_md(KINDS.get(material.get("kind"), material.get("kind", "文本")))}', ''])
            if _material_time(material):
                lines.extend([_md(_material_time(material)), ''])
            lines.extend([_md(material.get("text", "未提供文本")), ''])
    lines.extend(['', '疑似密钥在显示层脱敏；原始材料请在受控环境中核对。', ''])
    return '\n'.join(lines)
