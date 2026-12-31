"""Address and contextual leads adapted from guoshen. See LICENSE.guoshen."""
import re, ipaddress, unicodedata
TLD=r'(?:com|cn|net|org|io|ai|app|dev|edu|gov|co|me|tv|xyz|cc|top|site|tech|online|shop|store|vip|info|biz|cloud|pro|link|host|design|studio|tools|fun|网站|中国|公司|网络)'

def normalize(text):
    s=unicodedata.normalize('NFKC',text).lower()
    s=re.sub('[\u200b-\u200f\u2060\ufeff]', '',s)
    s=s.replace('。','.').replace('．','.').replace('／','/')
    s=re.sub(r'(?<=[a-z0-9])\s*(?:\[dot\]|\(dot\)|点|點|\bdot\b)\s*(?=[a-z])','.',s)
    s=re.sub(r'(?<=[a-z0-9])\s*\.\s*(?=[a-z0-9])','.',s)
    return s

def detect(text, channel='screen_text'):
    s=normalize(text)
    found=[]
    def add(kind,m):
        if m and not any(x['kind']==kind and x['matched']==m for x in found):
            found.append({'kind':kind,'matched':m})
    emails=list(re.finditer(r'[a-z0-9._%+\-]+@[a-z0-9.-]+\.[a-z]{2,}',s))
    for m in emails:add('email',m[0])
    for m in re.finditer(r'(?:https?://|www\.)[^\s<>"，。；]+',s):add('url',m[0])
    for m in re.finditer(r'(?<![a-z0-9_@.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+'+TLD+r'(?![a-z0-9_-])',s):
        if not any(a.start()<=m.start()<a.end() for a in emails):add('suspected_url',m[0])
    for m in re.finditer(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])',s):
        try:ipaddress.ip_address(m[0]);add('ip_address',m[0])
        except ValueError:pass
    # Whitespace-separated host spelling is a candidate, never a confirmed address.
    for m in re.finditer(r'\b(?:[a-z0-9]\s+){2,}[a-z0-9]\s*\.\s*'+TLD+r'\b',s):add('suspected_url',m[0])
    # Allow spaced host/TLD letters without treating every spaced English sentence as a URL.
    spelled_tld='(?:'+'|'.join(r'\s*'.join(t) for t in ['com','cn','net','org','io','ai','app','dev','edu','gov','co','xyz'])+')'
    for m in re.finditer(r'(?<![a-z0-9])(?:[a-z0-9-]\s*){1,63}\s*\.\s*'+spelled_tld+r'(?![a-z0-9])',s):
        if re.search(r'[a-z]\s+[a-z]',m[0]):add('suspected_url',m[0])
    for m in re.finditer(r'[\u4e00-\u9fff]{2,20}(?:路|街|巷|弄|大道)\s*[0-9一二三四五六七八九十百]+\s*号(?:[^，。；\n]{0,15})?',s):add('physical_address',m[0])
    for m in re.finditer(r'(?:收货地址|居住地址|家庭住址|联系地址|地址是|门店地址)\s*[:：]?\s*[^，。；\n]{3,70}',s):add('physical_address',m[0])
    for m in re.finditer(r'(?<!\d)1[3-9]\d{9}(?!\d)',s):add('contact',m[0])
    for m in re.finditer(r'(?<!\d)0\d{2,3}[-\s]?\d{7,8}(?!\d)',s):add('contact',m[0])
    # Preserve the original spoken digits; conversion is solely for candidate validation.
    digits='零〇一幺二两三四五六七八九0123456789'
    number_map=str.maketrans('零〇一幺二两三四五六七八九','0011223456789')
    for m in re.finditer('(?<!['+digits+'])(?:['+digits+'][ \t、，-]*){10}['+digits+'](?!['+digits+'])',s):
        number=re.sub('[^'+digits+']','',m[0]).translate(number_map)
        if re.fullmatch(r'1[3-9]\d{9}',number):add('contact',m[0])
    # Match limited separators directly so the match stays traceable to the source text.
    for word in ['加微信','加薇信','加个微信','加扣扣','加绿泡泡','联系绿泡泡','全网最低','保证收益']:
        pattern=r'[ \t.·、，_-]{0,3}'.join(map(re.escape,word))
        for m in re.finditer(pattern,s):add('claim_cue' if word in ['全网最低','保证收益'] else 'redirect_cue',m[0])
    for pattern in [
        r'(?:点击|打开|访问|下载|搜索|添加|跳转到)[^。！？\n]{0,12}(?:网站|链接|公众号|小程序|站外平台)',
        r'(?:资料|模板|福利|优惠|资源)[^。！？\n]{0,12}(?:私信|联系我|加我|评论.{0,3}领取)',
        r'(?:主页|简介|置顶评论|评论区)[^。！？\n]{0,8}(?:领取|自取|下载|链接|联系方式)',
    ]:
        for m in re.finditer(pattern,s):add('redirect_sentence',m[0])
    for m in re.finditer(r'加(?:我|微|v)|微信|微[信芯]|私信|扫码|进群|主页领取|评论.{0,8}(?:领取|送)|站外|私下(?:交易|转账)|网盘|提取码|返利|代购',s):add('redirect_cue',m[0])
    for m in re.finditer(r'包治|根治|治愈|无副作用|永久有效|百分之百|100%|全网最低|最好|最佳|第一(?!步|次|章|页)|国家级|稳赚|保本|保证收益|躺赚|日入|月入|内部消息|包过',s):add('claim_cue',m[0])
    if channel=='barcode':add('barcode',text)
    return found
