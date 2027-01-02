#!/usr/bin/env python3
"""在线直播源聚合：抓取多个公开源 → 解析 → 名称归一 → 去重 → 分类 → 生成 all.m3u

用法: python3 scripts/aggregate_online.py [--cache-dir /tmp/iptv-cache] [--max-pages N]

输出覆盖 all.m3u（gen_index.py 直接使用）。
"""
import concurrent.futures
import json
import os
import re
import ssl
import sys
import urllib.request
import urllib.parse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = Path(os.environ.get("IPTV_CACHE", "/tmp/iptv-online-cache"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)
ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')

# ── 源列表 ──────────────────────────────────────────────
SOURCES = [
    # (名称, URL, 格式, 可信度[越大越优先])
    ("Guovin聚合",      "https://raw.githubusercontent.com/Guovin/iptv-api/gd/output/result.m3u", "m3u", 90),
    ("myIPTV-IPv4",     "https://raw.githubusercontent.com/suxuang/myIPTV/refs/heads/main/ipv4.m3u", "m3u", 85),
    ("myIPTV-IPv6",     "https://raw.githubusercontent.com/suxuang/myIPTV/refs/heads/main/ipv6.m3u", "m3u", 85),
    ("Guovin-IPv4",     "https://raw.githubusercontent.com/Guovin/iptv-api/gd/output/ipv4/result.m3u", "m3u", 80),
    ("zbds-m3u",        "https://live.zbds.top/tv/iptv4.m3u", "m3u", 75),
    ("zbds-txt",        "https://live.zbds.top/tv/iptv4.txt", "txt", 75),
    ("FreeTV",          "https://freetv.us.ci/live.m3u", "m3u", 70),
    ("茶客源",           "https://raw.githubusercontent.com/vamoschuck/TV/main/M3U", "m3u", 70),
    ("epg.pw-大陆",      "https://epg.pw/test_channels.m3u", "m3u", 65),
    ("YueChan",         "https://raw.githubusercontent.com/YueChan/Live/main/IPTV.m3u", "m3u", 65),
    ("Kimentanm",       "https://raw.githubusercontent.com/Kimentanm/aptv/master/m3u/iptv.m3u", "m3u", 60),
    ("YanG集合",        "https://raw.githubusercontent.com/YanG-1989/m3u/main/Gather.m3u", "m3u", 60),
    ("范明明",           "https://raw.githubusercontent.com/fanmingming/live/main/tv/m3u/ipv6.m3u", "m3u", 60),
    ("BurningC4",       "https://raw.githubusercontent.com/BurningC4/Chinese-IPTV/master/TV-IPV4.m3u", "m3u", 55),
    ("epg.pw-香港",      "https://epg.pw/test_channels_hong_kong.m3u", "m3u", 55),
    ("epg.pw-台湾",      "https://epg.pw/test_channels_taiwan.m3u", "m3u", 55),
    # 影视/一起看类（FLV 为主，保留但低优先级）
    ("虎牙一起看",       "https://sub.ottiptv.cc/huyayqk.m3u", "m3u", 30),
    ("斗鱼一起看",       "https://sub.ottiptv.cc/douyuyqk.m3u", "m3u", 30),
]

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"


def fetch(url, timeout=20):
    cache_file = CACHE_DIR / (re.sub(r"[^\w]", "_", url[-80:]) + ".cache")
    if cache_file.exists():
        age = os.path.getmtime(cache_file)
        import time
        if time.time() - age < 3600:
            return cache_file.read_text(encoding="utf-8", errors="replace")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        body = r.read().decode("utf-8", "replace")
    cache_file.write_text(body, encoding="utf-8")
    return body


# ── 解析 ──────────────────────────────────────────────
def parse_m3u(text, source_name, priority):
    out, cur = [], None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            attrs = dict(ATTR_RE.findall(line))
            cur = {
                "name": line.split(",", 1)[-1].strip() if "," in line else "",
                "grp": attrs.get("group-title", ""),
                "logo": attrs.get("tvg-logo", ""),
                "src": source_name,
                "pri": priority,
                "lang": attrs.get("tvg-language", ""),
                "country": attrs.get("tvg-country", ""),
            }
        elif line and not line.startswith("#") and cur:
            if line.startswith("http"):
                cur["url"] = line
                out.append(cur)
            cur = None
    return out


def parse_txt(text, source_name, priority):
    """Apple CMS txt 格式: 组名,#genre# / 频道名,url 每行"""
    out, group = [], ""
    for line in text.splitlines():
        line = line.strip()
        if line.endswith("#genre#"):
            group = line.replace("#genre#", "").replace(",", "").strip()
            continue
        if not line or line.startswith("#") or "," not in line:
            continue
        name, _, url = line.partition(",")
        name = name.strip(); url = url.strip()
        if url.startswith("http") and name:
            out.append({"name": name, "grp": group, "logo": "", "src": source_name, "pri": priority, "url": url, "lang": "", "country": ""})
    return out


# ── 名称归一 ──────────────────────────────────────────────
def norm_name(n):
    """归一化频道名，用于去重与合并。"""
    n = re.sub(r"\[[^\]]*\]", "", n)
    n = re.sub(r"[（(][^)）]*[)）]", "", n)
    # 统一 CCTV 编号: CCTV1→CCTV-1, CCTV-1综合→CCTV-1, cctv1→CCTV-1
    n = re.sub(r"(?i)cctv\s*-?\s*(\d{1,2})(?:\s*综合)?", r"CCTV-\1", n)
    n = re.sub(r"(?i)cctv\s*-?\s*(5\+)", r"CCTV-\1", n)
    n = re.sub(r"(?i)(CGTN)\s*-?\s*(记录|英[语文]|法[语文]|西[语文]|阿[语文])", r"CGTN\2", n)
    n = re.sub(r"\s*", "", n)
    n = n.strip(" -·")
    # 高清/超清/蓝光/频道 后缀
    n = re.sub(r"(超?高清|蓝光|4K|8K|FHD|UHD|HD|SD)$", "", n, flags=re.I)
    n = re.sub(r"(频道|测试|备用)$", "", n)
    return n.strip() or n


def playable_url(u):
    low = u.split("?")[0].lower()
    return low.endswith(".m3u8") or low.endswith(".mp4") or low.endswith(".flv") or ".php" in low


# ── 去重合并 ──────────────────────────────────────────────
def merge(entries):
    """归一化名 → 多个候选 URL → 选最优（https m3u8 > http m3u8 > 其他），同分取可信度高的源。"""
    by_name = {}
    for e in entries:
        key = norm_name(e["name"])
        if not key:
            continue
        by_name.setdefault(key, []).append(e)
    out = []
    for key, candidates in sorted(by_name.items()):
        # 显示名取最高优先级源的原始名
        best = max(candidates, key=lambda c: c["pri"])
        display = best["name"]
        # 候选 URL 排序: https+m3u8 > http+m3u8 > 其他
        def url_score(c):
            u = c["url"]
            sc = c["pri"] * 100
            if u.startswith("https://"): sc += 5000
            if ".m3u8" in u.lower(): sc += 2000
            if ".mp4" in u.lower(): sc += 1000
            if ".flv" in u.lower(): sc -= 5000
            if "/api/vod/proxy" in u: sc -= 8000
            return sc
        candidates.sort(key=url_score, reverse=True)
        # 只保留前 3 个不同 host 的 URL 作为备选（m3u 里只写第一个）
        seen_hosts = set()
        urls = []
        for c in candidates:
            try:
                host = urllib.parse.urlparse(c["url"]).hostname
            except Exception:
                continue
            if host in seen_hosts:
                continue
            seen_hosts.add(host)
            urls.append(c)
            if len(urls) >= 3:
                break
        if not urls:
            continue
        e = urls[0]
        out.append({
            "name": display, "url": e["url"], "grp": e["grp"],
            "logo": e.get("logo", ""), "n_urls": len(urls), "norm": key,
            "urls": [c["url"] for c in urls],
        })
    return out


# ── 分类（与 gen_index.py 一致）───────────────────────────
CATEGORY_ORDER = [
    "中央台", "咪咕直播", "省级卫视", "大陆地方台", "台港澳地方台",
    "国外英文财经", "国外综合新闻", "影视连播频道", "历年春晚频道", "少儿频道",
]

# 影视剧循环频道：剧名（连播某一部剧）+ 电影/剧场/影院频道集合
DRAMA_RE = re.compile(
    r"水浒传|三国演义|三国志|西游记|西游记续集|红楼梦|天龙八部|射雕英雄传|神雕侠侣|"
    r"倚天屠龙记|笑傲江湖|鹿鼎记|书剑恩仇录|碧血剑|侠客行|连城诀|飞狐外传|雪山飞狐|"
    r"封神榜|封神演义|聊斋|济公|白蛇传|白娘子|七侠五义|包青天|包公|狄仁杰|"
    r"甄嬛传|琅琊榜|亮剑|家有儿女|还珠格格|武林外传|爱情公寓|潜伏|甄环|"
    r"康熙王朝|雍正王朝|乾隆王朝|大明王朝|大秦帝国|大唐|汉武大帝|走向共和|"
    r"情深深|上海滩|霍元甲|陈真|精武门|绝代双骄|楚留香|陆小凤|萧十一郎|"
    r"第[一二三四五六七八九十]+季|TV版"
)
# 电影/剧场频道（不含「频道」「娱乐」后缀的才是片源循环台）
MOVIE_RE = re.compile(r"电影|影院|剧场|片场|CCTV-?6|CHC|NewTV|1905")
LOCAL_VETO = re.compile(r"频道|娱乐|影视$|文化影视")

# ── 语言过滤 ──────────────────────────────────────────────
# 只保留中文台和英文台，其他语种过滤掉
NON_CN_EN_PATTERNS = [
    # 阿拉伯语
    r"al[- ]?jazeera(?! english)", r"al[- ]?ekhbariya", r"arabiya", r"arab",
    # 西班牙语/葡萄牙语
    r"español", r"espanol", r"azteca", r"brasil", r"auriverde",
    # 德语
    r"ard[ -]", r"zdf", r"deutsch", r"german",
    # 韩语
    r"korea(?!\s*cctv)", r"mbc", r"kbs",
    # 日语
    r"nhk(?! world)", r"japan.*jp",
    # 俄语
    r"russian", r"русский", r"россия",
    # 印度各语种
    r"hindi", r"marathi", r"kannada", r"tamil", r"telugu", r"malayalam",
    r"bengali", r"gujarati", r"punjab(?!i)", r"bihar",
    r"ndtv", r"republic", r"wion", r"zee", r"cnbc tv18", r"awaaz", r"bajar",
    # 法语
    r"français", r"french", r"bfm",
    # 意大利语/土耳其语/其他
    r"italia", r"turkish", r"trt", r"cnbc-e",
    # 泰语/越南语
    r"thai", r"vietnam", r"vtv",
    # 波斯语
    r"persian", r"iran",
    # 杂项外国
    r"albig", r"bein", r"now sports", r"smile joy", r"amc",
    r"apple tv", r"auriverde", r"band rj", r"babytv", r"felix",
    r"glitz", r"hgtv", r"sportv", r"cartoon", r"disney",
    r"axn", r"fx ", r"star ", r"hbo", r"cine", r" paramount",
    r"history", r"national geo", r"animal planet", r"discovery",
    r"investigation", r"tnt ", r"tru tv", r"e! ", r"syfy",
    r"usa network", r"bravo", r"univision", r"telemundo",
    r"bbc.*(?!world news)", r"itv", r"channel 4", r"channel 5",
]

# 测试/时间戳频道（直接丢弃）
JUNK_PATTERNS = [
    r"测试", r"test", r"timestamp", r"^\d{4}-\d{2}-\d{2}", r"^2026", r"^2027",
    r"4K60P", r"4K.*HEVC", r"SDR.*H264", r"^$", r"placeholder",
]

# 台港澳关键词
TW_HK_MO = [
    "TVBS", "三立", "台视", "中天", "东森", "民视", "华视", "公视",
    "纬来", "人间卫视", "环球电视", "美亚", "龙华", "靖天",
    "有线新闻", "翡翠台", "本港台", "明珠台", "澳视", "澳门",
    "TVB", "凤凰", "香港开", "香港国际", "香港文汇",
    "HLK", "HIT", "MTV亚洲",
]

# 大陆省级关键词（卫视或省级频道）
PROVINCE_KEYWORDS = [
    "北京", "上海", "天津", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾",
    "内蒙古", "广西", "西藏", "宁夏", "新疆", "深圳", "广州", "杭州", "苏州",
    "南京", "武汉", "成都", "重庆", "西安", "哈尔滨", "长春", "沈阳", "大连",
    "青岛", "济南", "郑州", "长沙", "福州", "厦门", "昆明", "贵阳", "南宁",
    "宁波", "余姚", "温州", "无锡", "合肥", "南昌", "汕头", "佛山", "东莞",
    "乐至", "广安", "旺苍", "河源", "昌黎", "邢台", "邯郸", "七台河", "哈尔滨",
    "江夏", "赤峰", "楚雄", "兰州", "白城", "四平", "康巴", "潮州",
]


DROP_NAMES = ["ABN China", "Angel TV Chinese", "Bread TV"]

def is_junk(name):
    n = name.lower()
    for p in JUNK_PATTERNS:
        if re.search(p, n, re.I):
            return True
    return False


def is_non_cn_en(name):
    """非中文且非英文（其他语种）→ True"""
    n = name.lower()
    for p in NON_CN_EN_PATTERNS:
        if re.search(p, n):
            return True
    return False


def is_english(name):
    """纯英文名（无中文字符）"""
    return bool(re.match(r"^[A-Za-z0-9\s&.!\'\-+]+$", name))


def categorize(group, name, src=""):
    G = group or ""; N = name or ""
    if "支持作者" in N:  # 广告视频
        return None
    if is_junk(N):
        return None
    if N in DROP_NAMES or "Religious" in G:
        return None

    # CGTN 系列直接归中央台
    if N.startswith("CGTN") or re.match(r"CGTN[- ]?\d", N):
        return "中央台"

    # 非中文非英文过滤
    if is_non_cn_en(N):
        return None

    # 春晚
    if "春晚" in G or "春晚" in N: return "历年春晚频道"

    # 少儿
    if "少儿" in N or "CCTV-14" in N or "CCTV-14" in N.upper() or "动画" in G or "kids" in G.lower():
        return "少儿频道"

    # 咪咕直播（独立分类）
    if "咪咕" in N or "咪咕" in G or "migu" in N.lower():
        return "咪咕直播"

    # 影视连播
    if "电视剧" in G or "虎牙" in G or "斗鱼" in G or "1905" in N or "电影网" in N:
        return "影视连播频道"
    # 剧名循环（水浒传/三国演义等）
    if DRAMA_RE.search(N):
        return "影视连播频道"
    # 电影/剧场/影院频道集合（CHC动作电影/华语影院/第一剧场…），排除本地影视频道
    if MOVIE_RE.search(N) and not LOCAL_VETO.search(N):
        return "影视连播频道"

    # 中央台
    if N.startswith("CCTV") or re.match(r"CCTV[- ]?\d", N) or "央视" in G or "央视频道" in G:
        return "中央台"
    if N in ("中国交通", "直播中国", "CGTN"): return "中央台"

    # 台港澳
    for kw in TW_HK_MO:
        if kw in N or kw in G:
            return "台港澳地方台"

    # 省级卫视（卫视 or 省名+卫视）
    if "卫视" in N: return "省级卫视"

    # 国外英文财经
    if any(k in G for k in ("财经", "Bloomberg", "CNBC", "Reuters", "Yahoo")):
        return "国外英文财经"
    if any(k in N for k in ("Bloomberg", "CNBC", "Reuters", "Yahoo! Finance", "News Capital")):
        return "国外英文财经"

    # 国外综合新闻（英文名、新闻频道）
    if is_english(N) and any(k in N.lower() for k in (
        "news", "cna", "dw ", "france 24", "sky news", "al jazeera english",
        "abc news", "cbc news", "gb news", "newsmax", "arirang", "sabc",
        "bbc world", "trt world", "wion",
    )):
        return "国外综合新闻"

    # 大陆地方台（含中文地名/城市名）
    for kw in PROVINCE_KEYWORDS:
        if kw in N or kw in G:
            return "大陆地方台"

    # 含中文字符 → 大陆地方台
    if re.search(r"[\u4e00-\u9fff]", N):
        return "大陆地方台"

    # 纯英文名但没匹配到上面任何分类 → 丢弃（不太可能是中文用户关心的）
    return None


def natkey(t):
    parts = re.split(r"(\d+)", (t or "").lower())
    return [int(p) if p.isdigit() else p for p in parts]

def render_m3u(channels):
    lines = ["#EXTM3U",
             "# LeisureLinux 聚合在线源 (aggregate_online.py 自动生成)",
             "# 仅聚合公开列表，不提供任何内容 | 片源可能随时失效"]
    by_cat = {}
    for c in channels:
        by_cat.setdefault(c["cat"], []).append(c)
    for cat in CATEGORY_ORDER:
        arr = sorted(by_cat.get(cat, []), key=lambda x: natkey(x["norm"] or x["name"]))
        if not arr:
            continue
        for c in arr:
            logo_attr = f' tvg-logo="{c["logo"]}"' if c.get("logo") else ""
            hevc_attr = ' hevc="1"' if c.get("hevc") else ""
            lines.append(f'#EXTINF:-1 tvg-id="{c["norm"]}"{logo_attr}{hevc_attr} group-title="{cat}",{c["name"]}')
            lines.append(c["url"])
    return "\n".join(lines) + "\n"




# ── HLS 精准探测 ──────────────────────────────────────────
# 检测: ① 是否真 m3u8 ② PROGRAM-DATE-TIME 过期(>7天) ③ 分片过少(循环短片)
from datetime import datetime, timedelta, timezone

def probe_hls(url):
    """返回 True=可播 / False=确认死源 / None=不确定（保留）。

    可靠的死源信号：
      1. HTTP 404/403/连接拒绝/超时
      2. 响应不是 m3u8
      3. PROGRAM-DATE-TIME 超过 7 天前（过期录制循环，如余姚台 2024-03-04 循环 24s）
    不确定的（保留）：
      - SSL 握手失败（Python TLS 栈被 CDN 拒，浏览器常可播）
      - 无 PDT 的正常直播窗口（3-6 分片是直播正常形态，不能凭单次抓取判死）
    """
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
            body = r.read(4096).decode("utf-8", "replace")
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", None)
        # SSL 握手失败（Python TLS 栈被 CDN 拒）→ 不确定，保留（浏览器常可播）
        if isinstance(reason, ssl.SSLError) or "SSL" in str(reason) or "HANDSHAKE" in str(reason).upper():
            return None
        return False  # 404/超时/拒绝 → 死源
    except ssl.SSLError:
        return None  # SSL 握手失败 → 不确定，保留
    except Exception:
        return False  # 404/超时/拒绝 → 死源
    if "#EXTM3U" not in body:
        return False
    # 过期循环录制检测（核心信号）
    pdt = re.search(r"#EXT-X-PROGRAM-DATE-TIME:(\S+)", body)
    if pdt:
        try:
            dt = datetime.fromisoformat(pdt.group(1).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - dt > timedelta(days=7):
                return False
        except Exception:
            pass
    return True


def codec_of(url):
    """下载首个分片用 ffprobe 判视频编码: 'h264' / 'hevc' / None(未知)"""
    tmp = tempfile.NamedTemporaryFile(prefix="iptvseg_", suffix=".ts", delete=False)
    tmp.close()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=8, context=SSL_CTX) as r:
            body = r.read(8192).decode("utf-8", "replace")
        segs = [l.strip() for l in body.splitlines() if l.strip() and not l.startswith("#")]
        if not segs:
            return None
        seg = segs[0]
        if not seg.startswith("http"):
            pr = urllib.parse.urlparse(url)
            seg = pr.scheme + "://" + pr.netloc + (seg if seg.startswith("/") else pr.path.rsplit("/", 1)[0] + "/" + seg)
        req2 = urllib.request.Request(seg, headers={"User-Agent": UA})
        with urllib.request.urlopen(req2, timeout=12, context=SSL_CTX) as r:
            data = r.read(786432)
        with open(tmp.name, "wb") as f:
            f.write(data)
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", tmp.name],
            capture_output=True, timeout=20).stdout.decode()
        codecs = [c.strip() for c in out.strip().splitlines() if c.strip()]
        video = [c for c in codecs if c in ("h264", "hevc", "h265", "mpeg2video", "av1")]
        if not video:
            return None
        return "hevc" if video[0] in ("hevc", "h265") else ("h264" if video[0] == "h264" else video[0])
    except Exception:
        return None
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


def select_url(candidates):
    """在候选里选第一个「活且浏览器可解码」的 URL。
    返回 (url, is_hevc) 或 None（全死）。
    HEVC-in-TS 流 iOS Safari/Chrome 均无法显示画面 → 优先 H.264，仅 HEVC 时保留并标记。"""
    states = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(probe_hls, u): u for u in candidates}
        for f in concurrent.futures.as_completed(futs):
            states.append((futs[f], f.result()))
    alive = [u for u, s2 in states if s2 is True]
    unknown = [u for u, s2 in states if s2 is None]
    first_hevc = None
    for u in alive + unknown:
        c = codec_of(u)
        if c == "hevc":
            if first_hevc is None:
                first_hevc = u
            continue
        return (u, False)
    if first_hevc:
        return (first_hevc, True)
    return None


def probe_all(channels, max_workers=30, sample_ratio=1.0):
    """并发探测所有 HLS 频道，返回 {url: True/False}"""
    to_probe = [c["url"] for c in channels if ".m3u8" in c["url"].lower()]
    print(f"探测 {len(to_probe)} 个 HLS 频道...")
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        for url, ok in zip(to_probe, ex.map(probe_hls, to_probe)):
            results[url] = ok
    dead = sum(1 for v in results.values() if v is False)
    unk = sum(1 for v in results.values() if v is None)
    print(f"探测完成: 可播={sum(1 for v in results.values() if v is True)} 死源={dead} 不确定(保留)={unk}")
    return results

# ── 主流程 ──────────────────────────────────────────────
def main():
    all_entries = []
    with concurrent.futures.ThreadPoolExecutor(10) as ex:
        futures = {}
        for (name, url, fmt, pri) in SOURCES:
            futures[ex.submit(fetch, url)] = (name, fmt, pri)
        for fut in concurrent.futures.as_completed(futures):
            name, fmt, pri = futures[fut]
            try:
                body = fut.result()
                if fmt == "m3u":
                    entries = parse_m3u(body, name, pri)
                else:
                    entries = parse_txt(body, name, pri)
                print(f"  {name:16s} {len(entries):5d} 条")
                all_entries.extend(entries)
            except Exception as e:
                print(f"  {name:16s} ERR {str(e)[:60]}")

    # 加入现有 all.m3u 的条目（作为基础池，不被在线源覆盖）
    base_m3u = ROOT / "all.m3u"
    if base_m3u.exists():
        base_entries = parse_m3u(base_m3u.read_text(encoding="utf-8"), "原有列表", 95)
        print(f"  {'原有列表':16s} {len(base_entries):5d} 条")
        all_entries.extend(base_entries)

    print(f"\n原始条目: {len(all_entries)}")
    # 过滤: 仅保留可播 URL（m3u8/mp4/php）
    playable = [e for e in all_entries if playable_url(e["url"])]
    print(f"可播 (m3u8/mp4/php): {len(playable)}")

    # 语言/国家过滤：只保留中文和英文台
    ALLOWED_LANG = ("zh", "cn", "chinese", "中文", "汉语", "eng", "en", "english", "英文", "")
    ALLOWED_COUNTRY = ("cn", "tw", "hk", "mo", "sg", "my", "us", "gb", "au", "ca", "", "中国", "台湾", "香港", "澳门")
    before_lang = len(playable)
    playable = [e for e in playable if
        e.get("lang","").lower().strip() in ALLOWED_LANG
        and e.get("country","").lower().strip() in ALLOWED_COUNTRY]
    print(f"语言/国家过滤后: {len(playable)} (丢弃 {before_lang - len(playable)} 个非中英文台)")

    merged = merge(playable)
    print(f"去重合并后: {len(merged)}")

    classified = []
    for m in merged:
        cat = categorize(m["grp"], m["name"])
        if cat:
            m["cat"] = cat
            classified.append(m)
    print(f"分类后: {len(classified)}")

    # HLS 精准探测（所有候选选活源 + HEVC 编码过滤）
    before_probe = len(classified)
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as ex:
        results = list(ex.map(select_url, [c.get("urls", [c["url"]]) for c in classified]))
    still = []
    hevc_cnt = 0
    for c, sel in zip(classified, results):
        if sel is None:
            continue
        url, is_hevc = sel
        c["url"] = url
        if is_hevc:
            c["hevc"] = 1
            hevc_cnt += 1
        still.append(c)
    classified = still
    print(f"探测过滤后: {len(classified)} (丢弃 {before_probe - len(classified)} 个死源; HEVC 标记 {hevc_cnt} 个)")

    from collections import Counter
    for cat in CATEGORY_ORDER:
        n = sum(1 for c in classified if c["cat"] == cat)
        if n:
            print(f"  {cat:12s} {n}")

    # 生成 all.m3u
    m3u = render_m3u(classified)
    out = ROOT / "all.m3u"
    out.write_text(m3u, encoding="utf-8")
    print(f"\n写入 {out} ({len(m3u)//1024}KB)")


if __name__ == "__main__":
    main()
