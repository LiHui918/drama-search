import os
import re
import io
import json
import time
import html
import base64
import random
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse, parse_qs, unquote
import requests

UIDS_FILE = "uids.json"
DATA_FILE = "data.json"
MAX_PAGES = int(os.environ.get("MAX_PAGES", "2"))
OCR_MAX_POSTS = int(os.environ.get("OCR_MAX_POSTS", "50"))

DEFAULT_UIDS = ["6346257145", "6333305571", "2914450045", "5615191760", "7454025295"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                  "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
                  "Mobile/15E148 Safari/604.1",
    "Referer": "https://m.weibo.cn/",
    "Accept": "application/json, text/plain, */*",
    "X-Requested-With": "XMLHttpRequest",
}

BLACK_TAGS = {
    "追剧","影视资源","资源","资源分享","网盘资源","免费资源","电视剧","电影","综艺","动漫","纪录片",
    "网盘","百度网盘","夸克网盘","每日更新","更新","更新中","合集","高清","免费","分享","推荐",
    "好剧推荐","剧集","剧集推荐","新剧","热播","热播剧","在线观看","链接","下载","福利","吃瓜",
    "娱乐","八卦","明星","微博","热搜","超话","打卡","日常","生活","心情","吐槽","剧透","预告",
    "花絮","路透","杀青","定档","开播","收官","收视","会员","VIP","活动","抽奖","转发","关注",
    "评论","点赞","私信","粉丝","群","公告","通知","说明","重要","置顶","连载","完结","全集",
    "无删减","中字","双语","字幕","1080p","4K","速存","速看","橘里橘气","百合","GL","BL",
    "双女主","欧美","欧美剧","腐剧","泰剧","日剧","韩剧","美剧","英剧","国产剧","国剧","台剧",
    "港剧","短剧","微短剧","网剧","AI","AI剧","片单","片源","搜剧","求剧","盘搜","剧荒","安利",
    "看剧","追剧打卡","影视","影视分享","资源君","今日分享","每日分享","好剧",
    "泰腐","日腐","韩腐","台腐","中腐","百合剧","双女主剧",
}

DRAMA_PREFIX_RE = re.compile(
    r'^(?:泰剧|日剧|韩剧|美剧|英剧|国产剧|国剧|台剧|港剧|短剧|微短剧|网剧|电视剧|动漫|动画|纪录片|综艺|电影|'
    r'欧美剧|欧美|腐剧|泰腐|日腐|韩腐|台腐|中腐|AI剧|AI|BL|GL|百合剧|百合|双女主剧|双女主|新剧|热播剧|热播|剧集)'
    r'[：:\s\-_·|]*', re.I
)
GENERIC_TAG_RE = re.compile(
    r'(?:分享|推荐|资源|网盘|速存|完结|中字|更新|剧集|影视|追剧|看剧|福利|抽奖|日常|打卡|超话|视频|片单|片源|'
    r'搜剧|求剧|盘搜|安利|合集|连载|无删减|高清|1080|4K|字幕|双语|在线观看|下载|链接|吃瓜|娱乐|八卦|明星|'
    r'热搜|剧荒|看片|片荒|今日|每日|整理|汇总|盘点|解说|剪辑|混剪)'
)
LINE_HINT_RE = re.compile(
    r'^(B|K|U|X|A|BD|百度网盘|百度|夸克网盘|夸克|夸|UC|uc|迅雷网盘|迅雷|阿里云盘|阿里网盘|阿里|115|天翼)[：:\s]',
    re.I
)
INLINE_PREFIX_RE = re.compile(
    r'(?:^|[\s，,；;|、])(B|K|U|X|A|BD|百度网盘|百度|夸克网盘|夸克|夸|UC|uc|迅雷网盘|迅雷|阿里云盘|阿里网盘|阿里|115|天翼)[：:]',
    re.I
)
BARE_LINK_RE = re.compile(
    r'(?:https?://[^\s<>"\'）)】]+)|'
    r'(?:(?:pan\.(?:baidu|quark)\.cn|yun\.baidu\.com|pan\.xunlei\.com|aliyundrive\.com|alipan\.com|'
    r'cloud\.189\.cn|115\.com|drive\.uc\.cn|fast\.uc\.cn|pan\.uc\.cn|t\.cn)/[^\s<>"\'）)】]+)',
    re.I
)
LINK_MARK_RE = re.compile(r'\[LINK:([^\]]+)\]')
LINK_MARK_ALL_RE = re.compile(r'\[LINK:[^\]]+\]')

OCR_ENGINE = None
OCR_LOADED = False

def get_ocr_engine():
    global OCR_ENGINE, OCR_LOADED
    if OCR_LOADED:
        return OCR_ENGINE
    OCR_LOADED = True
    try:
        from rapidocr_onnxruntime import RapidOCR
        OCR_ENGINE = RapidOCR()
        print("OCR 引擎已加载")
    except Exception as e:
        print("OCR 不可用:", e)
        OCR_ENGINE = None
    return OCR_ENGINE

def now_cn():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")

def sleep_rand(a=1.5, b=3.0):
    time.sleep(a + random.random() * (b - a))

def html_to_text(s):
    if not s:
        return ""
    s = re.sub(r'<br\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]+>', '', s)
    return html.unescape(s).replace('\u00a0', ' ').strip()

def strip_link_markers(s):
    return LINK_MARK_ALL_RE.sub(' ', str(s or ''))

def collapse_ocr_spaces(s):
    t = str(s or '').replace('\u00a0', ' ')
    for _ in range(4):
        t = re.sub(r'([\u4e00-\u9fff])[ \t\u3000]+(?=[\u4e00-\u9fffA-Za-z0-9])', r'\1', t)
        t = re.sub(r'([A-Za-z0-9])[ \t\u3000]+(?=[\u4e00-\u9fff])', r'\1', t)
    return re.sub(r'[ \t\u3000]+', ' ', t).strip()

def clean_drama_name(s):
    if not s:
        return ""
    t = collapse_ocr_spaces(s)
    t = re.sub(r'^[《【\[#「『“"\'`\s]+', '', t)
    t = re.sub(r'[》】\]#」』”"\'`\s]+$', '', t)
    t = re.sub(r'超话$', '', t).strip()
    stripped = DRAMA_PREFIX_RE.sub('', t).strip()
    if len(stripped) >= 2:
        t = stripped
    t = re.sub(r'^(?:剧名|片名|影视名|名称)[：:\s]+', '', t, flags=re.I).strip()
    t = re.sub(r'^[，,。.、！!？?：:；;|\-_/\\]+', '', t)
    t = re.sub(r'[，,。.、！!？?：:；;|\-_/\\]+$', '', t).strip()
    if len(t) < 2 or len(t) > 50 or t in BLACK_TAGS:
        return ""
    return t

def extract_drama(text, username=""):
    s = strip_link_markers(text)
    if not s.strip():
        return ""
    uname = str(username or "").strip()
    for m in re.finditer(r'《([^《》\n]{1,80})》', s):
        c = clean_drama_name(m.group(1))
        if c:
            return c
    named = re.search(r'(?:剧名|片名|影视名|名称)[：:\s]+([^\n\r]{1,60})', s)
    if named:
        c = clean_drama_name(re.split(r'[，,。|｜\n]', named.group(1))[0])
        if c and not GENERIC_TAG_RE.search(c):
            return c
    brackets = []
    for m in re.finditer(r'【([^【】\n]{1,60})】', s):
        raw = m.group(1).strip()
        if not raw or raw in BLACK_TAGS or GENERIC_TAG_RE.search(raw):
            continue
        c = clean_drama_name(raw)
        if c and not GENERIC_TAG_RE.search(c):
            brackets.append(c)
    if len(brackets) == 1:
        return brackets[0]
    raw_tags = [m.group(1).strip() for m in re.finditer(r'#([^#\n]{1,60})#', s) if m.group(1).strip()]
    for raw in raw_tags:
        if raw in BLACK_TAGS:
            continue
        stripped = DRAMA_PREFIX_RE.sub('', raw).strip()
        if stripped and stripped != raw:
            c = clean_drama_name(stripped)
            if c and not GENERIC_TAG_RE.search(c):
                return c
    has_ctx = bool(re.search(r'(?:提取码|密码|夸克|百度|网盘|pan\.|速存|资源|B[：:]|K[：:]|U[：:]|X[：:])', s, re.I))
    cands = []
    for raw in raw_tags:
        if raw in BLACK_TAGS or GENERIC_TAG_RE.search(raw) or re.match(r'^\d{4}$', raw):
            continue
        if uname and (raw == uname or uname in raw):
            continue
        c = clean_drama_name(raw)
        if c and not GENERIC_TAG_RE.search(c) and 2 <= len(c) <= 24:
            cands.append(c)
    if len(cands) == 1 and has_ctx:
        return cands[0]
    return ""

def extract_dramas_from_image_text(text, username=""):
    raw = str(text or '').replace('\r', '\n')
    out, seen = [], set()
    def push(d):
        d = collapse_ocr_spaces(d)
        if not d or len(d) < 2 or len(d) > 40 or d in BLACK_TAGS or GENERIC_TAG_RE.search(d):
            return
        if re.search(r'(?:提取码|密码|网盘|百度|夸克|UC|迅雷|更新|完结|全集|中字|高清|1080|4K|扫码|关注)', d):
            return
        k = re.sub(r'\s+', '', d).lower()
        if not k or seen.has(k):
            return
        seen.add(k)
        out.append(d)
    for m in re.finditer(r'《([^《》\n]{1,80})》', raw):
        push(clean_drama_name(m.group(1)))
    if not out:
        for line in re.split(r'\n+', raw):
            line = collapse_ocr_spaces(line)
            line = re.sub(r'^[\s•·●○\d\.、\)）\-_]+', '', line).strip()
            if not line or re.match(r'^[\d\s\.\-_/:]+$', line):
                continue
            if username and (line == username or username in line):
                continue
            push(clean_drama_name(line))
    if not out:
        d = extract_drama(raw, username)
        if d:
            push(d)
    return out[:10]

def extract_code(text):
    m = re.search(r'(?:提取码|密码|访问码|口令)[：:\s]*([A-Za-z0-9]{4,12})', str(text or ''))
    return m.group(1) if m else ""

def try_base64(s):
    s = str(s or '')
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            t = s.replace('-', '+').replace('_', '/')
            pad = '=' * (-len(t) % 4)
            d = decoder((t + pad).encode('ascii')).decode('utf-8', 'ignore')
            if re.match(r'^https?://', d, re.I):
                return d
        except Exception:
            pass
    return ""

def cloud_platform_of(url):
    if not url:
        return ""
    try:
        s = str(url).strip()
        if s.startswith('//'):
            s = 'https:' + s
        if not re.match(r'^https?://', s, re.I):
            s = 'https://' + s
        u = urlparse(s)
        h = (u.hostname or '').lower()
        path = (u.path or '').lower()
        if h == 'pan.baidu.com' or h.endswith('.pan.baidu.com') or h == 'yun.baidu.com' or h.endswith('.yun.baidu.com'):
            return "百度(B)"
        if h == 'pan.quark.cn' or h.endswith('.pan.quark.cn') or h == 'quark.cn' or h.endswith('.quark.cn'):
            return "夸克(K)"
        if h in ('drive.uc.cn','fast.uc.cn','pan.uc.cn') or h.endswith('.drive.uc.cn') or h.endswith('.fast.uc.cn') or h.endswith('.pan.uc.cn') or (h.endswith('uc.cn') and '/s/' in path):
            return "UC(U)"
        if h == 'pan.xunlei.com' or h.endswith('.pan.xunlei.com') or h.endswith('xunlei.com'):
            return "迅雷(X)"
        if 'aliyundrive.com' in h or 'alipan.com' in h:
            return "阿里(A)"
        if h == '115.com' or h.endswith('.115.com'):
            return "115"
        if 'cloud.189.cn' in h:
            return "天翼"
    except Exception:
        pass
    return ""

def decode_sina_url(url):
    if not url:
        return ""
    u = html.unescape(str(url).strip())
    if u.startswith('//'):
        u = 'https:' + u
    if not re.match(r'^https?://', u, re.I):
        u = 'https://' + u
    u = re.sub(r'^http://', 'https://', u, flags=re.I)
    if cloud_platform_of(u):
        return u
    for _ in range(4):
        try:
            p = urlparse(u)
            if 'sinaurl' in (p.netloc or '').lower() or 'sinaurl' in (p.path or '').lower():
                qs = parse_qs(p.query)
                target = ""
                for k in ("u","toasturl","url","target","link"):
                    if qs.get(k):
                        target = qs[k][0]
                        break
                if not target:
                    break
                nxt = unquote(target)
                if re.match(r'^https?://', nxt, re.I):
                    u = nxt
                    continue
                b = try_base64(nxt)
                if b:
                    u = b
                    continue
                if re.match(r'^https?://', target, re.I):
                    u = target
                    continue
                b2 = try_base64(target)
                if b2:
                    u = b2
                    continue
            break
        except Exception:
            break
    return u

def url_pwd(url):
    try:
        qs = parse_qs(urlparse(url).query)
        for k in ("pwd","password","passcode"):
            if qs.get(k):
                return qs[k][0]
    except Exception:
        pass
    return ""

def is_hard_junk_link(url):
    if not url:
        return True
    s = str(url)
    try:
        p = urlparse(s if re.match(r'^https?://', s, re.I) else 'https://' + s)
        host = (p.hostname or '').lower()
        href = p.geturl().lower()
        if re.search(r'sinaimg\.cn|video\.weibo|f\.weibo\.cn|passport\.weibo', host):
            return True
        if 'containerid=' in href or '/search?' in href or '/tv/show/' in href:
            return True
        if re.search(r'weibo\.(com|cn)/(status|detail|n/|[0-9]+/[a-zA-Z0-9]+)', href) and 'sinaurl' not in href:
            return True
    except Exception:
        return bool(re.search(r'sinaimg|video\.weibo', s, re.I))
    return False

def add_url_map(mp, key, val):
    if not key or not val:
        return
    k = str(key).strip()
    mp[k] = val
    mp[re.sub(r'^https?:', '//', k, flags=re.I)] = val
    mp[re.sub(r'^http:', 'https:', k, flags=re.I)] = val
    mp[re.sub(r'^https:', 'http:', k, flags=re.I)] = val

def build_marked_mblog(mblog):
    html_content = ""
    if isinstance(mblog.get('longText'), dict) and mblog['longText'].get('longTextContent'):
        html_content = mblog['longText']['longTextContent']
    if not html_content:
        html_content = mblog.get('text') or ''
    raw_text = html_to_text(html_content)
    url_map = {}
    for u in (mblog.get('url_struct') or []):
        short = u.get('short_url') or ''
        longu = u.get('long_url') or u.get('ori_url') or u.get('url') or short
        if short:
            add_url_map(url_map, short, longu)
        if u.get('url'):
            add_url_map(url_map, u.get('url'), longu)
    def repl_a(m):
        attrs = m.group(1) or ''
        inner = m.group(2) or ''
        hm = re.search(r'href=["\']([^"\']+)["\']', attrs, re.I) or re.search(r'data-url=["\']([^"\']+)["\']', attrs, re.I)
        href = html.unescape(hm.group(1)).strip() if hm else ''
        label = html.unescape(re.sub(r'<[^>]+>', '', inner)).strip() or '网页链接'
        mapped = url_map.get(href) or url_map.get(re.sub(r'^https?:', '//', href, flags=re.I)) or href
        real = decode_sina_url(mapped)
        if real and re.match(r'^https?://', real, re.I) and not is_hard_junk_link(real):
            return f' [LINK:{real}]{label} '
        return f' {label} '
    marked = re.sub(r'<a\b([^>]*)>(.*?)</a>', repl_a, html_content, flags=re.S | re.I)
    marked = re.sub(r'<br\s*/?>', '\n', marked, flags=re.I)
    marked = re.sub(r'<[^>]+>', '', marked)
    marked = html.unescape(marked).replace('\u00a0', ' ')
    return marked, raw_text

def split_marked_blocks(marked):
    text = str(marked or '')
    matches = []
    for m in re.finditer(r'(?:^|\n)[ \t]*([1-9]\d?)[\.、．\)）][ \t]*', text):
        start = m.start() + (1 if m.group(0).startswith('\n') else 0)
        matches.append((start, int(m.group(1))))
    if len(matches) >= 2:
        books = len(re.findall(r'《[^《》\n]+》', text))
        codes = len(re.findall(r'(?:提取码|密码)[：:\s]', text))
        link_count = len(re.findall(r'\[LINK:', text))
        if books >= 2 or codes >= 2 or (books >= 1 and link_count >= 2) or len(text) > 300:
            blocks = []
            for i, (start, num) in enumerate(matches):
                end = matches[i + 1][0] if i + 1 < len(matches) else len(text)
                block = text[start:end].strip()
                if block:
                    blocks.append((num, block))
            valid = [b for b in blocks if re.search(r'《|\[LINK:|https?://|提取码|密码|B[：:]|K[：:]|U[：:]|X[：:]', b[1], re.I)]
            if len(valid) >= 2:
                return valid
    return [(0, text.strip())]

def hint_from_token(tok):
    t = str(tok or '').strip().lower()
    if t in ('b','bd','百度','百度网盘'): return "百度(B)"
    if t in ('k','夸','夸克','夸克网盘'): return "夸克(K)"
    if t in ('u','uc','uc网盘'): return "UC(U)"
    if t in ('x','迅雷','迅雷网盘'): return "迅雷(X)"
    if t in ('a','阿里','阿里云盘','阿里网盘'): return "阿里(A)"
    if t == '115': return "115"
    if t == '天翼': return "天翼"
    return ""

def extract_links_from_marked_block(block_text, local_code='', global_code=''):
    lines = str(block_text or '').splitlines()
    found = []
    pending_hint = ""
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            pending_hint = ""
            continue
        mh = LINE_HINT_RE.match(line)
        line_hint = hint_from_token(mh.group(1)) if mh else ""
        prefixes = []
        for pm in INLINE_PREFIX_RE.finditer(line):
            h = hint_from_token(pm.group(1))
            if h:
                prefixes.append((pm.start(), pm.end(), h))
        def hint_before(pos):
            best = ""
            for s, e, h in prefixes:
                if s < pos:
                    best = h
                else:
                    break
            return best or line_hint or pending_hint
        found_in_line = False
        for m in LINK_MARK_RE.finditer(line):
            found.append({"url": m.group(1).strip(), "hint": hint_before(m.start()), "context": line})
            found_in_line = True
        masked = LINK_MARK_ALL_RE.sub(lambda x: ' ' * len(x.group(0)), line)
        for m in BARE_LINK_RE.finditer(masked):
            raw_u = line[m.start():m.end()].strip()
            raw_u = re.sub(r'[，,。.;；]+$', '', raw_u)
            if not raw_u:
                continue
            if not re.match(r'^https?://', raw_u, re.I):
                raw_u = 'https://' + raw_u
            found.append({"url": decode_sina_url(raw_u), "hint": hint_before(m.start()), "context": line})
            found_in_line = True
        if line_hint:
            pending_hint = "" if found_in_line else line_hint
        elif found_in_line:
            pending_hint = ""
    post_code = local_code or global_code or ""
    resolved = []
    for x in found:
        url = decode_sina_url(x['url'])
        if not url or not re.match(r'^https?://', url, re.I) or is_hard_junk_link(url):
            continue
        resolved.append({"url": url, "hint": x['hint'], "context": x['context'], "host_plat": cloud_platform_of(url)})
    has_non_baidu = False
    for x in resolved:
        if x['host_plat'] and '百度' not in x['host_plat']:
            has_non_baidu = True
        if not x['host_plat'] and x['hint'] and '百度' not in x['hint']:
            has_non_baidu = True
    items, seen = [], set()
    for x in resolved:
        url = x['url']
        is_short = bool(re.search(r'sinaurl', url, re.I) or re.search(r'^https?://t\.cn/', url, re.I))
        plat = x['host_plat'] or x['hint']
        if not plat:
            if is_short and re.search(r'(提取码|密码|百度|夸克|UC|迅雷|网盘|B[：:]|K[：:]|U[：:]|X[：:])', x['context'] + ' ' + post_code, re.I):
                plat = "短链(t.cn)"
            else:
                continue
        if 'UC' in plat or plat in ('u','U'): plat = "UC(U)"
        elif '迅雷' in plat: plat = "迅雷(X)"
        elif '阿里' in plat: plat = "阿里(A)"
        elif '百度' in plat: plat = "百度(B)"
        elif '夸克' in plat: plat = "夸克(K)"
        key = url + '|' + plat
        if key in seen:
            continue
        seen.add(key)
        url_code = url_pwd(url)
        code = url_code
        code_source = "url" if url_code else ""
        if not code and post_code:
            if '百度' in plat:
                if not has_non_baidu:
                    code = post_code
                    code_source = "post"
            else:
                code = post_code
                code_source = "post"
        items.append({"platform": plat, "url": url, "code": code, "code_source": code_source})
    return items

def extract_mblogs_from_cards(obj, out=None):
    if out is None:
        out = []
    if isinstance(obj, dict):
        if isinstance(obj.get('mblog'), dict):
            out.append(obj['mblog'])
        if isinstance(obj.get('card_group'), list):
            for g in obj['card_group']:
                extract_mblogs_from_cards(g, out)
    elif isinstance(obj, list):
        for x in obj:
            extract_mblogs_from_cards(x, out)
    return out

def extract_image_urls(mblog):
    urls = []
    for pic in (mblog.get('pics') or []):
        if not isinstance(pic, dict):
            continue
        u = ''
        large = pic.get('large')
        if isinstance(large, dict):
            u = large.get('url') or ''
        u = u or pic.get('url') or ''
        u = str(u).strip()
        if not u:
            continue
        if u.startswith('//'):
            u = 'https:' + u
        u = re.sub(r'^http://', 'https://', u, flags=re.I)
        if u not in urls:
            urls.append(u)
    return urls

def download_image(url, session):
    try:
        headers = {**HEADERS, 'Referer': 'https://m.weibo.cn/'}
        r = session.get(url, headers=headers, timeout=15)
        if r.status_code != 200 or len(r.content) < 3000:
            r = session.get(url, headers={**HEADERS, 'Referer': 'https://weibo.com/'}, timeout=15)
        if r.status_code == 200 and len(r.content) >= 3000:
            return r.content
    except Exception:
        pass
    return b''

def ocr_image_bytes(data):
    if not data:
        return ""
    engine = get_ocr_engine()
    if engine is None:
        return ""
    try:
        from PIL import Image
        import numpy as np
        img = Image.open(io.BytesIO(data)).convert('RGB')
        w, h = img.size
        if max(w, h) > 1400:
            scale = 1400 / float(max(w, h))
            img = img.resize((int(w * scale), int(h * scale)))
        arr = np.array(img)
        result, _ = engine(arr)
        if not result:
            return ""
        lines = []
        for item in result:
            if not item or len(item) < 3:
                continue
            txt = str(item[1] or '').strip()
            try:
                score = float(item[2])
            except Exception:
                score = 0
            if txt and score >= 0.35:
                lines.append(txt)
        return "\n".join(lines).strip()
    except Exception as e:
        print("  OCR 单图失败:", e)
        return ""

def fetch_long_text(session, mid):
    if not mid:
        return ""
    try:
        r = session.get(f"https://m.weibo.cn/statuses/extend?id={mid}", timeout=15)
        if r.status_code == 200:
            data = r.json()
            return ((data.get('data') or {}).get('longTextContent')) or ""
    except Exception:
        pass
    return ""

def normalize_record(r):
    raw_links = r.get('link_items') if isinstance(r.get('link_items'), list) else []
    links = []
    for x in raw_links:
        if not isinstance(x, dict):
            continue
        url = decode_sina_url(x.get('url') or '')
        if not url or is_hard_junk_link(url):
            continue
        if re.search(r'weibo\.(com|cn)', url, re.I) and 'sinaurl' not in url.lower():
            continue
        plat = cloud_platform_of(url) or x.get('platform') or '短链(t.cn)'
        if 'UC' in plat or plat in ('u','U'): plat = 'UC(U)'
        elif '迅雷' in plat: plat = '迅雷(X)'
        elif '阿里' in plat: plat = '阿里(A)'
        elif '百度' in plat: plat = '百度(B)'
        elif '夸克' in plat: plat = '夸克(K)'
        url_code = url_pwd(url)
        code = url_code or x.get('code') or ''
        code_source = x.get('code_source') or ('url' if url_code else ('post' if code else ''))
        if not code and r.get('text') and any(k in plat for k in ('夸克','UC','迅雷','短链')):
            c = extract_code(r.get('text'))
            if c:
                code = c
                code_source = 'post'
        links.append({"platform": plat, "url": url, "code": code, "code_source": code_source})
    seen, dedup = set(), []
    for x in links:
        if x['url'] in seen:
            continue
        seen.add(x['url'])
        dedup.append(x)
    drama_list = []
    for d in (r.get('drama_list') or []):
        d = collapse_ocr_spaces(d)
        if d and d not in drama_list:
            drama_list.append(d)
    drama = collapse_ocr_spaces(r.get('drama') or '')
    drama_source = r.get('drama_source') or ''
    if r.get('drama_manual') and drama:
        drama_source = 'manual'
    elif not drama and r.get('text') and drama_source != 'image':
        d = extract_drama(r.get('text'), r.get('username') or '')
        if d:
            drama = d
            drama_source = 'text'
    if drama and drama not in drama_list:
        drama_list.insert(0, drama)
    return {
        "uid": str(r.get('uid') or ''),
        "username": r.get('username') or '',
        "mid": str(r.get('mid') or r.get('id') or ''),
        "sub_index": int(r.get('sub_index') or 0),
        "block_index": int(r.get('block_index') or 0),
        "multi_index": 0,
        "drama_total": len(drama_list) if len(drama_list) > 1 else 0,
        "created_at": r.get('created_at') or '',
        "drama": drama,
        "drama_list": drama_list,
        "drama_source": drama_source,
        "drama_manual": bool(r.get('drama_manual')),
        "text": r.get('text') or '',
        "image_text": str(r.get('image_text') or r.get('ocr_text') or '')[:2000],
        "link_items": dedup,
        "post_url": r.get('post_url') or '',
        "comments_checked": bool(r.get('comments_checked')),
    }

def record_key(r):
    base = r.get('mid') or r.get('post_url') or f"{r.get('drama','')}|{r.get('created_at','')}"
    sub = int(r.get('sub_index') or 0)
    return f"{base}#{sub}" if sub else str(base)

def apply_ocr_to_recs(recs, mblog, session, old_map, ocr_counter):
    if not recs:
        return
    missing = [r for r in recs if not r.get('drama') and not r.get('drama_manual') and r.get('link_items')]
    if not missing:
        return
    cached_text = ''
    all_checked = True
    for r in missing:
        old = old_map.get(record_key(r)) if old_map else None
        if old and (old.get('image_text') or old.get('ocr_checked')):
            if not cached_text and old.get('image_text'):
                cached_text = old['image_text']
            if old.get('drama_source') == 'image' and old.get('drama') and not r.get('drama'):
                r['drama'] = old['drama']
                r['drama_list'] = old.get('drama_list') or [old['drama']]
                r['drama_source'] = 'image'
        else:
            all_checked = False
    if all_checked:
        for r in missing:
            if not r.get('image_text') and cached_text:
                r['image_text'] = cached_text
        return
    if get_ocr_engine() is None:
        return
    if ocr_counter.get('posts', 0) >= OCR_MAX_POSTS:
        return
    pics = extract_image_urls(mblog)
    if not pics:
        return
    print(f"  对缺剧名帖子做图片 OCR，共 {min(len(pics), 1)} 张图")
    texts = []
    for url in pics[:1]:
        data = download_image(url, session)
        if not data:
            continue
        txt = ocr_image_bytes(data)
        if txt:
            texts.append(txt)
        time.sleep(0.3 + random.random() * 0.5)
    ocr_text = "\n".join(texts).strip()[:2000]
    ocr_counter['posts'] = ocr_counter.get('posts', 0) + 1
    dramas = extract_dramas_from_image_text(ocr_text, mblog.get('user', {}).get('screen_name', '')) if ocr_text else []
    for r in missing:
        r['image_text'] = ocr_text
        if dramas and not r.get('drama'):
            r['drama'] = dramas[0]
            r['drama_list'] = dramas
            r['drama_source'] = 'image'
            r['drama_total'] = len(dramas) if len(dramas) > 1 else 0

def process_mblog(mblog, uid_fallback, session, old_map=None, ocr_counter=None):
    if not mblog.get('longText') and mblog.get('isLongText'):
        mid = str(mblog.get('mid') or mblog.get('id') or '')
        ext = fetch_long_text(session, mid)
        if ext:
            mblog['longText'] = {"longTextContent": ext}
        time.sleep(0.5 + random.random() * 0.6)
    marked, raw_text = build_marked_mblog(mblog)
    blocks = split_marked_blocks(marked)
    global_code = extract_code(raw_text)
    user = mblog.get('user') or {}
    uid = str(user.get('idstr') or user.get('id') or uid_fallback or '')
    username = user.get('screen_name') or ''
    mid = str(mblog.get('mid') or mblog.get('id') or '')
    bid = mblog.get('bid') or ''
    post_url = f"https://m.weibo.cn/status/{bid}" if bid else (f"https://m.weibo.cn/detail/{mid}" if mid else '')
    recs = []
    for idx, (num, block) in enumerate(blocks):
        block_plain = strip_link_markers(block).strip()
        local_code = extract_code(block_plain)
        drama = extract_drama(block_plain, username)
        link_items = extract_links_from_marked_block(block, local_code, global_code)
        if not link_items and not drama:
            continue
        block_index = (num or (idx + 1)) if len(blocks) > 1 else 0
        rec = normalize_record({
            "uid": uid,
            "username": username,
            "mid": mid,
            "sub_index": block_index,
            "block_index": block_index,
            "multi_index": 0,
            "drama_total": 0,
            "created_at": mblog.get('created_at') or '',
            "drama": drama,
            "drama_list": [drama] if drama else [],
            "drama_source": "text" if drama else "",
            "drama_manual": False,
            "text": (block_plain if len(blocks) > 1 else raw_text)[:1500],
            "image_text": "",
            "link_items": link_items,
            "comments_checked": False,
            "post_url": post_url,
        })
        recs.append(rec)
    if recs and ocr_counter is not None:
        apply_ocr_to_recs(recs, mblog, session, old_map or {}, ocr_counter)
    return recs

def fetch_uid(session, uid, max_pages, old_map, ocr_counter):
    results = []
    for page in range(1, max_pages + 1):
        url = f"https://m.weibo.cn/api/container/getIndex?type=uid&value={uid}&containerid=107603{uid}&page={page}"
        print(f"抓取 UID {uid} 第 {page}/{max_pages} 页...")
        try:
            r = session.get(url, timeout=20)
        except Exception as e:
            print("  请求异常:", e)
            break
        if r.status_code in (418, 429):
            print(f"  触发频控 HTTP {r.status_code}，停止该博主")
            break
        if r.status_code != 200:
            print(f"  HTTP {r.status_code}，停止该博主")
            break
        try:
            data = r.json()
        except Exception:
            print("  返回不是 JSON，可能 Cookie 失效")
            break
        cards = (data.get('data') or {}).get('cards') or []
        mblogs = extract_mblogs_from_cards(cards)
        if not mblogs:
            break
        for mblog in mblogs:
            recs = process_mblog(mblog, uid, session, old_map, ocr_counter)
            results.extend(recs)
        sleep_rand(1.5, 3.0)
    return results

def load_existing():
    if not os.path.exists(DATA_FILE):
        return []
    try:
        data = json.load(open(DATA_FILE, 'r', encoding='utf-8'))
        recs = data.get('records', []) if isinstance(data, dict) else data
        if not isinstance(recs, list):
            recs = []
        return [normalize_record(r) for r in recs if isinstance(r, dict)]
    except Exception as e:
        print("读取旧 data.json 失败:", e)
        return []

def merge_records(old_recs, incoming, monitored_set):
    map_old = {record_key(r): r for r in old_recs}
    for old in old_recs:
        if old.get('drama_manual') and old.get('drama'):
            base = old.get('mid') or old.get('post_url')
            matched = [x for x in incoming if (x.get('mid') or x.get('post_url')) == base]
            if matched and not any(x.get('drama_manual') for x in matched):
                matched[0]['drama'] = old['drama']
                matched[0]['drama_manual'] = True
                matched[0]['drama_source'] = 'manual'
    for r in incoming:
        key = record_key(r)
        old = map_old.get(key)
        if old:
            if old.get('drama_manual') and old.get('drama'):
                r['drama'] = old['drama']
                r['drama_manual'] = True
                r['drama_source'] = 'manual'
            if not r.get('drama') and old.get('drama_source') == 'image' and old.get('drama'):
                r['drama'] = old['drama']
                r['drama_list'] = old.get('drama_list') or [old['drama']]
                r['drama_source'] = 'image'
            if not r.get('link_items') and old.get('link_items'):
                r['link_items'] = old['link_items']
            if not r.get('image_text') and old.get('image_text'):
                r['image_text'] = old['image_text']
            if not r.get('username') and old.get('username'):
                r['username'] = old['username']
            if not r.get('comments_checked') and old.get('comments_checked'):
                r['comments_checked'] = True
        map_old[key] = r
    records = list(map_old.values())
    return [r for r in records if (r.get('link_items') or r.get('drama_manual') or r.get('drama_source') == 'image' or (r.get('uid') in monitored_set and r.get('drama')))]

def load_uids():
    if os.path.exists(UIDS_FILE):
        try:
            arr = json.load(open(UIDS_FILE, 'r', encoding='utf-8'))
            if isinstance(arr, list):
                uids = [str(x).strip() for x in arr if str(x).strip()]
                if uids:
                    return uids
        except Exception as e:
            print("读取 uids.json 失败:", e)
    return DEFAULT_UIDS

def main():
    cookie = os.environ.get('WEIBO_COOKIE', '').strip()
    if not cookie:
        print("缺少环境变量 WEIBO_COOKIE")
        raise SystemExit(1)
    uids = load_uids()
    monitored_set = set(uids)
    session = requests.Session()
    session.headers.update({**HEADERS, "Cookie": cookie})
    old_records = load_existing()
    old_map = {record_key(r): r for r in old_records}
    ocr_counter = {"posts": 0}
    all_incoming = []
    for uid in uids:
        recs = fetch_uid(session, uid, MAX_PAGES, old_map, ocr_counter)
        all_incoming.extend(recs)
        print(f"UID {uid} 抓到 {len(recs)} 条；OCR 已处理 {ocr_counter['posts']} 帖")
        sleep_rand(2.0, 4.0)
    records = merge_records(old_records, all_incoming, monitored_set)
    out = {"updated_at": now_cn(), "records": records}
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    total_links = sum(len(r.get('link_items') or []) for r in records)
    ocr_count = sum(1 for r in records if r.get('image_text'))
    print(f"完成：共 {len(records)} 条，{total_links} 个链接，{ocr_count} 条含图内识别文字；本次抓取 {len(all_incoming)} 条")

if __name__ == '__main__':
    main()
