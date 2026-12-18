# -*- coding: utf-8 -*-
# 影探4K：由 影探4k.js 移植到鱼壳 webhtv 站点注入使用的 Python Spider。
# 用法：把本文件放到手机 /sdcard/py/影探4K.py，站点配置 api 填 file:///sdcard/py/影探4K.py
import base64
import json
import re
import time
import urllib.parse

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

try:
    from base.spider import Spider
except ImportError:
    import sys
    sys.path.append('..')
    from base.spider import Spider

KEY = 'yingtan4k'
HOST = 'http://cms.lyyytv.cn'
CMS_KEY = 'wP5bvxoc3yv7FoBQENFZuAF0EUYr4LTy'
# CMS 下发的自有源 CDN 主机会轮换为别名域（my4kjx），该域整机 403（任何路径/UA/Referer 都拒），
# 而解析通道只认原始域 ym4kjx；解析前按此表改回原始域，路径不变。
SITE_CDN_ALIASES = {'my4kjx.lyyytv.cn': 'ym4kjx.lyyytv.cn'}

# 解析接口（fys.lyyytv.cn）：通道号会轮换，已知通道全失败时按 PARSE_SCAN 兜底扫描
PARSE_BASE = 'http://fys.lyyytv.cn/api/index'
PARSE_APPID = '10001'
# site=站点自有云盘源直链，third=第三方官网页（爱奇艺/优酷/腾讯/B站/芒果）
PARSE_IDS = {'site': (16,), 'third': (13,)}
PARSE_SCAN = range(5, 26)
PARSE_SCAN_TIMEOUT = 10
# 扫描探针间隔：请求过密会触发 fys 的防火墙（整站 444 数分钟）
PARSE_SCAN_DELAY = 1.5
# 触发防火墙后的冷却时间，期间不再请求解析接口；连续命中按 300/600/1200s 递增
# （封禁期内每发一次请求都可能把封禁窗口重新计时，别急着试探）
PARSE_BLOCK_COOLDOWN = 300
PARSE_BLOCK_MAX_STRIKES = 3
# 一次全量扫描全部落空后的冷却时间，避免连续播放反复全量试
PARSE_SCAN_COOLDOWN = 60
# 已确认通道连续失败多少次后放开重新扫描（本进程首次失败不受此限）
PARSE_RESCAN_AFTER = 2
# 第三方官方平台：走第三方通道解析，失败才交壳内解析
THIRD_PARTY_HOSTS = ('iqiyi.com', 'youku.com', 'bilibili.com', 'qq.com', 'mgtv.com')
HEADERS = {'User-Agent': 'okhttp/4.12.0'}
# 解析请求/回源头：对齐 JS 的 PH，避免 gzip 花屏
PARSE_HEADERS = {'User-Agent': 'okhttp/4.12.0', 'Accept-Encoding': 'identity'}
# 解析接口用持久 Session：站点防火墙按会话计数，不带 cookie 的裸请求容易被判成 CC 攻击封 IP
_parse_session = requests.Session()
_parse_session.headers.update(PARSE_HEADERS)

# baidu.con 前缀加密常量（对齐 yt4k.js）
DEC_PREFIX = 'https://baidu.con/'
# 解析重试轮数与退避基数（秒）
PARSE_ROUNDS = 3
PARSE_BACKOFF = 0.35
# 同一原始地址解析结果缓存窗口（秒）
PLAY_CACHE_TTL = 120

PAGE_LIMIT = 20
FILTER_NAMES = {
    'class': '类型', 'area': '地区', 'lang': '语言', 'year': '年份',
    'star': '主演', 'director': '导演', 'state': '状态', 'version': '版本',
    'letter': '字母', 'by': '排序', 'sort': '顺序',
}
HOME_CACHE_TTL = 6 * 3600

_BASE64_RE = re.compile(r'(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?')
_LDMAX_RE = re.compile(r'^https?://ldmax\.cooom/', re.I)
_MEDIA_RE = re.compile(r'\.(?:mp4|m3u8?|flv|avi|mkv|ts|mov|wmv|webm|m4v|mpd)$', re.I)

_home_cache = {}
_play_cache = {}
# family -> 上次命中的通道号 / 已知通道连续失败次数
_parse_id_active = {}
_parse_fail = {}
# 解析接口防火墙封禁截止时间戳
_parse_block_until = 0
# 连续命中防火墙的次数，用于递增冷却
_parse_block_strikes = 0
# 全量扫描落空后的冷却截止时间戳
_parse_scan_until = 0


def text(value):
    return '' if value is None else str(value).strip()


def page_of(value):
    m = re.match(r'\s*[+-]?\d+', '' if value is None else str(value))
    n = int(m.group(0)) if m else 0
    return max(1, n) if n else 1


def list_of(value):
    return value if isinstance(value, list) else []


def object_of(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except Exception:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def get_json(url, headers=None, timeout=15):
    headers = HEADERS if headers is None else headers
    rsp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    try:
        data = object_of(rsp.json())
    except Exception:
        data = {}
    if not data:
        raise Exception('影探4K：接口未返回有效 JSON')
    return data


def cms(path, params=None):
    params = params or {}
    query = urllib.parse.urlencode(params)
    data = get_json('%s/api.php/app/%s?%s' % (HOST, path, query))
    code = data.get('code')
    if code is not None:
        try:
            ok = int(code) in (1, 200)
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise Exception('影探4K：CMS 请求失败')
    return data


def decode_base64(value):
    clean = re.sub(r'\s+', '', text(value))
    if not clean or not _BASE64_RE.fullmatch(clean):
        return None
    try:
        return base64.b64decode(clean)
    except Exception:
        return None


def decrypt_lvdou(value):
    """对齐 JS decUrlOne：lvdou+ → 前16 key/后16 iv AES/CBC/PKCS7"""
    original = text(value)
    if not original.startswith('lvdou+'):
        return original
    if not CMS_KEY:
        return original
    try:
        encrypted = decode_base64(original[6:])
        if not encrypted:
            return original
        key = CMS_KEY[:16].encode('utf-8')
        iv = CMS_KEY[16:32].encode('utf-8') if len(CMS_KEY) >= 32 else key
        cipher = AES.new(key, AES.MODE_CBC, iv)
        plain = unpad(cipher.decrypt(encrypted), AES.block_size)
        result = plain.decode('utf-8', errors='replace').strip()
        if result.startswith('http'):
            return result
    except Exception:
        pass
    return original


def is_http_url(value):
    try:
        parsed = urllib.parse.urlparse(text(value))
        return parsed.scheme in ('http', 'https') and bool(parsed.netloc)
    except Exception:
        return False


def is_site_url(value):
    if not is_http_url(value):
        return False
    host = (urllib.parse.urlparse(text(value)).hostname or '').lower()
    return host == 'lyyytv.cn' or host.endswith('.lyyytv.cn')


def is_ldmax_url(value):
    return bool(_LDMAX_RE.match(text(value)))


def canonical_site_url(value):
    """自有源 CDN 别名域改回解析通道认的原始域（my4kjx → ym4kjx），保留路径与查询。"""
    original = text(value)
    if not is_http_url(original):
        return original
    parsed = urllib.parse.urlparse(original)
    host = (parsed.hostname or '').lower()
    canonical = SITE_CDN_ALIASES.get(host)
    if not canonical:
        return original
    netloc = canonical if parsed.port is None else '%s:%d' % (canonical, parsed.port)
    return urllib.parse.urlunparse(parsed._replace(netloc=netloc))


def decrypt_ldmax(value, depth=0):
    """兼容老加密：ldmax.cooom 前缀"""
    if depth > 5:
        return ''
    url = text(value)
    decoded = decode_base64(url)
    if decoded:
        url = re.sub(r'\s+', '', decoded.decode('utf-8', errors='replace'))
    if not is_ldmax_url(url):
        return url
    path = _LDMAX_RE.sub('', url)
    if len(path) <= 16:
        return ''
    try:
        key = path[:16][::-1].encode('utf-8')
        encrypted = decode_base64(path[16:])
        if not encrypted or len(encrypted) % 16:
            return ''
        cipher = AES.new(key, AES.MODE_CBC, key)
        plain = bytearray(cipher.decrypt(encrypted))
        pad = plain[-1]
        if 0 < pad <= 16:
            del plain[-pad:]
        result = bytes(plain).decode('utf-8', errors='replace').strip()
        return decrypt_ldmax(result, depth + 1) if is_ldmax_url(result) else result
    except Exception:
        return ''


def find_url(value):
    """对齐 JS findUrl：从解析响应 JSON 中挑出 url/playUrl/link/data.url"""
    if not isinstance(value, dict):
        return ''
    for key in ('url', 'playUrl', 'link'):
        v = value.get(key)
        if v:
            return text(v)
    return find_url(value.get('data'))


def resolve_parse(body):
    """
    对齐 JS resolveParse：
      1) JSON 包裹 → 取出 url
      2) https://baidu.con/ 前缀 → 前16位 key=iv，余下 base64 密文 AES/CBC/PKCS7
      3) 明文 URL
    """
    body = text(body)
    if not body:
        return ''

    candidate = body
    if body.startswith('{'):
        try:
            parsed = json.loads(body)
            found = find_url(parsed)
            if found:
                candidate = found
        except Exception:
            pass

    if candidate.startswith(DEC_PREFIX):
        rest = candidate[len(DEC_PREFIX):]
        if len(rest) <= 16:
            return ''
        key = rest[:16].encode('utf-8')
        cipher_b64 = rest[16:]
        # 优先按 base64 密文解密
        try:
            encrypted = base64.b64decode(cipher_b64, validate=False)
            cipher = AES.new(key, AES.MODE_CBC, key)
            plain = unpad(cipher.decrypt(encrypted), AES.block_size)
            result = plain.decode('utf-8', errors='replace').strip()
            if result.startswith('http'):
                return result
        except Exception:
            pass
        # 兜底：密文本身是 raw bytes
        try:
            raw = cipher_b64.encode('latin-1', errors='ignore')
            if raw and len(raw) % 16 == 0:
                cipher = AES.new(key, AES.MODE_CBC, key)
                plain = unpad(cipher.decrypt(raw), AES.block_size)
                result = plain.decode('utf-8', errors='replace').strip()
                if result.startswith('http'):
                    return result
        except Exception:
            pass
        return ''

    return candidate


def parse_target(parse_id, encoded):
    return '%s?parsesId=%d&appid=%s&videoUrl=%s' % (PARSE_BASE, parse_id, PARSE_APPID, encoded)


def probe_channel(target, rounds, timeout):
    """
    请求单个解析通道，返回 (状态, 地址)：
      ok      解析成功，地址可用
      fail    通道有效但明确拒绝（HTTP 200 + code:0），重试无意义
      error   网络错误/空响应，可按 rounds 重试
      blocked 命中站点防火墙（444），必须立刻停止后续请求
    """
    for rnd in range(rounds):
        if rnd > 0:
            time.sleep(rnd * PARSE_BACKOFF)
        try:
            rsp = _parse_session.get(target, timeout=timeout, stream=True)
        except Exception:
            continue
        try:
            if rsp.status_code == 444:
                return 'blocked', ''
            if rsp.status_code != 200:
                continue
            try:
                body = rsp.text
            except Exception:
                continue
        finally:
            rsp.close()
        if not body:
            continue
        resolved = resolve_parse(body)
        if resolved.startswith('http'):
            return 'ok', resolved
        return 'fail', ''
    return 'error', ''


def scan_ids(family):
    """按与已知通道的距离由近及远扫描：通道号既可能递增也可能回退（17 → 16）。"""
    low, high = PARSE_SCAN[0], PARSE_SCAN[-1]
    known = PARSE_IDS[family]
    candidates = [i for i in range(low, high + 1) if i not in known]
    candidates.sort(key=lambda i: min(abs(i - k) for k in known))
    return candidates


def mark_parse_blocked():
    """记录一次防火墙命中：冷却按连续命中次数递增，避免封禁期内反复试探。"""
    global _parse_block_until, _parse_block_strikes
    _parse_block_strikes = min(_parse_block_strikes + 1, PARSE_BLOCK_MAX_STRIKES)
    _parse_block_until = time.time() + PARSE_BLOCK_COOLDOWN * (2 ** (_parse_block_strikes - 1))


def is_parse_echo(resolved, raw):
    """回显判定：解析结果与输入是同一地址（百分号编码差异不算转换）。"""
    if not resolved or not raw:
        return False
    return urllib.parse.unquote(text(resolved).strip()) == urllib.parse.unquote(text(raw).strip())


def parse_url(raw, family):
    """
    解析原始地址。通道号会轮换，依次尝试：
      1) 本进程上次命中的通道
      2) 已知通道 PARSE_IDS[family]
    都失败后按 scan_ids 的顺序兜底扫描：本进程尚未确认过通道时立即扫，
    之后需连续失败 PARSE_RESCAN_AFTER 次才重扫，避免每次播放都全量试。
    命中的通道号写回 _parse_id_active 并清零失败计数。
    扫描探针之间留 PARSE_SCAN_DELAY，命中 444 时整体冷却（300/600/1200s 递增），
    否则密集扫描会把本机 IP 打进站点防火墙，导致整站数分钟不可用。
    """
    global _parse_block_until, _parse_scan_until, _parse_block_strikes
    if not raw or time.time() < _parse_block_until:
        return ''
    encoded = urllib.parse.quote(raw, safe="!'()*")
    known = list(PARSE_IDS[family])
    active = _parse_id_active.get(family)
    if active and active not in known:
        known.insert(0, active)
    for parse_id in known:
        state, resolved = probe_channel(parse_target(parse_id, encoded), PARSE_ROUNDS, 30)
        if state == 'blocked':
            mark_parse_blocked()
            return ''
        if state == 'ok':
            if is_parse_echo(resolved, raw):
                # 原样回显 = 通道没转出播放地址（返回的是不可直连的源地址），换下一个通道
                continue
            _parse_id_active[family] = parse_id
            _parse_fail[family] = 0
            _parse_block_strikes = 0
            return resolved

    first_try = active is None
    _parse_fail[family] = _parse_fail.get(family, 0) + 1
    if not first_try and _parse_fail[family] < PARSE_RESCAN_AFTER:
        return ''
    _parse_fail[family] = 0
    if time.time() < _parse_scan_until:
        return ''
    for index, parse_id in enumerate(scan_ids(family)):
        if index:
            time.sleep(PARSE_SCAN_DELAY)
        state, resolved = probe_channel(parse_target(parse_id, encoded), 1, PARSE_SCAN_TIMEOUT)
        if state == 'blocked':
            mark_parse_blocked()
            return ''
        if state == 'ok':
            if is_parse_echo(resolved, raw):
                continue
            _parse_id_active[family] = parse_id
            _parse_block_strikes = 0
            return resolved
    _parse_scan_until = time.time() + PARSE_SCAN_COOLDOWN
    return ''


def is_media_url(url):
    if not is_http_url(url):
        return False
    return bool(_MEDIA_RE.search(urllib.parse.urlparse(text(url)).path))


def home(extend=''):
    cache_key = '%s_home_%s' % (KEY, text(extend))
    cached = _home_cache.get(cache_key)
    if cached and cached[0] > time.time():
        return cached[1]
    data = cms('nav', {'token': ''})
    classes = []
    filters = {}
    for item in list_of(data.get('list')):
        if not isinstance(item, dict):
            continue
        if item.get('type_id') is None or not text(item.get('type_name')):
            continue
        tid = text(item['type_id'])
        classes.append({'type_id': tid, 'type_name': text(item['type_name'])})
        ext = object_of(item.get('type_extend'))
        groups = []
        for key, name in FILTER_NAMES.items():
            values = [v for v in (text(x) for x in text(ext.get(key)).split(',')) if v]
            values = list(dict.fromkeys(values))
            if values:
                groups.append({
                    'key': key,
                    'name': name,
                    'init': '',
                    'value': [{'n': '全部', 'v': ''}] + [{'n': v, 'v': v} for v in values],
                })
        if groups:
            filters[tid] = groups
    result = {'class': classes, 'filters': filters}
    if classes:
        _home_cache[cache_key] = (time.time() + HOME_CACHE_TTL, result)
    return result


def home_vod():
    data = cms('index_video', {'token': ''})
    vlist = []
    for item in list_of(data.get('list')):
        if isinstance(item, dict):
            vlist.extend(list_of(item.get('vlist')))
    return {'list': vlist}


def paginated(data, requested_page):
    lst = list_of(data.get('list'))
    raw_page = data.get('page')
    page = page_of(raw_page if raw_page is not None else requested_page)
    try:
        limit = int(data.get('limit') or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        limit = PAGE_LIMIT
    try:
        raw_pagecount = int(data.get('pagecount') or 0)
    except (TypeError, ValueError):
        raw_pagecount = 0
    has_pagecount = raw_pagecount > 0
    pagecount = raw_pagecount if has_pagecount else page + (1 if len(lst) >= limit else 0)
    try:
        raw_total = data.get('total')
        has_total = raw_total is not None and int(raw_total) >= 0
    except (TypeError, ValueError):
        has_total = False
    if has_pagecount and has_total:
        total = int(data.get('total'))
    else:
        total = (page - 1) * limit + len(lst) + (1 if pagecount > page else 0)
    data['page'] = page
    data['pagecount'] = pagecount
    data['limit'] = limit
    data['total'] = total
    data['list'] = lst
    return data


def category(tid, pg, extend):
    page = page_of(pg)
    tid = text(tid)
    if not tid:
        return paginated({'list': []}, page)
    extend = extend if isinstance(extend, dict) else {}
    params = {'tid': tid, 'pg': str(page), 'limit': '18'}
    for key in FILTER_NAMES:
        value = text(extend.get(key))
        if value and value != 'all':
            params[key] = value
    return paginated(cms('video', params), page)


def is_third_party_host(host):
    host = text(host).lower()
    return bool(host) and any(host == h or host.endswith('.' + h) for h in THIRD_PARTY_HOSTS)


def is_third_party_url(value):
    """判断是否为第三方官方平台页（爱奇艺/优酷/B站/腾讯/芒果）"""
    if not is_http_url(value):
        return False
    return is_third_party_host(urllib.parse.urlparse(text(value)).hostname or '')


def playlist(value):
    parts = []
    for entry in text(value).split('#'):
        sep = entry.find('$')
        if sep <= 0 or not text(entry[sep + 1:]):
            continue
        parts.append('%s$%s' % (text(entry[:sep]), decrypt_lvdou(entry[sep + 1:])))
    return '#'.join(parts)


def playlist_hosts(value):
    hosts = []
    for entry in text(value).split('#'):
        sep = entry.find('$')
        if sep <= 0:
            continue
        try:
            host = (urllib.parse.urlparse(text(entry[sep + 1:])).hostname or '').lower()
        except ValueError:
            continue
        if host:
            hosts.append(host)
    return hosts


def detail(ids):
    if not isinstance(ids, (list, tuple)):
        ids = [ids]
    lst = []
    for vid in ids:
        vid = text(vid)
        if not vid:
            continue
        data = cms('video_detail', {'id': vid}).get('data')
        if not isinstance(data, dict):
            continue
        players = data.get('vod_url_with_player')
        vod = {k: v for k, v in data.items() if k != 'vod_url_with_player'}
        names = text(vod.get('vod_play_from')).split('$$$')
        if isinstance(players, list):
            sources = players
        else:
            sources = [
                {'name': names[i] if i < len(names) else '', 'url': u}
                for i, u in enumerate(text(vod.get('vod_play_url')).split('$$$'))
            ]
        froms = []
        urls = []
        for index, source in enumerate(sources):
            if not isinstance(source, dict):
                continue
            parsed = playlist(source.get('url'))
            if not parsed:
                continue
            name = text(source.get('name')) or text(source.get('code')) or '线路%d' % (index + 1)
            code = text(source.get('code'))
            hosts = playlist_hosts(parsed)
            # 第三方官方平台用 code 作 flag，便于壳内解析按名称匹配（qq/qiyi/youku/bilibili）
            if hosts and all(is_third_party_host(h) for h in hosts):
                froms.append(re.sub(r'[$#]', ' ', code or name))
            else:
                froms.append(re.sub(r'[$#]', ' ', name))
            urls.append(parsed)
        vod['vod_play_from'] = '$$$'.join(froms)
        vod['vod_play_url'] = '$$$'.join(urls)
        lst.append(vod)
    return {'list': lst}


def search(key, pg):
    wd = text(key)
    page = page_of(pg)
    if not wd:
        return paginated({'list': []}, page)
    data = cms('search', {'text': wd, 'pg': str(page)})
    lst = []
    for item in list_of(data.get('list')):
        if isinstance(item, dict):
            lst.append({k: v for k, v in item.items() if k != 'type'})
    data['list'] = lst
    return paginated(data, page)


def play(play_id):
    """自有云盘源与第三方官网页分别走各自解析通道；解析失败才交壳内解析。"""
    original = decrypt_lvdou(play_id)
    if not original:
        return {'parse': 0, 'url': '', 'header': dict(PARSE_HEADERS)}

    # 兼容老加密：ldmax 前缀先本地解密
    if is_ldmax_url(original):
        decrypted = decrypt_ldmax(original)
        if decrypted:
            original = decrypted

    # 自有源 CDN 别名域改回解析通道认的原始域（my4kjx 整机 403）
    original = canonical_site_url(original)

    third_party = is_third_party_url(original)
    family = 'third' if third_party else 'site'

    # 解析结果缓存（第三方解析地址为一次性 token，不能复用）
    now = time.time()
    if not third_party:
        cached = _play_cache.get(original)
        if cached and cached[0] > now:
            return {'parse': 0, 'url': cached[1], 'header': dict(PARSE_HEADERS)}

    resolved = parse_url(original, family)
    if resolved:
        if not third_party:
            _play_cache[original] = (now + PLAY_CACHE_TTL, resolved)
        return {'parse': 0, 'url': resolved, 'header': dict(PARSE_HEADERS)}
    if third_party:
        # 站点解析失败时退回壳内解析
        return {'parse': 1, 'url': original, 'header': dict(PARSE_HEADERS)}

    return {'parse': 0, 'url': '', 'header': dict(PARSE_HEADERS)}


class Spider(Spider):
    def getName(self):
        return '🎬 影探4K'

    def init(self, extend=''):
        self.extend = extend or ''

    def isVideoFormat(self, url):
        return is_media_url(url)

    def manualVideoCheck(self):
        return False

    def homeContent(self, filter):
        return home(self.extend)

    def homeVideoContent(self):
        return home_vod()

    def categoryContent(self, tid, pg, filter, extend):
        return category(tid, pg, extend)

    def detailContent(self, ids):
        return detail(ids)

    def searchContent(self, key, quick, pg='1'):
        return search(key, pg)

    def playerContent(self, flag, id, vipFlags):
        return play(id)

    def localProxy(self, param):
        return None

    def destroy(self):
        pass