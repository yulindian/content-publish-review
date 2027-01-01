"""Local, platform-specific review prompts. They never establish a platform violation."""
from datetime import date
import re
import unicodedata


def select_rules(config, inp, platforms, scenarios):
    if not isinstance(config, dict) or set(config) - {'rules', 'history'} or not config:
        raise ValueError('账号配置仅支持 rules 和 history')
    rows = []
    for key in ('rules', 'history'):
        items = config.get(key, [])
        if not isinstance(items, list):
            raise ValueError(f'{key} 必须是列表')
        for i, item in enumerate(items, 1):
            label = f'账号配置 {key} 第{i}条'
            fields = {'platforms', 'terms', 'group', 'note', 'scenarios',
                      'date' if key == 'history' else 'action'}
            if not isinstance(item, dict) or set(item) - fields:
                raise ValueError(label + '字段无效')
            for field in ('group', 'note'):
                if not isinstance(item.get(field), str) or not item[field].strip():
                    raise ValueError(label + '缺少 ' + field)
            for field, choices in [('platforms', platforms), ('scenarios', scenarios), ('terms', None)]:
                values = item.get(field, list(scenarios) if field == 'scenarios' else [])
                if not isinstance(values, list) or not values or any(
                        not isinstance(v, str) or not v.strip() or (choices and v not in choices)
                        for v in values):
                    raise ValueError(label + '的 ' + field + ' 无效')
            if key == 'history':
                try:
                    date.fromisoformat(item.get('date', ''))
                except (TypeError, ValueError):
                    raise ValueError(label + '请填写实际记录日期 YYYY-MM-DD') from None
            elif item.get('action') not in ('avoid', 'review'):
                raise ValueError(label + '的 action 只能是 avoid 或 review')
            terms = sorted(dict.fromkeys(_compact(t) for t in item['terms']), key=len, reverse=True)
            if any(not t or len(t) > 100 for t in terms):
                raise ValueError(label + '的关键词须含有效文字，规范化后不超过100字')
            selected = [p for p in inp['platforms'] if p in item['platforms']]
            if selected and inp['scenario'] in item.get('scenarios', scenarios):
                rows.append(dict(item, platforms=selected, terms=terms,
                                 action=item.get('action', 'history')))
    return rows


# Keep an index back to the untouched text. Never quote the folded spelling as evidence.
_SEP = re.compile(r'[\s.\-·_‐‑–—\u200b-\u200d\ufeff]')


def _fold(value):
    for pos, ch in enumerate(value):
        for char in unicodedata.normalize('NFKC', ch).casefold():
            if not _SEP.fullmatch(char):
                yield char, pos


def _compact(value):
    return ''.join(c for c, _ in _fold(value))


def _latin(c):
    return c.isascii() and c.isalnum()


def _span(m, positions, left, right):
    start, end = positions[left], positions[right - 1] + 1
    return dict(material_id=m['id'], quote=m['text'][start:end], start=start, end=end,
                line=m['text'].count('\n', 0, start) + 1)


def _matches(rows, m, folded, positions, previous=None):
    """Check one material, or only matches spanning a timed boundary."""
    split = 0
    if previous:
        old, prefix, indices = previous
        split = len(prefix)
        folded = prefix + folded
    for row, pattern in rows:
        for match in pattern.finditer(folded):
            start, end = match.span()
            if previous and not start < split < end:
                continue
            # Do not flag a Latin product name embedded in a longer word.
            left_pos = indices if previous else positions
            if (_latin(folded[start]) and start and _latin(folded[start-1])
                    and left_pos[start] == left_pos[start-1]+1):
                continue
            if (_latin(folded[end-1]) and end < len(folded) and _latin(folded[end])
                    and not (folded[end-1].isalpha() and folded[end].isdigit())
                    and positions[end-split] == positions[end-split-1]+1):
                continue
            if previous:
                hit = _span(old, indices, start, split)
                hit['continuation'] = _span(m, positions, 0, end-split)
            else:
                hit = _span(m, positions, start, end)
            for platform in row['platforms']:
                yield dict(hit, platform=platform, action=row['action'], group=row['group'],
                           hint=row['note'], **({'date': row['date']} if 'date' in row else {}))


def scan(rows, materials):
    if not rows:
        return []
    previous, leads = {}, []
    width = max(len(t) for row in rows for t in row['terms'])
    patterns = [(row, re.compile('|'.join(map(re.escape, row['terms'])))) for row in rows]
    for m in materials:
        folded, positions = [], []
        for c, pos in _fold(m['text']):
            folded.append(c)
            positions.append(pos)
        folded = ''.join(folded)
        leads.extend(_matches(patterns, m, folded, positions))
        kind, now = m['kind'], m.get('at_ms', m.get('start_ms'))
        if kind not in ('subtitle', 'audio_transcript', 'visual_observation') or now is None:
            continue
        if kind in previous:
            old = previous[kind][0]
            if 0 <= now - old.get('at_ms', old.get('end_ms')) <= 2000:
                leads.extend(_matches(patterns, m, folded[:width], positions[:width], previous[kind]))
        previous[kind] = (m, folded[-width:], positions[-width:])
    order = {m['id']: i for i, m in enumerate(materials)}
    leads.sort(key=lambda h: (order[h['material_id']], h['start'], h['platform']))
    return [dict(hit, id=f'A{i:03d}') for i, hit in enumerate(leads, 1)]


def check_template(bundle):
    return {lead['id']: dict(status='pending', note='', finding_id='')
            for lead in bundle.get('account', {}).get('leads', [])}


def validate_checks(bundle, analysis):
    leads = bundle.get('account', {}).get('leads', [])
    checks = analysis.get('account_checks', {})
    if not isinstance(checks, dict) or set(checks) != {hit['id'] for hit in leads}:
        raise ValueError('须按模板逐项复核账号线索 account_checks')
    findings = {f['id']: f for f in analysis.get('findings', [])}
    materials = {m['id']: m['text'] for m in bundle['input']['materials']}
    for hit in leads:
        row = checks[hit['id']]
        label = '账号线索 ' + hit['id']
        if not isinstance(row, dict) or set(row) != {'status', 'note', 'finding_id'}:
            raise ValueError(label + '字段不完整')
        status, note, fid = row['status'], row['note'], row['finding_id']
        if status not in ('revise', 'keep', 'false_positive', 'pending') or not isinstance(fid, str):
            raise ValueError(label + '状态或发现项编号无效')
        if not isinstance(note, str) or ((analysis['analysis_complete'] or status != 'pending') and not note.strip()):
            raise ValueError(label + '请填写复核理由')
        if status == 'keep' and hit['action'] == 'avoid':
            raise ValueError(label + '为账号避用词，真实出现时须给出修改建议')
        if status != 'revise':
            if fid:
                raise ValueError(label + '仅 revise 可绑定发现项')
            continue
        f = findings.get(fid)
        if (not f or f['basis'] != 'personal' or f.get('rule_ids') or
                f['platforms'] != [hit['platform']] or f['material_id'] != hit['material_id']):
            raise ValueError(label + '须关联同平台、同材料的个人标准发现项，不引用官方规则')
        raw = materials[hit['material_id']]
        start = f.get('start', raw.find(f['quote']))
        if not start <= hit['start'] < hit['end'] <= start + len(f['quote']):
            raise ValueError(label + '原句未覆盖命中位置，重复原句请标明 start 和 end')
