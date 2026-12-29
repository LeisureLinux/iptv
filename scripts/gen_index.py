#!/usr/bin/env python3
"""从 all.m3u + ningbo.m3u 生成静态网页播放器 index.html（iOS 10 Safari 原生 HLS，无外部依赖）。

用法: python3 scripts/gen_index.py   (在仓库根目录运行)
"""
import html
import re
import sys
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
            # EXTINF 行最后一个逗号后是频道名
            tail = line.split(",", 1)
            name = tail[1].strip() if len(tail) > 1 else (attrs.get("tvg-name") or "未知")
        elif line and not line.startswith("#"):
            if name:
                chans.append((group, name, line, logo))
            name = None
    return chans


def main():
    all_chans = parse_m3u(ROOT / "all.m3u")
    ningbo = parse_m3u(ROOT / "ningbo.m3u")

    # 频道数据内嵌为 JSON（iOS 10 Safari 支持 JSON.parse）
    import json
    data = [
        {"g": g or "", "n": n, "u": u, "l": l}
        for (g, n, u, l) in (ningbo + all_chans)
    ]

    page = TEMPLATE.replace("/*__DATA__*/[]", json.dumps(data, ensure_ascii=False))

    out = ROOT / "index.html"
    out.write_text(page, encoding="utf-8")
    print(f"生成 {out}: {len(data)} 个频道（含宁波 {len(ningbo)} 路 Worker 签名流）")
    if not data:
        sys.exit("没有解析到频道，检查 m3u 文件")


# iOS 10 兼容要点：不用 ES6 语法之外的特性也行，但 Safari 10 支持 ES6；
# 关键是 <video> 原生 HLS（webkit-playsinline）、无 MSE/hls.js、无外部资源。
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
#playerbar{position:sticky;top:0;z-index:9;background:#111;padding:6px 0 4px}
video{width:100%;background:#000;border-radius:8px;min-height:180px}
#now{font-size:14px;color:#ff9d3c;padding:6px 2px 2px;min-height:20px}
#q{width:100%;padding:9px 12px;margin-top:6px;border-radius:8px;border:1px solid #333;
   background:#1e1e1e;color:#eee;font-size:15px;-webkit-appearance:none}
h2{font-size:15px;color:#ff9d3c;margin:16px 0 6px;border-bottom:1px solid #333;padding-bottom:4px}
a.ch{display:block;padding:11px 14px;margin:5px 0;background:#1e1e1e;border-radius:8px;
     color:#eee;text-decoration:none;font-size:15px}
a.ch:active,a.ch.playing{background:#333}
.tip{color:#777;font-size:12px;margin:8px 0;line-height:1.5}
.hide{display:none}
</style>
</head>
<body>
<div id="wrap">
  <div id="playerbar">
    <video id="v" webkit-playsinline playsinline preload="none" controls></video>
    <div id="now">点下面任意频道开始播放（Safari 原生 HLS）</div>
    <input id="q" type="search" placeholder="搜索频道名…" autocomplete="off">
  </div>
  <div id="list"></div>
  <p class="tip">FreeLAMP.com (LeisureLinux) | 仅聚合公开列表，不提供任何内容 | 源会随时失效</p>
</div>
<script>
var CH = /*__DATA__*/[];
(function(){
  var list = document.getElementById('list');
  var v = document.getElementById('v');
  var now = document.getElementById('now');
  var q = document.getElementById('q');

  // 按分组渲染
  var groups = {}, order = [];
  CH.forEach(function(c){
    var g = c.g || '其他';
    if(!groups[g]){ groups[g]=[]; order.push(g); }
    groups[g].push(c);
  });
  order.forEach(function(g){
    var h = document.createElement('h2'); h.textContent = g; h.className='grp'; list.appendChild(h);
    groups[g].forEach(function(c, i){
      var a = document.createElement('a');
      a.className='ch'; a.href=c.u; a.textContent=c.n; a.dataset.url=c.u; a.dataset.name=c.n;
      list.appendChild(a);
    });
  });

  // 点击频道 → 内联播放；JS 失效时退化为普通链接（系统播放器）
  list.addEventListener('click', function(ev){
    var a = ev.target.closest ? ev.target.closest('a.ch') : null;
    if(!a) return;
    ev.preventDefault();
    Array.prototype.forEach.call(document.querySelectorAll('a.ch.playing'),function(x){x.classList.remove('playing')});
    a.classList.add('playing');
    now.textContent = '正在播放：' + a.dataset.name;
    v.src = a.dataset.url;
    v.load();
    var p = v.play(); if(p && p['catch']) p['catch'](function(){});
    window.scrollTo(0,0);
  });

  v.onerror = function(){
    now.textContent = now.textContent.replace('正在播放','⚠️ 播放失败(源可能已失效)') + ' —— 长按频道可改用系统播放器打开';
  };

  // 搜索：过滤频道 + 隐藏空分组
  q.addEventListener('input', function(){
    var kw = q.value.trim().toLowerCase();
    var items = document.querySelectorAll('a.ch');
    Array.prototype.forEach.call(items, function(a){
      a.classList.toggle('hide', kw && a.dataset.name.toLowerCase().indexOf(kw) < 0);
    });
    // 隐藏没有可见频道的分组标题
    var nodes = list.children;
    for(var i=0;i<nodes.length;i++){
      if(nodes[i].tagName==='H2'){
        var any=false, j=i+1;
        while(j<nodes.length && nodes[j].tagName!=='H2'){
          if(!nodes[j].classList.contains('hide')) any=true;
          j++;
        }
        nodes[i].classList.toggle('hide', kw && !any);
      }
    }
  });
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
