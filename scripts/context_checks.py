"""Personal requirements are local, optional, and distinct from platform rules."""
import re
from address import detect

CATEGORIES = ('url','suspected_url','email','ip_address','physical_address','contact','barcode','secret')


def preferences(value, platforms):
    if not isinstance(value,dict) or set(value)-{'platforms','visual_flags','requirements'}:
        raise ValueError('个人标准只支持 platforms、visual_flags 和 requirements')
    ps = value.get('platforms',list(platforms))
    flags = value.get('visual_flags',[])
    notes = value.get('requirements',[])
    for field in (ps,flags,notes):
        if not isinstance(field,list) or not all(isinstance(x,str) and x.strip() for x in field):
            raise ValueError('个人标准须为文字列表')
    if not ps or set(ps)-set(platforms) or set(flags)-set(CATEGORIES):
        raise ValueError('个人标准的平台或类别无效')
    return dict(platforms=ps,visual_flags=flags,requirements=notes)


def validate_media(m):
    keys={'sha256','duration','sampling','frame_count','ocr','qr','max_gap','gaps'}
    if not isinstance(m,dict) or set(m)!=keys or not re.fullmatch('[a-f0-9]{64}',str(m['sha256'])):
        raise ValueError('无效成片证据，请重新提取')
    if not isinstance(m['gaps'],list) or not all(isinstance(x,str) and x for x in m['gaps']):
        raise ValueError('无效的媒体缺口记录')
    if not all(isinstance(m[k],str) for k in ['sampling','ocr','qr']) or type(m['frame_count'])!=int or m['frame_count']<1:
        raise ValueError('无效的抽帧记录')
    for k in ('duration','max_gap'):
        if type(m[k]) not in (int,float) or not 0 <= m[k] < float('inf'):
            raise ValueError('无效的成片时间')
    return m


def context_leads(inp):
    profile=inp.get('profile',{})
    selected=sorted(set(profile.get('platforms',[])) & set(inp['platforms']))
    flags=set(profile.get('visual_flags',[]))
    recent=[]
    for m in inp['materials']:
        visual=m['kind'] in ('visual_observation', 'cover_text')
        when=m.get('at_ms',m.get('start_ms'))
        channel='barcode' if visual and m['id'].endswith('-barcode') else 'text'
        values=set()
        for line, raw in enumerate(m['text'].splitlines(),1):
            if not raw.strip():
                continue
            for hit in detect(raw,channel):
                kind=hit['kind']
                values.add(hit['matched'])
                yield dict(material_id=m['id'],line=line,category=kind,normalized=hit['matched'],
                           personal_platforms=selected if visual and kind in flags else [],
                           explanation='规范化候选，回到原文或原帧核对，不可直接引用为原句。')
        if not visual or when is None or channel=='barcode':
            continue
        recent=[r for r in recent[-5:] if 0<=when-r[0]<=2000]
        if recent and len(m['text'])<=160:
            previous=recent[-1]
            pair=previous[1].strip()+m['text'].strip()
            for hit in detect(pair):
                if hit['kind'] not in ('url','suspected_url','email','ip_address','contact'):
                    continue
                if hit['matched'] in values|previous[3] or previous[1]==m['text']:
                    continue
                yield dict(material_id=m['id'],related_ids=[previous[2],m['id']],
                           category='cross_frame',normalized=hit['matched'],
                           personal_platforms=selected if hit['kind'] in flags else [],
                           explanation='相邻画面文字拼接线索，请核对空间和时间关系，不能当作单句证据。')
        if len(m['text'])<=160:
            recent.append((when,m['text'],m['id'],values))
        else:
            recent=[]
