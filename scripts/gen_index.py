#!/usr/bin/env python3
"""从 all.m3u + ningbo.m3u 生成静态网页播放器 index.html（iOS 9+ Safari 原生 HLS，ES5，无外部依赖）。

用法: python3 scripts/gen_index.py   (在仓库根目录运行)

兼容目标：iOS 9.3.6 Safari / Chrome 61 / Win7 Firefox 115 ESR
  - 纯 ES5：var / function / for / JSON / localStorage / XMLHttpRequest
  - 不用 ES6（const/let/箭头/async/fetch）、不用 Element.closest、
    不用 classList.toggle(cls, force)（iOS 10+ 才支持第二参数）
  - <video> 原生 HLS（webkit-playsinline），无 hls.js、无 MSE、无外部资源
  - 功能：直播（频道搜索/收藏/历史/续播/失败重试）+ 影视元数据搜索（标签）
"""
import json
import re
import ssl
import sys
import urllib.request
import concurrent.futures
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')


def parse_m3u(path: Path):
    """返回 [(group, name, url, logo), ...]"""
    chans = []
    if not path.exists():
        return chans
    name = logo = group = None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            attrs = dict(ATTR_RE.findall(line))
            group = attrs.get("group-title") or "其他"
            logo = attrs.get("tvg-logo") or ""
            tail = line.split(",", 1)
            name = tail[1].strip() if len(tail) > 1 else (attrs.get("tvg-name") or "未知")
        elif line and not line.startswith("#"):
            if name:
                chans.append((group, name, line, logo))
            name = None
    return chans


PROBE_CACHE = ROOT / "scripts" / "https_probe.json"


def _probe_https(url):
    """尝试把 http:// 换成 https://，返回 True/False。"""
    u = "https://" + url[len("http://"):]
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6, context=ctx) as r:
            return r.status == 200
    except Exception:
        return False


def upgrade_https(urls):
    """批量探测 http->https 可行性（带磁盘缓存）。返回 {url: bool}"""
    cache = {}
    if PROBE_CACHE.exists():
        try:
            cache = json.loads(PROBE_CACHE.read_text())
        except Exception:
            cache = {}
    todo = [u for u in urls if u not in cache]
    if todo:
        with concurrent.futures.ThreadPoolExecutor(16) as ex:
            for u, ok in zip(todo, ex.map(_probe_https, todo)):
                cache[u] = ok
        try:
            PROBE_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1))
        except Exception:
            pass
    return {u: cache.get(u, False) for u in urls}


def playable_in_browser(url):
    """浏览器 <video> 能不能播：必须 https，且是 HLS(m3u8) 或 mp4。"""
    if not url.startswith("https://"):
        return False
    low = url.split("?")[0].lower()
    return low.endswith(".m3u8") or low.endswith(".mp4") or "/api/vod/proxy" in url


# ---- 频道分类（网页端重排，不改动 all.m3u 原始 group-title）----
CATEGORY_ORDER = [
    "中央台",
    "省级卫视",
    "大陆地方台",
    "台港澳地方台",
    "国外英文财经",
    "国外综合新闻",
    "影视连播频道",
    "历年春晚频道",
    "少儿频道",
]

# 国外台：非英文台直接丢弃（注意 CGTN 是央视，不在此列）
NON_EN_HINTS = [
    "俄语", "西语", "阿语", "Arabic", "Arabiya", "Español", "Русский",
    "Marathi", "Kannada", "Spanish", "Mongolia", "Awaaz", "Bajar",
    "CNBC-e", "BFM Business", "Pro Business", "Atameken", "Zee Business",
    "RT Doc", "RT Español", "Sky News Arabia",
]
# 宗教/杂项非新闻类国外频道，丢弃
DROP_NAMES = ["ABN China", "Angel TV Chinese", "Bread TV"]


def categorize(group, name):
    """把 (group-title, 频道名) 归到 9 大分类之一；返回 None 表示丢弃。"""
    G = group or ""
    N = name or ""
    # 央视 CGTN 系列保留（不因“西语/阿语”被当成非英文台过滤）
    if N.startswith("CGTN"):
        return "中央台"
    if N in DROP_NAMES or "Religious" in G:
        return None
    for bad in NON_EN_HINTS:
        if bad.lower() in (G + N).lower():
            return None
    # 少儿
    if "春晚" in G:
        return "历年春晚频道"
    if "少儿" in N or N == "QTV-6" or "CCTV-14" in N or "动画频道" in G:
        return "少儿频道"
    # 影视连播
    if "电视剧频道" in G or "虎牙影视" in G or "1905电影网" in N:
        return "影视连播频道"
    # 中央台
    if N.startswith("CCTV") or "央视" in G or N in ("中国交通", "直播中国"):
        return "中央台"
    # 台港澳
    if "港澳台" in G or "有线新闻" in N:
        return "台港澳地方台"
    # 省级卫视
    if ("卫视" in N or N in ("河北4K", "Hunan TV", "Dragon TV International",
                              "Zhejiang International Channel")):
        return "省级卫视"
    # 国外财经 / 国外新闻
    if "Al Jazeera English" in N:
        return "国外综合新闻"
    if "财经" in G:
        return "国外英文财经"
    if any(k in G for k in ("新闻 · 国际", "新闻 · 美国", "英文新闻", "国际频道")):
        return "国外综合新闻"
    # iptv-org 里剩下的都是中国地方台（QTV/兰州/白城/潮州/广州/河北/康巴/四平/赤峰/楚雄/新疆/浙江）
    if "iptv-org" in G:
        return "大陆地方台"
    return "大陆地方台"


def main():
    all_chans = parse_m3u(ROOT / "all.m3u")
    ningbo = parse_m3u(ROOT / "ningbo.m3u")
    fm_chans = parse_m3u(ROOT / "fm.m3u")

    raw = ningbo + all_chans
    ordered = []
    for (g, n, u, l) in raw:
        c = categorize(g, n)
        if c is None:
            continue
        ordered.append((CATEGORY_ORDER.index(c), c, n, u, l))
    def _natkey(name):
        # 自然排序：CCTV-2 排在 CCTV-10 前面；英文忽略大小写
        parts = re.split(r"(\d+)", (name or "").lower())
        return [int(p) if p.isdigit() else p for p in parts]

    ordered.sort(key=lambda x: (x[0], _natkey(x[2])))

    # 把能用 https 访问的 http 源自动升级（浏览器在 https 页面会拦 http 混合内容）
    http_urls = [u for (_, _, _, u, _) in ordered if u.startswith("http://")]
    up = upgrade_https(http_urls) if http_urls else {}
    upgraded = 0
    final = []
    for (_, c, n, u, l) in ordered:
        if u.startswith("http://") and up.get(u):
            u = "https://" + u[len("http://"):]
            upgraded += 1
        final.append((c, n, u, l))

    data = []
    n_flv = n_http = 0
    for (c, n, u, l) in final:
        item = {"g": c, "n": n, "u": u, "l": l}
        low = u.split("?")[0].lower()
        is_hls = low.endswith(".m3u8") or low.endswith(".mp4")
        if not is_hls:
            item["d"] = 1      # FLV/其他流：浏览器永远播不了
            n_flv += 1
        elif u.startswith("http://"):
            item["h"] = 1      # http HLS：http 页面可播，https 页面被混合内容拦截
            n_http += 1
        data.append(item)
    print(f"http->https 升级 {upgraded} 个；FLV(不可播) {n_flv} 个；http-HLS {n_http} 个")
    dropped = len(raw) - len(data)
    print(f"分类: " + ", ".join(
        f"{c}={sum(1 for x in data if x['g']==c)}" for c in CATEGORY_ORDER) + f"  丢弃={dropped}")
    fmdata = []
    for (g, n, u, l) in fm_chans:
        if g in ("宁波 · FM", "中国 · FM"):
            g = "国内FM"
        else:
            g = "国外FM"
        fmdata.append({"g": g or "其他", "n": n, "u": u, "l": l})

    page = TEMPLATE.replace("/*__DATA__*/[]", json.dumps(data, ensure_ascii=False))
    page = page.replace("/*__FM__*/[]", json.dumps(fmdata, ensure_ascii=False))

    out = ROOT / "index.html"
    out.write_text(page, encoding="utf-8")
    print(f"生成 {out}: {len(data)} 个频道（含宁波 {len(ningbo)} 路 Worker 签名流）")
    if not data:
        sys.exit("没有解析到频道，检查 m3u 文件")


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>IPTV 直播 · LeisureLinux</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,"PingFang SC",sans-serif;background:#111;color:#eee}
#wrap{max-width:720px;margin:0 auto;padding:10px}
#playerbar{position:-webkit-sticky;position:sticky;top:0;z-index:9;background:#111;padding:6px 0 4px}
video{width:100%;background:#000;border-radius:8px;min-height:180px}
#now{font-size:14px;color:#ff9d3c;padding:6px 2px 2px;min-height:20px}
#tabs{display:-webkit-flex;display:flex;gap:6px;margin-top:6px}
#tabs button{font-size:14px;padding:8px 16px;border-radius:8px;border:1px solid #333;background:#1e1e1e;color:#eee}
#tabs button.on{background:#ff9d3c;color:#111;border-color:#ff9d3c}
#tools{display:-webkit-flex;display:flex;-webkit-flex-wrap:wrap;flex-wrap:wrap;gap:6px;margin-top:6px}
#tools button,#tools input{font-size:14px;border-radius:8px;border:1px solid #333;background:#1e1e1e;color:#eee;padding:8px 12px}
#tools input#q,#tools input#vq{-webkit-flex:1;flex:1;min-width:140px;-webkit-appearance:none}
#tools button.on{background:#ff9d3c;color:#111;border-color:#ff9d3c}
h2{font-size:15px;color:#ff9d3c;margin:16px 0 6px;border-bottom:1px solid #333;padding-bottom:4px}
h2.cat-head{cursor:pointer;-webkit-tap-highlight-color:rgba(255,255,255,.12);-webkit-user-select:none;user-select:none}
h2.cat-head span.cat-arrow{float:right;font-size:12px;color:#9ca3af}
.row{display:-webkit-flex;display:flex;-webkit-align-items:center;align-items:center;margin:5px 0;background:#1e1e1e;border-radius:8px}
.row.active,.row.sel{background:#333}
.warn{color:#ff9d3c;font-size:13px;padding:0 6px;flex-shrink:0}
.row.sel{outline:2px solid #ff9d3c;outline-offset:-2px}
a.ch{-webkit-flex:1;flex:1;display:block;padding:11px 14px;color:#eee;text-decoration:none;font-size:15px}
.star{padding:10px 12px;color:#555;font-size:17px;cursor:pointer}
.star.on{color:#ff9d3c}
.empty{color:#777;font-size:14px;padding:14px 4px}
.tip{color:#777;font-size:12px;margin:8px 0;line-height:1.5}
.hide{display:none}
#vodPanel #vodStatus{font-size:13px;color:#aaa;padding:8px 2px;line-height:1.5}
.vod-recent-head{display:-webkit-flex;display:flex;-webkit-justify-content:space-between;justify-content:space-between;-webkit-align-items:center;align-items:center;margin:10px 0 4px;border-bottom:1px solid #333;padding-bottom:3px}
.vod-recent-title{font-size:13px;color:#ff9d3c;margin:0}
.vod-recent-clear{background:#333;border:1px solid #555;color:#ff9d3c;border-radius:6px;padding:2px 10px;font-size:12px;cursor:pointer}
.vod-recent-item{font-size:13px;color:#ddd;padding:7px 10px;background:#1e1e1e;border-radius:6px;margin:4px 0;cursor:pointer;-webkit-tap-highlight-color:rgba(255,255,255,.12)}
.vod-card{display:-webkit-flex;display:flex;gap:10px;background:#1e1e1e;border-radius:8px;padding:10px;margin:6px 0;-webkit-align-items:center;align-items:center;cursor:pointer;-webkit-tap-highlight-color:rgba(255,255,255,.12)}
.vod-card img{width:52px;height:72px;background:#222;border-radius:4px;object-fit:cover}
.vod-info{-webkit-flex:1;flex:1;min-width:0}
.vod-name{font-size:15px;color:#fff;margin-bottom:4px}
.vod-meta{font-size:12px;color:#999;line-height:1.5}
.vod-src{font-size:12px;color:#ff9d3c;margin-top:4px}
#vodDetail{background:#1e1e1e;border-radius:8px;padding:12px;margin-top:8px}
.vod-detail-head{display:-webkit-flex;display:flex;-webkit-align-items:center;align-items:center;gap:10px;margin-bottom:10px}
.vod-back{font-size:14px;padding:8px 12px;border-radius:8px;border:1px solid #444;background:#111;color:#eee;cursor:pointer}
.vod-ep-label{font-size:13px;color:#ff9d3c;margin:10px 0 4px;border-bottom:1px solid #333;padding-bottom:3px}
.vod-ep-item{display:block;padding:8px 10px;margin:3px 0;background:#2a2a2a;border-radius:6px;color:#eee;font-size:13px;text-decoration:none;cursor:pointer;-webkit-tap-highlight-color:rgba(255,255,255,.12)}
.vod-ep-item.locked{opacity:.45}
#authOverlay{position:fixed;top:0;left:0;width:100%;height:100%;background:rgba(0,0,0,.85);z-index:99;display:-webkit-flex;display:flex;-webkit-align-items:center;align-items:center;-webkit-justify-content:center;justify-content:center}
#authOverlay.hide{display:none}
#authBox{width:90%;max-width:340px;background:#1e1e1e;border-radius:12px;padding:20px;border:1px solid #444}
#authBox h3{font-size:17px;color:#ff9d3c;margin-bottom:8px}
#authBox p{font-size:13px;color:#bbb;line-height:1.6;margin-bottom:14px}
#authBox input{width:100%;padding:10px 12px;margin-bottom:10px;border-radius:8px;border:1px solid #444;background:#111;color:#eee;font-size:15px;-webkit-appearance:none}
#authBox button{width:100%;padding:11px;border-radius:8px;border:0;background:#ff9d3c;color:#111;font-size:15px;font-weight:bold}
#authErr{font-size:13px;color:#ff7676;min-height:18px;margin-bottom:8px}
#authDevices{margin-top:6px;border-top:1px solid #333;padding-top:8px}
.dev-item{display:-webkit-flex;display:flex;-webkit-justify-content:space-between;justify-content:space-between;-webkit-align-items:center;align-items:center;font-size:12px;color:#ccc;padding:6px 0;border-bottom:1px solid #2a2a2a}
.dev-name{-webkit-flex:1;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding-right:8px}
.dev-un{background:#333;border:1px solid #555;color:#ff9d3c;border-radius:6px;padding:4px 10px;font-size:12px;cursor:pointer;flex-shrink:0}
</style>
</head>
<body>
<div id="wrap">
  <div id="playerbar">
    <video id="v" webkit-playsinline playsinline preload="none" controls></video>
    <audio id="a" preload="none" controls style="width:100%;margin-top:6px;display:none"></audio>
    <div id="now">点下面任意频道开始播放（Safari 原生 HLS）</div>
    <div id="kbdHint" class="kbd-hint" style="font-size:11px;color:#777;padding:2px 0">快捷键：L 搜索 · ↑↓ 选台 · Enter 播放 · 空格 暂停 · +/- 音量 · M 静音 · F 全屏 · P 画中画</div>
    <div id="tabs">
      <button type="button" id="tabLive" class="on">看电视</button>
      <button type="button" id="tabFm">听广播</button>
      <button type="button" id="tabVod">影视剧</button>
    </div>
    <div id="storeWarn" class="hide" style="font-size:12px;color:#ff9d3c;padding:6px 2px;line-height:1.5;">⚠️ 浏览器处于无痕浏览或已阻止 Cookie：收藏 / 历史 / 授权刷新后会丢失。请在 设置 → Safari 中关闭「无痕」并允许 Cookie。</div>
    <div id="liveTools">
      <div id="tools">
        <input id="q" type="search" placeholder="搜索频道名 / 分组…" autocomplete="off">
        <button type="button" id="bAll" class="on">全部</button>
        <button type="button" id="bFav">收藏</button>
        <button type="button" id="bHist">最近</button>
        <button type="button" id="bRetry" class="hide">重试</button>
        <button type="button" id="bClear" class="hide">清空</button>
      </div>
    </div>
    <div id="vodPanel" class="hide">
      <div id="tools">
        <input id="vq" type="search" placeholder="输入片名搜索（如 流浪地球）" autocomplete="off">
        <button type="button" id="vSearch">搜索</button>
      </div>
      <div id="vodStatus">输入片名搜索（待授权：安装 UU-Player 客户端可免授权）</div>
      <div id="vodRecent"></div>
      <div id="vodDetail" class="hide"></div>
      <div id="vodResults"></div>
    </div>
  </div>
  <div id="list"></div>
  <p class="tip">FreeLAMP.com (LeisureLinux) | 仅聚合公开列表，不提供任何内容 | 片源可能随时失效</p>
</div>
<div id="authOverlay" class="hide">
  <div id="authBox">
    <h3>设备授权</h3>
    <p id="authMsg">您没有权限播放。请输入授权码（每个账号最多 3 台设备）。</p>
    <input id="authKey" type="password" placeholder="请输入授权码" autocomplete="off">
    <div id="authErr"></div>
    <div id="authDevices" class="hide"></div>
    <button type="button" id="authSubmit">验证并绑定</button>
  </div>
</div>
<script>
var CH = /*__DATA__*/[];
var FM = /*__FM__*/[];
(function(){
  var storageOk=(function(){ try{ localStorage.setItem('__iptv_t','1'); localStorage.removeItem('__iptv_t'); return true; }catch(e){ return false; } })();
  if(!storageOk){ var _sw=document.getElementById('storeWarn'); if(_sw) _sw.className=''; }
  var K_HIST_TV='iptv_hist_tv_v1', K_HIST_FM='iptv_hist_fm_v1',
      K_LAST_TV='iptv_last_tv_v1', K_LAST_FM='iptv_last_fm_v1',
      K_FAV_TV='iptv_fav_tv_v1', K_FAV_FM='iptv_fav_fm_v1';
  var HIST_MAX=30;
  var list=document.getElementById('list');
  var v=document.getElementById('v');
  var aEl=document.getElementById('a');
  var now=document.getElementById('now');
  var q=document.getElementById('q');
  var bAll=document.getElementById('bAll');
  var bFav=document.getElementById('bFav');
  var bHist=document.getElementById('bHist');
  var bRetry=document.getElementById('bRetry');
  var bClear=document.getElementById('bClear');
  var tabLive=document.getElementById('tabLive');
  var tabFm=document.getElementById('tabFm');
  var tabVod=document.getElementById('tabVod');
  var liveTools=document.getElementById('liveTools');
  var vodPanel=document.getElementById('vodPanel');
  var vq=document.getElementById('vq');
  var vSearch=document.getElementById('vSearch');
  var vodStatus=document.getElementById('vodStatus');
  var vodResults=document.getElementById('vodResults');
  var vodDetail=document.getElementById('vodDetail');
  var vodRecentEl=document.getElementById('vodRecent');
  var DEAD={}, HTTPHLS={};
  (function(){
    for(var i=0;i<CH.length;i++){
      if(CH[i].d) DEAD[CH[i].u]=1;
      if(CH[i].h) HTTPHLS[CH[i].u]=1;
    }
  })();
  var view='all', kw='', currentUrl='', currentName='', activeTab='live', openCat='';
  var favTV=lsGet(K_FAV_TV,null), favFM=lsGet(K_FAV_FM,null);
  var histTV=lsGet(K_HIST_TV,null), histFM=lsGet(K_HIST_FM,null);
  var lastTV=lsGet(K_LAST_TV,null), lastFM=lsGet(K_LAST_FM,null);
  var fmSet={};
  for(var fi=0;fi<(typeof FM!=='undefined'?FM:[]).length;fi++) fmSet[FM[fi].u]=1;

  // 旧版：单一收藏 iptv_fav_v1 + 单一历史 iptv_hist_v1 / iptv_last_v1 → 按 URL 拆到 TV / FM
  if(!favTV || !favFM){
    var oldFav=lsGet('iptv_fav_v1',[]);
    if(!favTV) favTV=[];
    if(!favFM) favFM=[];
    for(var oi=0;oi<(oldFav||[]).length;oi++){
      var oe=oldFav[oi]; if(!oe||!oe.u) continue;
      if(fmSet[oe.u]){ favFM.push(oe); } else { favTV.push(oe); }
    }
    lsSet(K_FAV_TV,favTV); lsSet(K_FAV_FM,favFM);
    try{ localStorage.removeItem('iptv_fav_v1'); }catch(e){}
  }
  if(!histTV || !histFM){
    var oldHist=lsGet('iptv_hist_v1',[]);
    if(!histTV) histTV=[];
    if(!histFM) histFM=[];
    for(var hi=0;hi<(oldHist||[]).length;hi++){
      var he=oldHist[hi]; if(!he||!he.u) continue;
      if(fmSet[he.u]) histFM.push(he); else histTV.push(he);
    }
    lsSet(K_HIST_TV,histTV); lsSet(K_HIST_FM,histFM);
    try{ localStorage.removeItem('iptv_hist_v1'); }catch(e){}
  }
  if(!lastTV || !lastFM){
    var oldLast=lsGet('iptv_last_v1',null);
    if(oldLast && oldLast.u){
      if(fmSet[oldLast.u]){ if(!lastFM) lastFM=oldLast; }
      else { if(!lastTV) lastTV=oldLast; }
    }
    if(!lastTV) lastTV=null;
    if(!lastFM) lastFM=null;
    lsSet(K_LAST_TV,lastTV); lsSet(K_LAST_FM,lastFM);
    try{ localStorage.removeItem('iptv_last_v1'); }catch(e){}
  }
  function curFav(){ return activeTab==='fm' ? favFM : favTV; }
  function saveFav(a){ if(activeTab==='fm'){ favFM=a; lsSet(K_FAV_FM,a); } else { favTV=a; lsSet(K_FAV_TV,a); } }
  function curHist(){ return activeTab==='fm' ? histFM : histTV; }
  function curLast(){ return activeTab==='fm' ? lastFM : lastTV; }

  function lsGet(k,def){
    try{ var s=localStorage.getItem(k); return s?JSON.parse(s):def; }catch(e){ return def; }
  }
  function lsSet(k,val){
    try{ localStorage.setItem(k,JSON.stringify(val)); }catch(e){}
  }
  function setHide(el,hidden){
    if(hidden){ if(el.className.indexOf('hide')<0) el.className+=' hide'; }
    else { el.className=el.className.replace(/\s*hide\s*/g,' ').replace(/^\s+|\s+$/g,''); }
  }
  function isFav(url){
    var fl=curFav();
    for(var i=0;i<fl.length;i++){ if(fl[i] && fl[i].u===url) return true; }
    return false;
  }
  function toggleFav(name,url){
    var fl=curFav();
    var next=[];
    for(var i=0;i<fl.length;i++){
      if(fl[i] && fl[i].u!==url) next.push(fl[i]);
    }
    if(next.length===fl.length){ next.unshift({n:name,u:url}); }
    saveFav(next); render();
  }
  function pushHist(name,url){
    var isFm=!!fmSet[url];
    var arr=isFm?histFM:histTV;
    var next=[], t=Date.now();
    for(var i=0;i<arr.length;i++){
      if(arr[i] && arr[i].u!==url) next.push(arr[i]);
    }
    next.unshift({n:name,u:url,t:t});
    next=next.slice(0,HIST_MAX);
    if(isFm){ histFM=next; lsSet(K_HIST_FM,next); lastFM={n:name,u:url}; lsSet(K_LAST_FM,lastFM); }
    else { histTV=next; lsSet(K_HIST_TV,next); lastTV={n:name,u:url}; lsSet(K_LAST_TV,lastTV); }
  }
  function fmtTime(t){
    var d=new Date(t);
    function p(n){ return n<10?'0'+n:''+n; }
    return (d.getMonth()+1)+'/'+d.getDate()+' '+p(d.getHours())+':'+p(d.getMinutes());
  }
  function isAudioOnly(u){ return /\.(mp3|aac|ogg|m4a)(\?|$)/i.test(u) || /icecast|streams\.kqed\.org|fm939\.wnyc\.org/i.test(u); }
  function isHlsUrl(u){ return /\.m3u8(\?|$)/i.test(u) || u.indexOf('/api/vod/proxy')>=0 || /\.mp4(\?|$)/i.test(u); }
  function stopAll(){
    try{ v.pause(); }catch(e){}
    try{ aEl.pause(); }catch(e){}
  }
  function playMedia(name,url){
    currentName=name; currentUrl=url;
    now.textContent='正在播放：'+name;
    setHide(bRetry,true);
    if(isAudioOnly(url)){
      try{ v.pause(); }catch(e){}
      v.style.display='none';
      aEl.style.display='';
      aEl.src=url; aEl.load();
      var p3=aEl.play(); if(p3 && p3['catch']) p3['catch'](function(){});
    } else if(isHlsUrl(url)){
      try{ aEl.pause(); }catch(e){}
      aEl.style.display='none';
      v.style.display='';
      v.src=url; v.load();
      var p=v.play(); if(p && p['catch']) p['catch'](function(){});
    } else {
      // 非 HLS（Icecast / 直链 MP3）：iOS 的 <video> 播不了，改用 <audio>
      try{ v.pause(); }catch(e){}
      v.style.display='none';
      aEl.style.display='';
      aEl.src=url; aEl.load();
      var p2=aEl.play(); if(p2 && p2['catch']) p2['catch'](function(){});
    }
  }
  function play(name,url){
    currentVodKey='';
    playMedia(name,url);
    pushHist(name,url);
    window.scrollTo(0,0);
    render();
    renderActive();
  }
  function makeRow(name,url,label){
    var row=document.createElement('div'); row.className='row';
    var a=document.createElement('a');
    a.className='ch'; a.href=url; a.textContent=name;
    a.setAttribute('data-url',url); a.setAttribute('data-name',name);
    if(currentUrl===url) row.className+=' active';
    if(DEAD[url]){
      var w=document.createElement('span');
      w.className='warn'; w.textContent='!';
      w.title='FLV 流：浏览器无法播放，需使用 VLC 等播放器';
      row.appendChild(w);
    } else if(HTTPHLS[url] && location.protocol==='https:'){
      var w2=document.createElement('span');
      w2.className='warn'; w2.textContent='!';
      w2.title='http 源：当前 https 页面可能拦截，请改用 http://iptv.freelamp.com';
      row.appendChild(w2);
    }
    row.appendChild(a);
    var st=document.createElement('span');
    st.className='star'+(isFav(url)?' on':'');
    st.textContent='★'; st.title='收藏/取消收藏';
    st.onclick=function(){ toggleFav(name,url); };
    row.appendChild(st);
    if(label){
      var small=document.createElement('span');
      small.style.cssText='color:#777;font-size:12px;padding-right:8px';
      small.textContent=label;
      row.insertBefore(small,st);
    }
    return row;
  }
  function heading(text){
    var h=document.createElement('h2'); h.textContent=text; return h;
  }
  function filterMatch(name,group){
    if(!kw) return true;
    return name.toLowerCase().indexOf(kw)>=0 || (group||'').toLowerCase().indexOf(kw)>=0;
  }
  function renderActive(){
    var rows=list.getElementsByTagName('a');
    for(var i=0;i<rows.length;i++){
      var r=rows[i].parentNode;
      if(rows[i].getAttribute('data-url')===currentUrl){
        if(r.className.indexOf('active')<0) r.className+=' active';
      } else {
        r.className=r.className.replace(/\s*active\s*/g,' ').replace(/^\s+|\s+$/g,'');
      }
    }
  }
  function render(){
    while(list.firstChild) list.removeChild(list.firstChild);
    var count=0;

    if(view==='hist'){
      var hh0=curHist();
      list.appendChild(heading(activeTab==='fm'?'最近收听':'最近观看'));
      for(var i=0;i<hh0.length;i++){
        var h=hh0[i];
        if(h && filterMatch(h.n,'')){ list.appendChild(makeRow(h.n,h.u,fmtTime(h.t))); count++; }
      }
      if(!count) list.appendChild(emptyRow(activeTab==='fm'?'还没有收听记录':'还没有播放历史'));
      return;
    }
    if(view==='fav'){
      list.appendChild(heading(activeTab==='fm'?'收藏广播':'收藏频道'));
      var fl2=curFav();
      for(var j=0;j<fl2.length;j++){
        var f=fl2[j];
        if(f && filterMatch(f.n,'')){ list.appendChild(makeRow(f.n,f.u,'')); count++; }
      }
      if(!count) list.appendChild(emptyRow('还没有收藏，点频道右侧 ★ 添加'));
      return;
    }

    var lastCur=curLast(), histCur=curHist();
    if(lastCur && !kw){
      list.appendChild(heading(activeTab==='fm'?'继续收听':'继续观看'));
      list.appendChild(makeRow(lastCur.n,lastCur.u,'▶'));
    }
    if(histCur.length && !kw){
      list.appendChild(heading(activeTab==='fm'?'最近收听':'最近观看'));
      var shown=0;
      for(var k=0;k<histCur.length && shown<6;k++){
        var hh=histCur[k];
        if(hh && hh.u!==(lastCur?lastCur.u:'')){
          list.appendChild(makeRow(hh.n,hh.u,fmtTime(hh.t))); shown++; count++;
        }
      }
    }
    var SRC=(activeTab==='fm')?FM:CH;
    var groups={}, order=[];
    for(var m=0;m<SRC.length;m++){
      var c=SRC[m], g=c.g||'其他';
      if(!filterMatch(c.n,g)) continue;
      if(!groups[g]){ groups[g]=[]; order.push(g); }
      groups[g].push(c); count++;
    }
    if(openCat && order.indexOf(openCat)<0) openCat='';
    for(var n=0;n<order.length;n++){
      var gname=order[n];
      var h=heading(gname);
      if(!kw && order.length>1){
        h.className='cat-head';
        h.onclick=(function(cat){ return function(){
          openCat=(openCat===cat)?'':cat;
          render();
        }; })(gname);
        h.setAttribute('data-cat',gname);
        var arrow=document.createElement('span');
        arrow.className='cat-arrow';
        arrow.textContent=(openCat===gname)?'▾':'▸';
        h.appendChild(arrow);
      }
      list.appendChild(h);
      if(kw || openCat===gname){
        var arr=groups[gname];
        for(var x=0;x<arr.length;x++){
          list.appendChild(makeRow(arr[x].n,arr[x].u,''));
        }
      }
    }
    if(!count) list.appendChild(emptyRow('没有匹配的频道'));
  }
  function emptyRow(text){
    var d=document.createElement('div'); d.className='empty'; d.textContent=text; return d;
  }
  function setView(vname){
    view=vname;
    bAll.className=vname==='all'?'on':'';
    bFav.className=vname==='fav'?'on':'';
    bHist.className=vname==='hist'?'on':'';
    setHide(bClear,vname!=='hist');
    render();
    window.scrollTo(0,0);
  }
  function switchTab(t){
    activeTab=t;
    tabLive.className=t==='live'?'on':'';
    tabFm.className=t==='fm'?'on':'';
    tabVod.className=t==='vod'?'on':'';
    setHide(liveTools,t==='vod');
    setHide(vodPanel,t!=='vod');
    if(t==='vod'){ renderVodRecent(); updateVodHint(); silentVerify(); }
    setHide(list,t==='vod');
    if(t!=='vod'){ setView('all'); }
    window.scrollTo(0,0);
  }

  // 点击频道（用 parentNode 上溯代替 iOS 9 不支持的 closest）
  list.addEventListener('click', function(ev){
    var el=ev.target;
    while(el && el!==list && !(el.tagName==='A' && el.className.indexOf('ch')>=0)) el=el.parentNode;
    if(!el || el===list) return;
    ev.preventDefault();
    play(el.getAttribute('data-name'), el.getAttribute('data-url'));
  });
  bAll.onclick=function(){ setView('all'); };
  bFav.onclick=function(){ setView('fav'); };
  bHist.onclick=function(){ setView('hist'); };
  bClear.onclick=function(){
    if(activeTab==='fm'){ histFM=[]; lastFM=null; lsSet(K_HIST_FM,histFM); lsSet(K_LAST_FM,lastFM); }
    else { histTV=[]; lastTV=null; lsSet(K_HIST_TV,histTV); lsSet(K_LAST_TV,lastTV); }
    render();
  };
  bRetry.onclick=function(){
    if(!currentUrl) return;
    var u=currentUrl;
    if(u.indexOf('iptv.freelamp.com/live/')>=0){
      u += (u.indexOf('?')>=0?'&':'?') + '_r=' + Date.now();
    }
    now.textContent='重试：'+currentName;
    setHide(bRetry,true);
    playMedia(currentName, u);
  };
  q.addEventListener('input', function(){
    kw=q.value.replace(/^\s+|\s+$/g,'').toLowerCase();
    render();
  });
  function mediaError(){
    now.textContent='⚠️ 播放失败：'+currentName+'（源可能已失效或 302 超时）';
    setHide(bRetry,false);
  }
  v.onerror=mediaError;
  aEl.onerror=mediaError;

  // ---------- 影视搜索（仅元数据，不代理视频） ----------
  var vodXhr=null;
  function vodDoSearch(){
    var wd=vq.value.replace(/^\s+|\s+$/g,'');
    if(!wd){ vodStatus.textContent='请输入片名'; return; }
    if(vodXhr){ try{ vodXhr.abort(); }catch(e){} }
    vodStatus.textContent='搜索中…';
    while(vodResults.firstChild) vodResults.removeChild(vodResults.firstChild);
    setHide(vodDetail,true);
    vodXhr=new XMLHttpRequest();
    var vurl='/api/vod/search?wd='+encodeURIComponent(wd);
    if(auth && auth.user && auth.token){
      vurl+='&user='+encodeURIComponent(auth.user)+'&token='+encodeURIComponent(auth.token)+'&fp='+encodeURIComponent(deviceFp());
    }
    vodXhr.open('GET',vurl,true);
    vodXhr.timeout=15000;
    vodXhr.onreadystatechange=function(){
      if(vodXhr.readyState!==4) return;
      var dv=null; try{ dv=JSON.parse(vodXhr.responseText); }catch(e){}
      if(vodXhr.status!==200){
        var emsg=(dv&&dv.error)||('HTTP '+vodXhr.status);
        vodStatus.textContent='搜索失败：'+emsg;
        if(vodXhr.status===403){ showAuth('您没有权限播放。请输入授权码'); }
        return;
      }
      var data;
      try{ data=JSON.parse(vodXhr.responseText); }catch(e){ vodStatus.textContent='解析失败'; return; }
      var okN=0, fails=[], sites=data.sites||[];
      for(var i=0;i<sites.length;i++){ if(sites[i].ok) okN++; else fails.push(sites[i].name); }
      vodStatus.textContent='源 '+okN+'/'+sites.length+' 可用 · '+(data.took_ms||0)+'ms · 找到 '+(data.items||[]).length+' 部'+
        (fails.length?' · 失败：'+fails.join('、'):'');
      renderVodResults(data.items||[]);
    };
    vodXhr.ontimeout=function(){ vodStatus.textContent='搜索超时，请重试'; };
    vodXhr.send();
  }
  function renderVodResults(items){
    while(vodResults.firstChild) vodResults.removeChild(vodResults.firstChild);
    if(!items.length){ vodResults.appendChild(emptyRow('没有找到匹配影片')); return; }
    for(var i=0;i<items.length;i++){
      var it=items[i];
      var card=document.createElement('div'); card.className='vod-card';
      if(it.pic){
        var img=document.createElement('img');
        img.src=it.pic; img.alt='';
        card.appendChild(img);
      }
      var info=document.createElement('div'); info.className='vod-info';
      var nm=document.createElement('div'); nm.className='vod-name'; nm.textContent=it.name; info.appendChild(nm);
      var mt=document.createElement('div'); mt.className='vod-meta';
      mt.textContent=(it.year||'')+(it.remarks?' · '+it.remarks:'')+' · '+(it.sources||[]).length+' 个线路';
      info.appendChild(mt);
      var sr=document.createElement('div'); sr.className='vod-src';
      var sn=[];
      for(var j=0;j<Math.min(3,(it.sources||[]).length);j++) sn.push(it.sources[j].site+(it.sources[j].from?'·'+it.sources[j].from:''));
      sr.textContent=sn.join(' / ');
      info.appendChild(sr);
      card.appendChild(info);
      card.onclick=(function(item){ return function(){ showVodDetail(item); }; })(it);
      vodResults.appendChild(card);
    }
  }
  var K_VODPOS='iptv_vodpos_v1';
  var vodPos=lsGet(K_VODPOS,{}) || {};
  var currentVodKey='';
  var lastPosSave=0;
  function saveVodPos(force){
    if(!currentVodKey) return;
    var t=Date.now();
    if(!force && t-lastPosSave<5000) return;
    lastPosSave=t;
    var ct=v.currentTime||0, du=v.duration||0;
    if(du>0 && ct>du-5){ try{ delete vodPos[currentVodKey]; lsSet(K_VODPOS,vodPos); }catch(e){} return; }
    if(ct>3){ vodPos[currentVodKey]=Math.floor(ct); lsSet(K_VODPOS,vodPos); }
  }
  function fmtDur(s){
    s=Math.floor(s||0);
    var m=Math.floor(s/60), sec=s%60;
    return m+':'+(sec<10?'0'+sec:''+sec);
  }
  function playVodStream(playUrl,label,upstream){
    resumeDone=false;
    try{ aEl.pause(); }catch(e){}
    aEl.style.display='none';
    v.style.display='';
    currentVodKey=upstream||'';
    currentName=label; currentUrl=playUrl;
    now.textContent='正在播放：'+label+(currentVodKey&&vodPos[currentVodKey]>5?'（从 '+fmtDur(vodPos[currentVodKey])+' 继续）':'');
    setHide(bRetry,true);
    v.src=playUrl; v.load();
    var p=v.play(); if(p && p['catch']) p['catch'](function(){});
    window.scrollTo(0,0);
  }
  var K_VODREC='iptv_vod_recent_v1';
  var vodRecent=lsGet(K_VODREC,[]);
  function vodProxyFor(upstream){
    var p='/api/vod/proxy.m3u8?url='+encodeURIComponent(upstream);
    if(auth && auth.user && auth.token){
      p+='&user='+encodeURIComponent(auth.user)+'&token='+encodeURIComponent(auth.token)+'&fp='+encodeURIComponent(deviceFp());
    }
    return p;
  }
  function pushVodRecent(name,ep){
    var arr=vodRecent||[], next=[], t=Date.now();
    for(var i=0;i<arr.length;i++){ if(arr[i] && arr[i].u!==ep.url) next.push(arr[i]); }
    next.unshift({n:name, e:(ep.ep||''), u:ep.url, t:t});
    vodRecent=next.slice(0,10);
    lsSet(K_VODREC, vodRecent);
    renderVodRecent();
  }
  function renderVodRecent(){
    while(vodRecentEl.firstChild) vodRecentEl.removeChild(vodRecentEl.firstChild);
    if(!vodRecent || !vodRecent.length){ setHide(vodRecentEl,true); return; }
    setHide(vodRecentEl,false);
    var head=document.createElement('div'); head.className='vod-recent-head';
    var lbl=document.createElement('span'); lbl.className='vod-recent-title'; lbl.textContent='最近观看（'+vodRecent.length+'/10）';
    head.appendChild(lbl);
    var clr=document.createElement('button'); clr.type='button'; clr.className='vod-recent-clear'; clr.textContent='清空';
    clr.onclick=function(){ vodRecent=[]; lsSet(K_VODREC, []); renderVodRecent(); };
    head.appendChild(clr);
    vodRecentEl.appendChild(head);
    for(var i=0;i<vodRecent.length;i++){
      var it=vodRecent[i];
      var row=document.createElement('div'); row.className='vod-recent-item';
      row.textContent=it.n+(it.e?' · '+it.e:'')+'   '+fmtTime(it.t)+(vodPos[it.u]>5?'   ▶ 从 '+fmtDur(vodPos[it.u])+' 继续':'');
      row.onclick=(function(item){ return function(){
        if(!authOk){ showAuth('您没有权限播放。请输入授权码'); return; }
        playVodStream(vodProxyFor(item.u), item.n+(item.e?' '+item.e:''), item.u);
      }; })(it);
      vodRecentEl.appendChild(row);
    }
  }
  function onVodEpisode(item,ep){
    if(ep && ep.play_url){ playVodStream(ep.play_url, item.name+' '+(ep.ep||''), ep.url); pushVodRecent(item.name, ep); return; }
    requireVodAuth();
  }
  function showVodDetail(item){
    vodCurrentItem=item;
    while(vodDetail.firstChild) vodDetail.removeChild(vodDetail.firstChild);
    setHide(vodDetail,false);
    var head=document.createElement('div'); head.className='vod-detail-head';
    var back=document.createElement('button'); back.type='button'; back.className='vod-back'; back.textContent='← 返回';
    back.onclick=function(){ setHide(vodDetail,true); };
    head.appendChild(back);
    var title=document.createElement('div'); title.className='vod-name'; title.textContent=item.name;
    head.appendChild(title);
    vodDetail.appendChild(head);
    var sources=item.sources||[];
    for(var i=0;i<sources.length;i++){
      var s=sources[i];
      var eps=s.episodes||[];
      var dead=(s.playable===false);
      var lbl=document.createElement('div'); lbl.className='vod-ep-label';
      lbl.textContent=s.site+(s.from?' · '+s.from:'')+'（'+eps.length+' 集）'+(dead?' · 源暂不可用':'');
      vodDetail.appendChild(lbl);
      for(var j=0;j<eps.length;j++){
        var ep=eps[j];
        var d=document.createElement('div');
        d.className='vod-ep-item'+((dead||!ep.play_url)?' locked':'');
        d.textContent=(ep.ep||('第 '+(j+1)+' 集'))+(dead?' / 源不可用':(ep.play_url?' / 播放':' / 需授权'));
        d.onclick=(function(itm,epi,isDead){ return function(){ if(isDead) return; onVodEpisode(itm,epi); }; })(item,ep,dead);
        vodDetail.appendChild(d);
      }
    }
  }
  tabLive.onclick=function(){ switchTab('live'); };
  tabFm.onclick=function(){ switchTab('fm'); };
  tabVod.onclick=function(){ switchTab('vod'); };
  vSearch.onclick=vodDoSearch;
  vq.addEventListener('keydown',function(e){ if(e.key==='Enter'){ e.preventDefault(); vodDoSearch(); } });
  // 聚焦影视搜索框时先做授权判断；未授权直接弹窗，并收起键盘
  vq.addEventListener('focus',function(){
    if(authOk) return;
    if(auth && auth.user && auth.token){ verifyAuth(); }
    else { showAuth('您没有权限播放。请输入授权码'); }
    try{ vq.blur(); }catch(e){}
  });

  // ---------- 设备授权（ES5，指纹 + 授权码） ----------
  var K_AUTH='iptv_auth_v1';
  var auth=lsGet(K_AUTH,null);
  var authOk=false;
  var deviceCount=0;
  function updateVodHint(){
    if(authOk){ vodStatus.textContent='输入片名搜索（已授权'+(deviceCount?deviceCount+'台设备':'')+'）'; }
    else { vodStatus.textContent='输入片名搜索（待授权：安装 UU-Player 客户端可免授权）'; }
  }
  var authOverlay=document.getElementById('authOverlay');
  var authMsg=document.getElementById('authMsg');
  var authKey=document.getElementById('authKey');
  var authErr=document.getElementById('authErr');
  var authDevices=document.getElementById('authDevices');
  var authSubmit=document.getElementById('authSubmit');

  function simpleHash(s){
    var h=2166136261;
    for(var i=0;i<s.length;i++){ h^=s.charCodeAt(i); h=(h*16777619)>>>0; }
    return ('00000000'+h.toString(16)).slice(-8);
  }
  function deviceLabel(){
    var ua=navigator.userAgent||'';
    var dev='设备';
    if(/iPad/.test(ua)) dev='iPad';
    else if(/iPhone/.test(ua)) dev='iPhone';
    else if(/Android/.test(ua)) dev='Android';
    else if(/Windows/.test(ua)) dev='Windows';
    else if(/Macintosh|Mac OS X/.test(ua)) dev='macOS';
    else if(/Linux/.test(ua)) dev='Linux';
    var br='浏览器';
    if(/CriOS/.test(ua)) br='Chrome';
    else if(/FxiOS/.test(ua)) br='Firefox';
    else if(/EdgiOS|Edg\//.test(ua)) br='Edge';
    else if(/Chrome\//.test(ua)) br='Chrome';
    else if(/Firefox\//.test(ua)) br='Firefox';
    else if(/Safari\//.test(ua)) br='Safari';
    return dev+' '+br;
  }
  function fmtTs(ms){
    if(!ms) return '';
    var d=new Date(ms);
    function p(n){ return n<10?'0'+n:''+n; }
    return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
  }
  function renderDevices(list){
    while(authDevices.firstChild) authDevices.removeChild(authDevices.firstChild);
    if(!list || !list.length){ setHide(authDevices,true); return; }
    setHide(authDevices,false);
    for(var i=0;i<list.length;i++){
      var dv=list[i];
      var row=document.createElement('div'); row.className='dev-item';
      var nm=document.createElement('span'); nm.className='dev-name';
      nm.textContent=(dv.label||'未命名设备')+(dv.last_seen?' · '+fmtTs(dv.last_seen):'');
      row.appendChild(nm);
      var btn=document.createElement('button'); btn.type='button'; btn.className='dev-un'; btn.textContent='解绑';
      btn.onclick=(function(id){ return function(){ removeDevice(id); }; })(dv.id);
      row.appendChild(btn);
      authDevices.appendChild(row);
    }
  }
  function removeDevice(id){
    var k=authKey.value.replace(/[\s\u200b-\u200f\ufeff]/g,'');
    if(!k){ setAuthErr('请先在输入框粘贴授权码'); return; }
    authXhr('POST','/api/auth/remove',{apikey:k,id:id},function(){
      setAuthErr('已解绑，正在重新验证…');
      authSubmit.onclick();
    },function(err){ setAuthErr(err); });
  }
  function deviceFp(){
    var parts=[];
    parts.push(navigator.userAgent||'');
    parts.push(navigator.platform||'');
    parts.push((screen.width||0)+'x'+(screen.height||0)+'x'+(screen.colorDepth||0));
    parts.push(String(window.devicePixelRatio||1));
    parts.push(navigator.language||'');
    try{
      var c=document.createElement('canvas'); c.width=64; c.height=64;
      var g=c.getContext('2d');
      if(g){ g.textBaseline='top'; g.font='14px Arial'; g.fillStyle='#f60'; g.fillRect(0,0,64,64); g.fillText('iptv-fp',2,2); parts.push(simpleHash(c.toDataURL())); }
    }catch(e){}
    return simpleHash(parts.join('|'));
  }
  function setAuthErr(t){ authErr.textContent=t||''; }
  function showAuth(msg){
    authOk=false;
    if(msg) authMsg.textContent=msg;
    setHide(authOverlay,false);
  }
  function hideAuth(){ setHide(authOverlay,true); authOk=true; }
  function authXhr(method,path,data,onOk,onFail,headers){
    var x=new XMLHttpRequest();
    x.open(method,path,true);
    x.timeout=12000;
    if(headers){ for(var hk in headers){ if(headers.hasOwnProperty(hk)) x.setRequestHeader(hk, headers[hk]); } }
    x.onreadystatechange=function(){
      if(x.readyState!==4) return;
      var d=null;
      try{ d=JSON.parse(x.responseText); }catch(e){}
      if(x.status!==200){ onFail((d && d.error) ? d.error : ('HTTP '+x.status), d); return; }
      if(!d){ onFail('响应解析失败', d); return; }
      if(!d.ok){ onFail(d.error||'您没有权限播放', d); return; }
      onOk(d);
    };
    x.ontimeout=function(){ onFail('请求超时'); };
    if(data) x.send(JSON.stringify(data)); else x.send();
  }
  function verifyAuth(){
    var fp=deviceFp();
    if(!auth || !auth.user || !auth.token){
      showAuth('您没有权限播放');
      return;
    }
    authXhr('GET','/api/auth/verify?user='+encodeURIComponent(auth.user),null,function(d){
      if(d.user!==auth.user){ showAuth('您没有权限播放'); return; }
      deviceCount=d.devices||deviceCount;
      hideAuth();
      updateVodHint();
      if(vq.value.replace(/^\s+|\s+$/g,'')) vodDoSearch(); else if(vodCurrentItem) showVodDetail(vodCurrentItem);
      if(activeTab==='vod'){ try{ vq.focus(); }catch(e){} }
    },function(err){ showAuth('您没有权限播放'); },{'X-Auth-Token':auth.token,'X-Device-FP':fp});
  }
  var vodCurrentItem=null;
  function requireVodAuth(){
    if(authOk) return;
    verifyAuth();
  }
  // 静默验证：只刷新 authOk/deviceCount，失败不弹窗（留给分集点击时弹）
  function silentVerify(){
    if(!auth || !auth.user || !auth.token){ updateVodHint(); return; }
    authXhr('GET','/api/auth/verify?user='+encodeURIComponent(auth.user),null,function(d){
      if(d.user!==auth.user){ updateVodHint(); return; }
      deviceCount=d.devices||deviceCount;
      authOk=true;
      updateVodHint();
    },function(err){ updateVodHint(); },{'X-Auth-Token':auth.token,'X-Device-FP':deviceFp()});
  }
  authSubmit.onclick=function(){
    var k=authKey.value.replace(/[\s\u200b-\u200f\ufeff]/g,'');
    if(!k){ setAuthErr('请输入授权码'); return; }
    setAuthErr('验证中…');
    authSubmit.disabled=true;
    authXhr('POST','/api/auth/login',{apikey:k,fp:deviceFp(),label:deviceLabel()},function(d){
      auth={user:d.user,token:d.token}; lsSet(K_AUTH,auth);
      deviceCount=d.devices||0;
      authKey.value=''; setAuthErr(''); authSubmit.disabled=false;
      renderDevices(null);
      hideAuth();
      updateVodHint();
      if(vq.value.replace(/^\s+|\s+$/g,'')) vodDoSearch(); else if(vodCurrentItem) showVodDetail(vodCurrentItem);
      if(activeTab==='vod'){ try{ vq.focus(); }catch(e){} }
    },function(err,d){
      setAuthErr(err); authSubmit.disabled=false;
      if(d && d.devices) renderDevices(d.devices);
    });
  };
  authKey.addEventListener('keydown',function(e){ if(e.key==='Enter'){ e.preventDefault(); authSubmit.onclick(); } });
  // 通过 URL 片段 #k=<64hex> 自动登录（片段不会发给服务器；用完立即 replaceState 清掉）
  // URL 片段 #pair=<64hex> → 换一个 8 位一次性配对码显示在屏幕上（给另一台设备手输）
  function pairFromHash(){
    var h=location.hash||'';
    var m=h.match(/(?:^#|&)pair=([0-9a-fA-F]{64})/);
    if(!m) return false;
    var k0=m[1];
    try{ if(window.history && history.replaceState) history.replaceState(null,'',location.pathname+location.search); }catch(e){}
    var x=new XMLHttpRequest();
    x.open('POST','/api/auth/pair',true);
    x.setRequestHeader('Content-Type','application/json');
    x.onreadystatechange=function(){
      if(x.readyState!==4) return;
      var d=null; try{ d=JSON.parse(x.responseText); }catch(e){}
      if(x.status===200 && d && d.code){
        authMsg.innerHTML='配对码<br><b style="font-size:30px;letter-spacing:4px;color:#ff9d3c">'+d.code+'</b><br>10 分钟内有效 · 在待配对的旧设备弹窗里输入这 8 位';
        setHide(authOverlay,false);
        authKey.style.display='none';
        authSubmit.style.display='none';
      } else {
        authMsg.textContent='生成配对码失败：'+((d&&d.error)||('HTTP '+x.status));
        setHide(authOverlay,false);
      }
    };
    x.send(JSON.stringify({apikey:k0}));
    return true;
  }
  function autoLoginFromHash(){
    var h=location.hash||'';
    var m=h.match(/(?:^#|&)k=([0-9a-fA-F]{64})/);
    if(!m) return false;
    try{ if(window.history && history.replaceState) history.replaceState(null,'',location.pathname+location.search); }catch(e){}
    authKey.value=m[1];
    authSubmit.onclick();
    return true;
  }
  function handleHash(){ if(pairFromHash()) return; autoLoginFromHash(); }
  window.addEventListener('hashchange', handleHash);
  handleHash();
  // ---------- 键盘快捷键（对齐 uu-player：L/↑↓/Enter/空格/+/-/M/F/P） ----------
  var selIdx=-1;
  function keyOf(e){
    if(e.key) return e.key;
    var m={37:'ArrowLeft',38:'ArrowUp',39:'ArrowRight',40:'ArrowDown',13:'Enter',27:'Escape',32:' '};
    return m[e.keyCode] || (e.keyCode ? String.fromCharCode(e.keyCode).toLowerCase() : '');
  }
  function visibleRows(){
    var rows=[], els=list.querySelectorAll('a.ch');
    for(var i=0;i<els.length;i++){
      var r=els[i].parentNode;
      if(r && r.className.indexOf('hide')<0) rows.push(els[i]);
    }
    return rows;
  }
  function highlightRow(){
    var rows=visibleRows();
    for(var i=0;i<rows.length;i++){
      var r=rows[i].parentNode;
      if(i===selIdx){ if(r.className.indexOf('sel')<0) r.className+=' sel'; }
      else r.className=r.className.replace(/\s*sel\s*/g,' ').replace(/^\s+|\s+$/g,'');
    }
    if(rows[selIdx]){ try{ rows[selIdx].scrollIntoView(false); }catch(e){} }
  }
  function toggleFullscreen(){
    if(document.fullscreenElement || document.webkitFullscreenElement){
      if(document.exitFullscreen) document.exitFullscreen();
      else if(document.webkitExitFullscreen) document.webkitExitFullscreen();
    } else if(v.webkitEnterFullscreen){
      try{ v.webkitEnterFullscreen(); }catch(e){}
    } else if(v.requestFullscreen){
      v.requestFullscreen();
    } else if(v.webkitRequestFullscreen){
      v.webkitRequestFullscreen();
    }
  }
  // 影视进度：进入元数据后跳到上次位置；timeupdate 节流保存；播完清除
  var resumeDone=false;
  function tryResumeSeek(){
    if(resumeDone) return;
    resumeDone=true;
    if(currentVodKey && vodPos[currentVodKey]>5){
      try{ v.currentTime=vodPos[currentVodKey]; }catch(e){}
    }
  }
  v.addEventListener('loadedmetadata', tryResumeSeek);
  v.addEventListener('canplay', tryResumeSeek);
  v.addEventListener('timeupdate', function(){ saveVodPos(false); });
  v.addEventListener('pause', function(){ saveVodPos(true); });
  v.addEventListener('ended', function(){
    if(currentVodKey){ try{ delete vodPos[currentVodKey]; lsSet(K_VODPOS,vodPos); }catch(e){} }
    currentVodKey='';
  });

  document.addEventListener('keydown', function(e){
    var tag=((e.target && e.target.tagName)||'').toUpperCase();
    var k=keyOf(e);
    if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT'){
      if(k==='Escape'){ try{ e.target.blur(); }catch(err){} }
      return;
    }
    var lk=(k||'').toLowerCase();
    if(lk==='l'){
      e.preventDefault();
      if(activeTab==='vod'){ vq.focus(); } else { q.focus(); }
      return;
    }
    if(activeTab!=='vod' && (k==='ArrowDown'||k==='ArrowUp'||k==='Enter')){
      var rows=visibleRows();
      if(!rows.length) return;
      if(k==='ArrowDown'){ e.preventDefault(); selIdx=(selIdx+1)%rows.length; highlightRow(); return; }
      if(k==='ArrowUp'){ e.preventDefault(); selIdx=(selIdx-1+rows.length)%rows.length; highlightRow(); return; }
      if(k==='Enter'){
        e.preventDefault();
        if(selIdx>=0 && selIdx<rows.length){
          var el=rows[selIdx];
          play(el.getAttribute('data-name'), el.getAttribute('data-url'));
        }
        return;
      }
    }
    if(k===' '){
      e.preventDefault();
      try{ var m=(v.style.display==='none')?aEl:v; if(m.paused) m.play(); else m.pause(); }catch(err){}
    } else if(k==='+'||k==='='){
      e.preventDefault();
      try{ v.volume=Math.min(v.volume+0.1,1); }catch(err){}
    } else if(k==='-'){
      e.preventDefault();
      try{ v.volume=Math.max(v.volume-0.1,0); }catch(err){}
    } else if(lk==='m'){
      e.preventDefault();
      try{ v.muted=!v.muted; }catch(err){}
    } else if(lk==='f'){
      e.preventDefault();
      toggleFullscreen();
    } else if(lk==='p'){
      e.preventDefault();
      if(document.pictureInPictureElement){
        try{ document.exitPictureInPicture(); }catch(err){}
      } else if(v.requestPictureInPicture){
        try{ v.requestPictureInPicture(); }catch(err){}
      }
    }
  });

  // 快捷键提示仅在桌面浏览器显示（触屏设备隐藏）
  (function(){
    var isMobile = /iPad|iPhone|iPod|Android/i.test(navigator.userAgent||'');
    if(isMobile){ setHide(document.getElementById('kbdHint'), true); }
  })();
  renderVodRecent();
  updateVodHint();
  silentVerify();
  render();
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
