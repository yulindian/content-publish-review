"""Local evidence checks. No network, model calls, or import-time writes. MIT."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from context_checks import preferences, validate_media, context_leads
import account_checks
from workflow import MODES, stage_results, template

VERSION = '2.2.0'
PLATFORMS = ('xiaohongshu', 'douyin', 'wechat_channels', 'wechat_mp', 'bilibili')
KINDS = ('title', 'body', 'caption', 'tags', 'script', 'subtitle', 'cover_text',
         'visual_observation', 'audio_transcript', 'pinned_comment')
SCENARIOS = ('ordinary', 'commercial', 'commerce', 'boost', 'course', 'live')
ENTRIES = ('unspecified', 'app', 'web', 'xhs_minitool_api', 'douyin_create_api')
MAX_INPUT_BYTES = 5 * 1024 * 1024
LABELS = {'revise': '建议修改', 'needs_evidence': '需要补证',
          'no_obvious_issue': '当前范围未发现明确问题', 'incomplete': '尚未完成语义审阅'}


def canonical_hash(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def bundle_digest(bundle):
    return canonical_hash({k: v for k, v in bundle.items() if k != 'bundle_sha256'})


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label}必须是非空文字')
    return value


def http_url(value):
    if not isinstance(value, str) or re.search(r'[\s\x00-\x1f]', value):
        return False
    try:
        p = urlsplit(value)
        return p.scheme.lower() in ('http', 'https') and bool(p.hostname) and not p.username and not p.password
    except ValueError:
        return False


def normalize_input(data, platforms=None, scenario=None, entry=None):
    if not isinstance(data, dict):
        raise ValueError('输入必须是JSON对象')
    allowed = {'schema_version', 'platforms', 'scenario', 'entry', 'materials', 'ai_usage', 'evidence', 'notes', 'profile', 'media'}
    if set(data) - allowed:
        raise ValueError('未知输入字段：' + ', '.join(sorted(set(data) - allowed)))
    if data.get('schema_version', '1.0') != '1.0':
        raise ValueError('仅支持schema_version 1.0')
    ps = platforms if platforms is not None else data.get('platforms', [])
    if not isinstance(ps, list) or not ps or any(p not in PLATFORMS for p in ps):
        raise ValueError('请指定支持的平台：' + ', '.join(PLATFORMS))
    scene = scenario if scenario is not None else data.get('scenario', 'ordinary')
    origin = entry if entry is not None else data.get('entry', 'unspecified')
    if scene not in SCENARIOS or origin not in ENTRIES:
        raise ValueError('不支持的发布场景或入口')
    if origin == 'xhs_minitool_api' and set(ps) != {'xiaohongshu'}:
        raise ValueError('小红书接口入口只能配小红书；其他平台请分别准备')
    if origin == 'douyin_create_api' and set(ps) != {'douyin'}:
        raise ValueError('抖音接口入口只能配抖音；其他平台请分别准备')
    ms = data.get('materials')
    if not isinstance(ms, list) or not ms:
        raise ValueError('请提供至少一份非空文字材料')
    materials, ids = [], set()
    for m in ms:
        if not isinstance(m, dict):
            raise ValueError('materials中每项必须是对象')
        if set(m) - {'id', 'kind', 'text', 'start_ms', 'end_ms', 'at_ms'}:
            raise ValueError('材料包含未知字段')
        mid = text(m.get('id'), '材料id')
        if len(mid) > 128 or mid in ids or m.get('kind') not in KINDS:
            raise ValueError('材料id重复／过长或kind无效')
        ids.add(mid)
        result = {'id': mid, 'kind': m['kind'], 'text': text(m.get('text'), '材料text').replace('\r\n', '\n')}
        if 'at_ms' in m:
            if type(m['at_ms']) is not int or m['at_ms']<0 or 'start_ms' in m or 'end_ms' in m:
                raise ValueError('帧时间须为独立非负毫秒点')
            result['at_ms']=m['at_ms']
        if 'start_ms' in m or 'end_ms' in m:
            start, end = m.get('start_ms'), m.get('end_ms')
            if type(start) is not int or type(end) is not int or not 0 <= start < end:
                raise ValueError('时间须成对提供非负整数start_ms/end_ms，且end_ms大于start_ms')
            result.update(start_ms=start, end_ms=end)
        materials.append(result)
    ai = data.get('ai_usage', {})
    if not isinstance(ai, dict) or set(ai) - {'text', 'image', 'audio', 'video', 'declaration'}:
        raise ValueError('ai_usage字段无效')
    if any(v not in ('yes', 'no', 'unknown') for v in ai.values()):
        raise ValueError('ai_usage取值应为yes/no/unknown')
    ev = data.get('evidence', [])
    if not isinstance(ev, list):
        raise ValueError('evidence必须是列表')
    seen = set()
    for e in ev:
        if not isinstance(e, dict) or set(e) - {'id', 'description', 'url'}:
            raise ValueError('evidence项字段无效')
        eid = text(e.get('id'), '证据id'); text(e.get('description'), '证据说明')
        if eid in seen or ('url' in e and not http_url(e['url'])):
            raise ValueError('证据id重复或URL无效；仅支持无凭据的http(s)')
        seen.add(eid)
    notes = data.get('notes', '')
    if not isinstance(notes, str):
        raise ValueError('notes必须是文字')
    return {'schema_version': '1.0', 'platforms': list(dict.fromkeys(ps)), 'scenario': scene,
            'entry': origin, 'materials': materials,
            'ai_usage': {k: ai.get(k, 'unknown') for k in ('text', 'image', 'audio', 'video', 'declaration')},
            'evidence': ev, 'notes': notes,
            **({'profile':preferences(data['profile'], PLATFORMS)} if 'profile' in data else {}),
            **({'media':validate_media(data['media'])} if 'media' in data else {})}


def load_input(path, platforms=None, scenario=None, entry=None):
    p = Path(path)
    if p.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError('输入文件超过5MiB，请按完整语义拆分或提供精简材料')
    raw = p.read_text(encoding='utf-8-sig')
    if p.suffix.lower() == '.json':
        data = json.loads(raw)
    elif p.suffix.lower() in ('.txt', '.md'):
        data = {'materials': [{'id': 'body', 'kind': 'body', 'text': raw}]}
    elif p.suffix.lower() == '.srt':
        data = {'materials': []}
        blocks = re.split(r'\n\s*\n', raw.replace('\r\n', '\n').strip())
        stamp = r'(\d{2,}):(\d{2}):(\d{2})[,\.](\d{3})'
        for i, block in enumerate(blocks, 1):
            lines = block.strip().splitlines()
            if lines and lines[0].strip().isdigit(): lines.pop(0)
            match = re.fullmatch(stamp + r'\s*-->\s*' + stamp, lines[0].strip() if lines else '')
            if not match or len(lines) < 2:
                raise ValueError(f'SRT第{i}段格式无效，需序号／时间／字幕文字')
            values = list(map(int, match.groups()))
            if any(values[k] > 59 for k in (1, 2, 5, 6)):
                raise ValueError(f'SRT第{i}段时间无效')
            def ms(v): return ((v[0] * 60 + v[1]) * 60 + v[2]) * 1000 + v[3]
            data['materials'].append({'id': f'subtitle-{i:04d}', 'kind': 'subtitle',
                                      'text': '\n'.join(lines[1:]), 'start_ms': ms(values[:4]), 'end_ms': ms(values[4:])})
    else:
        raise ValueError('支持UTF-8 JSON/TXT/MD/SRT；此工具不自动转录音视频或识别图片')
    return normalize_input(data, platforms, scenario, entry)


def load_registry(root):
    root = Path(root)
    ss = json.loads((root / 'sources.json').read_text(encoding='utf-8-sig'))
    rr = json.loads((root / 'rules.json').read_text(encoding='utf-8-sig'))
    if rr.get('version') != ss.get('version'):
        raise ValueError('规则与来源版本不一致，请同步更新')
    sources, rules = ss['sources'], rr['rules']
    if len({s['id'] for s in sources}) != len(sources) or len({r['id'] for r in rules}) != len(rules):
        raise ValueError('来源／规则ID重复')
    source_ids = {s['id'] for s in sources}
    for s in sources:
        if not http_url(s.get('url')) or s.get('evidence_status') not in ('verified', 'navigation_only', 'unavailable'):
            raise ValueError('来源链接或证据状态无效：' + s['id'])
    for r in rules:
        if r.get('status') == 'active' and (not r.get('source_ids') or any(
                s['evidence_status'] != 'verified' for s in sources if s['id'] in r['source_ids'])):
            raise ValueError('启用规则缺少已核验来源：' + r['id'])
        if r.get('status') not in ('active', 'pending') or not set(r.get('source_ids', [])) <= source_ids:
            raise ValueError('规则状态或来源引用无效：' + r['id'])
        if not r.get('platforms') or not set(r['platforms']) <= set(PLATFORMS) | {'*'}:
            raise ValueError('规则平台范围无效：' + r['id'])
        if not r.get('scenarios') or not set(r['scenarios']) <= set(SCENARIOS):
            raise ValueError('规则场景无效：' + r['id'])
    return rules, sources, rr['version']


def rule_pairs(bundle):
    inp = bundle['input']
    return [(r, p) for r in bundle['rules'] for p in inp['platforms']
            if inp['scenario'] in r['scenarios'] and (p in r['platforms'] or '*' in r['platforms'])]


def source_freshness(source, today, days):
    if source.get('evidence_status') != 'verified': return 'not_verified'
    try:
        age = (today - date.fromisoformat(source['last_verified_at'])).days
    except (ValueError, TypeError, KeyError):
        return 'unknown'
    return 'current' if 0 <= age <= days else 'stale'


def mechanical_scan(inp):
    leads = []
    patterns = [
        ('contact', r'加(?:我)?(?:主页|置顶|签名)(?:里|上)?的?微信|加(?:我的微信|我|群|好友|微信|个微信)|留(?:下)?(?:微信|电话|邮箱|联系方式)|联系方式|微信号|扫(?:码|一下二维码)|主页(?:有|的|找|看|签名)|看(?:我)?(?:主页|置顶)|私下(?:聊|付|交易)|站外(?:购买|咨询)', '沿上下文确认实际去向，区分引用、劝阻、正常操作与引导交换信息。'),
        ('interaction', r'(?:评论区?|留言|回复|私信|关注|点赞|转发|分享|收藏|扣|打)[^\n。！？]{0,14}(?:领取|拿到|解锁|送你|发你|才发|才能|发给|资料|模板|[1１])|(?:领取|模板|资料)[^\n。！？]{0,12}(?:私信|评论|关注|主页)', '联读前后句、主页和私信。核对是否以奖励换互动，是否另有站外落点。'),
        ('income', r'(?:日|月|年)(?:入|赚|收)[约近超达过\d一二三四五六七八九十百万]+|躺赚|稳赚|保本|保证回本|包接单|零风险|包教包会|学完就能赚|保证学会', '核对身份、样本、成本、期限与结果承诺，分清假设、反例和推销。'),
        ('product', r'永久免费|完全免费|全网(?:第一|唯一)|无限次|不限量|一键(?:全自动|生成|搞定)|(?:提升|提高|快了|节省|省下)\s*\d+(?:\.\d+)?(?:倍|%|％)|实测|亲测', '对照实际版本、费用、测试条件和限制，不能把个人结果扩大为通用保证。'),
        ('promotion', r'返佣|佣金|推广码|优惠码|下单|报名|付费课|训练营|购买链接|品牌合作|赞助|付定金|购物车', '先识别商业关系和购买方式，普通分享含推销时重新选场景；出现词语本身不能确认合作。'),
        ('synthetic', r'克隆(?:声音|音色)|声音克隆|数字人|换脸|合成配音|AI(?:生成|配音|合成|复刻)|虚构案例|剧情演绎|去掉.{0,4}标识', '区分讨论技术与实际使用，核对授权、真实属性和声明。'),
        ('automation', r'批量(?:起号|注册|发帖|发布|私信|养号)|自动(?:评论|点赞|私信|发布)|刷(?:赞|粉|量|单)', '区分本地生成草稿与实际平台操作，按许可、频率、目的判断。'),
        ('promise', r'100\s*[%％]|百分之百|稳赚不赔|保证(?:通过|收益|赚钱|过审)', '可能是绝对或量化承诺，须结合上下文核对，不是自动违规。'),
        ('link', r'https?://[^\s<>]+', '存在网址，核对用途与适用规则；网址本身不是违规结论。'),
        ('secret', r'(?i)(?:sk-[A-Za-z0-9_-]{20,}|(?:api[_ -]?key|secret|access[_ -]?token)\s*[:=：]\s*[\"\']?[A-Za-z0-9_-]{12,})', '疑似凭据，请核对是否真实并在公开材料中脱敏。'),
        ('placeholder', r'【(?:填入|待填|TODO)[^】]*】|\[(?:填入|待填|TODO)[^\]]*\]', '可能遗留模板占位文字，请复核。')]
    for m in inp['materials']:
        for category, pattern, reason in patterns:
            for match in re.finditer(pattern, m['text']):
                leads.append({'id': f'L{len(leads)+1:03d}', 'material_id': m['id'], 'category': category,
                              'quote': match.group(), 'start': match.start(), 'end': match.end(), 'explanation': reason})
        maximum = None
        if inp['entry'] == 'xhs_minitool_api':
            maximum = 20 if m['kind'] == 'title' else 1000 if m['kind'] in ('body', 'caption') else None
        if inp['entry'] == 'douyin_create_api' and m['kind'] in ('title', 'caption', 'body'):
            maximum = 1000
        if maximum is not None and len(m['text']) > maximum:
            leads.append({'id': f'L{len(leads)+1:03d}', 'material_id': m['id'], 'category': 'length_estimate',
                          'quote': m['text'], 'start': 0, 'end': len(m['text']),
                          'explanation': f'此接口字段上限{maximum}字；按Unicode码点粗计{len(m["text"])}，计数细节以实际入口为准，不外推其他入口。'})
    by_id = {m['id']:m for m in inp['materials']}
    for lead in leads:
        m=by_id[lead['material_id']]
        lead['line']=1+m['text'].count('\n',0,lead['start'])
        profile=inp.get('profile',{})
        if m['kind']=='visual_observation' and lead['category']=='secret' and 'secret' in profile.get('visual_flags',[]):
            lead['personal_platforms']=sorted(set(profile['platforms']) & set(inp['platforms']))
    return leads


def prepare_bundle(data, rules, sources, rules_version='local', max_source_age_days=30, *, account=None):
    if type(max_source_age_days) is not int or max_source_age_days < 1:
        raise ValueError('来源复核周期必须为正整数天数')
    inp = normalize_input(data)
    related = [r for r in rules if inp['scenario'] in r['scenarios']
               and ('*' in r['platforms'] or set(r['platforms']) & set(inp['platforms']))]
    used = {sid for r in related for sid in r.get('source_ids', [])}
    if inp['entry'] == 'xhs_minitool_api': used.add('XHS-MINITOOL')
    if inp['entry'] == 'douyin_create_api': used.add('DY-CREATE')
    now = datetime.now(timezone.utc)
    records = [dict(s, freshness=source_freshness(s, date.today(), max_source_age_days)) for s in sources if s['id'] in used]
    if any(sid not in {s['id'] for s in records} for r in related for sid in r.get('source_ids', [])):
        raise ValueError('规则引用了未提供的来源')
    b = {'schema_version': '1.0', 'tool_version': VERSION, 'created_at': now.isoformat(),
         'input_sha256': canonical_hash(inp), 'input': inp, 'rules_version': rules_version,
         'rules': related, 'sources': records, 'max_source_age_days': max_source_age_days,
         'mechanical_leads': mechanical_scan(inp),
         'context_leads': list(context_leads(inp)),
         'checklist': [l.split('|')[1].strip() for l in
                       (Path(__file__).resolve().parents[1]/'references/checklist.md').read_text(encoding='utf8').splitlines()
                       if l.startswith('| C')]}
    if account is not None:
        rows = account_checks.select_rules(account, inp, PLATFORMS, SCENARIOS)
        if rows:
            b['account'] = dict(config_sha256=canonical_hash(rows),
                                platforms=sorted({p for row in rows for p in row['platforms']}),
                                leads=account_checks.scan(rows, inp['materials']))
    b['bundle_sha256'] = bundle_digest(b)
    return b


def review_template(bundle):
    media=bundle['input'].get('media')
    unchecked=([{'area':'成片证据','reason':g} for g in media['gaps']] if media else
               [{'area':'最终媒体','reason':'未绑定成片证据，仅审提供的材料'}])
    if 'workflow' in bundle and not media:
        unchecked = []
    return {**({'workflow_checks': template(bundle['workflow']['mode'])} if 'workflow' in bundle else {}),
            **({'account_checks': account_checks.check_template(bundle)} if 'account' in bundle else {}),
            'schema_version': '1.0', 'input_sha256': bundle['input_sha256'],
            'bundle_sha256': bundle['bundle_sha256'], 'reviewer': '待填写实际审阅者',
            'reviewed_at': date.today().isoformat(), 'analysis_complete': False,
            'checked_material_ids': [], 'unchecked': unchecked,
            'rule_checks': [], 'findings': [], 'notes': ['这是未完成的审阅模板，不是已审核结果。']}


def validate_analysis(bundle, a):
    if not isinstance(bundle, dict) or bundle.get('schema_version') != '1.0':
        raise ValueError('待审包版本无效')
    if canonical_hash(bundle['input']) != bundle.get('input_sha256') or bundle_digest(bundle) != bundle.get('bundle_sha256'):
        raise ValueError('待审包内容或规则已变，请重新prepare并审阅')
    allowed = {'schema_version', 'input_sha256', 'bundle_sha256', 'reviewer', 'reviewed_at', 'analysis_complete',
               'checked_material_ids', 'unchecked', 'rule_checks', 'findings', 'notes', 'workflow_checks', 'account_checks'}
    if not isinstance(a, dict) or set(a) - allowed:
        raise ValueError('分析含未知字段；不支持通过率、总分或保证')
    if a.get('schema_version') != '1.0' or a.get('input_sha256') != bundle['input_sha256'] or a.get('bundle_sha256') != bundle['bundle_sha256']:
        raise ValueError('分析不属于此待审包，请重新审阅')
    if type(a.get('analysis_complete')) is not bool:
        raise ValueError('analysis_complete必须为布尔值')
    text(a.get('reviewer'), '审阅者')
    try: date.fromisoformat(a.get('reviewed_at', ''))
    except (ValueError, TypeError): raise ValueError('reviewed_at使用YYYY-MM-DD')
    materials = {m['id']: m for m in bundle['input']['materials']}
    checked = a.get('checked_material_ids', [])
    if not isinstance(checked, list) or any(not isinstance(x, str) for x in checked) or len(set(checked)) != len(checked) or not set(checked) <= set(materials):
        raise ValueError('已检查材料ID无效或重复')
    if a['analysis_complete'] and set(checked) != set(materials):
        raise ValueError('完整分析必须覆盖全部输入材料；否则标未完成')
    unchecked = a.get('unchecked', [])
    if not isinstance(unchecked, list): raise ValueError('unchecked必须是列表')
    for item in unchecked:
        if not isinstance(item, dict): raise ValueError('unchecked项无效')
        text(item.get('area'), '未查范围'); text(item.get('reason'), '未查原因')
    notes = a.get('notes', [])
    if not isinstance(notes, list) or any(not isinstance(x, str) for x in notes): raise ValueError('notes应为文字列表')
    rules = {r['id']: r for r in bundle['rules']}; sources = {s['id']: s for s in bundle['sources']}
    pairs = {(r['id'], p) for r, p in rule_pairs(bundle)}
    checks = a.get('rule_checks', [])
    if not isinstance(checks, list): raise ValueError('rule_checks应为列表')
    seen = {}
    def verified(r):
        return r.get('status') == 'active' and bool(r.get('source_ids')) and all(
            sources.get(sid, {}).get('evidence_status') == 'verified' and
            source_freshness(sources[sid], date.today(), bundle['max_source_age_days']) == 'current'
            for sid in r['source_ids'])
    for c in checks:
        if not isinstance(c, dict): raise ValueError('rule_checks项无效')
        key = (c.get('rule_id'), c.get('platform'))
        if key not in pairs or key in seen or c.get('status') not in ('checked', 'not_applicable', 'pending'):
            raise ValueError('规则检查项重复、未知或不适用')
        text(c.get('note'), '规则检查说明')
        if c['status'] == 'checked' and not verified(rules[key[0]]):
            raise ValueError('规则来源未核验或已过复核周期，不能写checked')
        seen[key] = c['status']
    if a['analysis_complete'] and set(seen) != pairs:
        raise ValueError('完整分析须逐项记录所有适用规则及平台')
    findings = a.get('findings', [])
    if not isinstance(findings, list): raise ValueError('findings应为列表')
    ids = set()
    for f in findings:
        if not isinstance(f, dict): raise ValueError('发现项应为对象')
        fid = text(f.get('id'), '问题id')
        if fid in ids: raise ValueError('问题id重复')
        ids.add(fid)
        if f.get('severity') not in ('high', 'medium', 'low') or f.get('basis') not in ('official', 'inference', 'pending', 'editorial', 'personal'):
            raise ValueError('问题严重程度或依据类型无效')
        ps = f.get('platforms', [])
        if not isinstance(ps, list) or not ps or not set(ps) <= set(bundle['input']['platforms']):
            raise ValueError('问题平台不属于当前输入')
        mid = f.get('material_id'); quote = text(f.get('quote'), '原句')
        if mid not in materials or quote not in materials[mid]['text']:
            raise ValueError('问题原句必须逐字存在于指定材料')
        if 'start' in f or 'end' in f:
            start, end = f.get('start'), f.get('end')
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(materials[mid]['text']) or materials[mid]['text'][start:end] != quote:
                raise ValueError('问题位置与原句不一致')
        for field in ('explanation', 'suggestion', 'verification'): text(f.get(field), field)
        ris = f.get('rule_ids', [])
        if not isinstance(ris, list) or any(rid not in rules for rid in ris): raise ValueError('引用了未知规则')
        if f['basis'] in ('official', 'inference'):
            if not ris: raise ValueError('规则判断须附适用依据')
            if any(not verified(rules[rid]) for rid in ris): raise ValueError('来源未核验，改标待核验，不能作规则风险判断')
            if any(not any((rid, p) in pairs for p in ps) for rid in ris):
                raise ValueError('引用规则不适用于问题所列平台，请拆分或移除不适用引用')
            if any(not any((rid, p) in pairs for rid in ris) for p in ps): raise ValueError('规则与问题平台不匹配')
            if 'XHS-AI-ASSIST' in ris:
                raise ValueError('公约的AI辅助说明建议只作编辑提醒，实际生成内容请单独核查')
            if any(seen.get((rid, p)) != 'checked' for rid in ris for p in ps if (rid, p) in pairs):
                raise ValueError('规则判断对应条款尚未完成核对')
    account_checks.validate_checks(bundle, a)
    return stage_results(bundle, a)


def build_report(bundle, a):
    missing, records = validate_analysis(bundle, a)
    current_sources = [dict(s, freshness=source_freshness(s, date.today(), bundle['max_source_age_days'])) for s in bundle['sources']]
    gaps = any(s.get('evidence_status') != 'verified' or s.get('freshness') != 'current' for s in current_sources)
    gaps = gaps or any(r.get('status') != 'active' for r in bundle['rules'])
    gaps = gaps or any(not any(p == platform for _, p in rule_pairs(bundle)) for platform in bundle['input']['platforms'])
    media=bundle['input'].get('media')
    unchecked=list(a['unchecked'])
    stage = bundle.get('workflow')
    unchecked.extend(item for item in missing if item not in unchecked)
    if media:
        for reason in media['gaps']:
            if not any(item['reason']==reason for item in unchecked):
                unchecked.append({'area':'成片证据','reason':reason})
    if not a['analysis_complete']: status = 'incomplete'
    elif any(f['basis'] in ('official', 'inference') and f['severity'] in ('high', 'medium') for f in a['findings']): status = 'revise'
    elif gaps or (stage and unchecked) or (media and media['gaps']) or any(c['status'] == 'pending' for c in a['rule_checks']) or any(f['basis'] == 'pending' and f['severity'] in ('high', 'medium') for f in a['findings']): status = 'needs_evidence'
    else: status = 'no_obvious_issue'
    rr = {r['id']: r for r in bundle['rules']}
    fs = []
    for f in a['findings']:
        mapping = {}
        valid_pairs = {(r['id'], p) for r, p in rule_pairs(bundle)}
        for p in f['platforms']:
            ids = [rid for rid in f.get('rule_ids', []) if (rid, p) in valid_pairs]
            mapping[p] = {'rule_ids': ids, 'rule_titles': [rr[rid]['title'] for rid in ids],
                          'sections': [rid + ' ' + rr[rid]['section'] for rid in ids if rr[rid].get('section')],
                          'source_ids': sorted({sid for rid in ids for sid in rr[rid].get('source_ids', [])})}
        fs.append(dict(f, source_ids=sorted({sid for rid in f.get('rule_ids', []) for sid in rr[rid].get('source_ids', [])}),
                       rule_titles=[rr[rid]['title'] for rid in f.get('rule_ids', [])], platform_basis=mapping))
    limitations = ['仅对所提供文字／文字观察记录进行预检，不自动检查最终画面、声音、音乐权利或账号状态。',
                   '本报告是风险参考，不是平台审核决定，不提供通过概率、流量或限流预测。',
                   '机械线索须结合上下文人工／Agent复核，零命中不表示内容符合全部规则。',
                   f'来源超过{bundle["max_source_age_days"]}天须复核；这是本工具的资料维护参数，不是平台规定。']
    if media:
        limitations[0] = (f"成片 {media['duration']} 秒，{media['sampling']}，共 {media['frame_count']} 帧。"
                          f"文字识别 {media['ocr']}。二维码 {media['qr']}。抽样与识别可能漏检，不能证明全片无风险。")
    if gaps: limitations.append('存在未取得现行依据或超过复核周期的来源，见资料状态；不能据此作完整平台合规结论。')
    scope = '已提供材料与成片提取证据' if media else '仅所提供文字材料'
    if stage:
        scope = MODES[stage['mode']] + ' · ' + ('成片提取证据与所附材料' if media else '所附材料与观察记录')
        scope += ''.join(f" · {key} SHA256 {digest[:12]}" for key, digest in stage['assets'].items())
    account = {}
    if 'account' in bundle:
        # Keep private prompts and historical case notes out of the report.
        results = [dict({k: v for k, v in hit.items() if k != 'hint'}, **a['account_checks'][hit['id']])
                   for hit in bundle['account']['leads']]
        account = {'platforms': bundle['account']['platforms'], 'checks': results,
                   'config_sha256': bundle['account']['config_sha256']}
    summary = {'status': status, 'label': LABELS[status], 'scope': scope, 'platforms': bundle['input']['platforms']}
    if account:
        summary['account'] = {p: dict(
            revise=sum(f['basis'] == 'personal' and p in f['platforms'] for f in fs),
            pending=sum(c['platform'] == p and c['status'] == 'pending' for c in results))
            for p in account['platforms']}
    return {'schema_version': '1.0', 'tool_version': VERSION, 'input_sha256': bundle['input_sha256'],
            'bundle_sha256': bundle['bundle_sha256'], 'reviewed_at': a['reviewed_at'], 'reviewer': a['reviewer'],
            'analysis_complete': a['analysis_complete'],
            'summary': summary,
            **({'account': account} if account else {}),
            **({'workflow': stage, 'workflow_checks': a['workflow_checks']} if stage else {}),
            'materials': bundle['input']['materials'], 'coverage': {'checked_material_ids': a['checked_material_ids'], 'unchecked': unchecked, 'media':media},
            'findings': fs, 'source_status': current_sources, 'limitations': limitations,
            'context_leads':bundle.get('context_leads',[]), 'mechanical_leads': bundle['mechanical_leads'], 'rule_checks': a['rule_checks'], 'notes': records + a['notes']}


def write_outputs(root, files):
    """Refuse collisions before writing anything; each file is replaced atomically."""
    root = Path(root)
    for name in files:
        if Path(name).name != name: raise ValueError('输出名称必须为文件名')
        if (root / name).exists(): raise FileExistsError('输出已存在，请换目录：' + str(root / name))
    root.mkdir(parents=True, exist_ok=True)
    temps, created = [], []
    try:
        for name, value in files.items():
            fd, path = tempfile.mkstemp(prefix='.review-', dir=root)
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as out: out.write(value)
            temps.append((Path(path), root / name))
        for tmp, target in temps:
            # Same-directory hard links publish complete files atomically and refuse existing targets.
            identity = tmp.stat()
            try:
                os.link(tmp, target)
            except PermissionError:
                if os.name != 'nt':
                    raise
                # Windows rename fails if the target exists, unlike POSIX rename.
                os.rename(tmp, target)
            created.append((identity, target))
    except OSError:
        for identity, target in reversed(created):
            if target.exists() and os.path.samestat(identity, target.stat(follow_symlinks=False)):
                target.unlink()
        raise
    finally:
        for tmp, _ in temps: tmp.unlink(missing_ok=True)
