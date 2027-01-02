#!/usr/bin/env python3
"""从 all.m3u + ningbo.m3u 生成静态网页播放器 index.html（iOS 9+ Safari 原生 HLS，ES5，无外部依赖）。

用法: python3 scripts/gen_index.py   (在仓库根目录运行)

兼容目标：iOS 9.3.6 Safari / Chrome 61 / Win7 Firefox 115 ESR
  - 纯 ES5：var / function / for / JSON / localStorage / XMLHttpRequest
  - 不用 ES6（const/let/箭头/async/fetch）、不用 Element.closest、
    不用 classList.toggle(cls, force)（iOS 10+ 才支持第二参数）
  - <video> 原生 HLS（webkit-playsinline），无 hls.js、无 MSE、无外部资源
  - 功能：频道搜索（名称+分组）、收藏、播放历史、上次观看续播、失败重试
"""
import json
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
#tools{display:-webkit-flex;display:flex;-webkit-flex-wrap:wrap;flex-wrap:wrap;gap:6px;margin-top:6px}
#tools button,#tools input{font-size:14px;border-radius:8px;border:1px solid #333;background:#1e1e1e;color:#eee;padding:8px 12px}
#tools input#q{-webkit-flex:1;flex:1;min-width:140px;-webkit-appearance:none}
#tools button.on{background:#ff9d3c;color:#111;border-color:#ff9d3c}
#tools button.hide{display:none}
h2{font-size:15px;color:#ff9d3c;margin:16px 0 6px;border-bottom:1px solid #333;padding-bottom:4px}
.row{display:-webkit-flex;display:flex;-webkit-align-items:center;align-items:center;margin:5px 0;background:#1e1e1e;border-radius:8px}
.row.active{background:#333}
a.ch{-webkit-flex:1;flex:1;display:block;padding:11px 14px;color:#eee;text-decoration:none;font-size:15px}
.star{padding:10px 12px;color:#555;font-size:17px;cursor:pointer}
.star.on{color:#ff9d3c}
.empty{color:#777;font-size:14px;padding:14px 4px}
.tip{color:#777;font-size:12px;margin:8px 0;line-height:1.5}
.hide{display:none}
</style>
</head>
<body>
<div id="wrap">
  <div id="playerbar">
    <video id="v" webkit-playsinline playsinline preload="none" controls></video>
    <div id="now">点下面任意频道开始播放（Safari 原生 HLS）</div>
    <div id="tools">
      <input id="q" type="search" placeholder="搜索频道名 / 分组…" autocomplete="off">
      <button type="button" id="bAll" class="on">全部</button>
      <button type="button" id="bFav">收藏</button>
      <button type="button" id="bHist">最近</button>
      <button type="button" id="bRetry" class="hide">重试</button>
      <button type="button" id="bClear" class="hide">清空</button>
    </div>
  </div>
  <div id="list"></div>
  <p class="tip">FreeLAMP.com (LeisureLinux) | 仅聚合公开列表，不提供任何内容 | 源会随时失效</p>
</div>
<script>
var CH = /*__DATA__*/[];
(function(){
  var K_HIST='iptv_hist_v1', K_FAV='iptv_fav_v1', K_LAST='iptv_last_v1';
  var HIST_MAX=30;
  var list=document.getElementById('list');
  var v=document.getElementById('v');
  var now=document.getElementById('now');
  var q=document.getElementById('q');
  var bAll=document.getElementById('bAll');
  var bFav=document.getElementById('bFav');
  var bHist=document.getElementById('bHist');
  var bRetry=document.getElementById('bRetry');
  var bClear=document.getElementById('bClear');
  var view='all', kw='', currentUrl='', currentName='';
  var hist=lsGet(K_HIST,[]), fav=lsGet(K_FAV,[]), last=lsGet(K_LAST,null);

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
    for(var i=0;i<fav.length;i++){ if(fav[i] && fav[i].u===url) return true; }
    return false;
  }
  function toggleFav(name,url){
    var next=[];
    for(var i=0;i<fav.length;i++){
      if(fav[i] && fav[i].u!==url) next.push(fav[i]);
    }
    if(next.length===fav.length){ next.push({n:name,u:url}); }
    fav=next; lsSet(K_FAV,fav); render();
  }
  function pushHist(name,url){
    var next=[], t=Date.now();
    for(var i=0;i<hist.length;i++){
      if(hist[i] && hist[i].u!==url) next.push(hist[i]);
    }
    next.unshift({n:name,u:url,t:t});
    hist=next.slice(0,HIST_MAX); lsSet(K_HIST,hist);
    last={n:name,u:url}; lsSet(K_LAST,last);
  }
  function fmtTime(t){
    var d=new Date(t);
    function p(n){ return n<10?'0'+n:''+n; }
    return (d.getMonth()+1)+'/'+d.getDate()+' '+p(d.getHours())+':'+p(d.getMinutes());
  }
  function play(name,url){
    currentName=name; currentUrl=url;
    now.textContent='正在播放：'+name;
    setHide(bRetry,true);
    v.src=url; v.load();
    var p=v.play(); if(p && p['catch']) p['catch'](function(){});
    pushHist(name,url);
    window.scrollTo(0,0);
    renderActive();
  }
  function makeRow(name,url,label){
    var row=document.createElement('div'); row.className='row';
    var a=document.createElement('a');
    a.className='ch'; a.href=url; a.textContent=name;
    a.setAttribute('data-url',url); a.setAttribute('data-name',name);
    if(currentUrl===url) row.className+=' active';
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
      list.appendChild(heading('最近观看'));
      for(var i=0;i<hist.length;i++){
        var h=hist[i];
        if(h && filterMatch(h.n,'')){ list.appendChild(makeRow(h.n,h.u,fmtTime(h.t))); count++; }
      }
      if(!count) list.appendChild(emptyRow('还没有播放历史'));
      return;
    }
    if(view==='fav'){
      list.appendChild(heading('收藏频道'));
      for(var j=0;j<fav.length;j++){
        var f=fav[j];
        if(f && filterMatch(f.n,'')){ list.appendChild(makeRow(f.n,f.u,'')); count++; }
      }
      if(!count) list.appendChild(emptyRow('还没有收藏，点频道右侧 ★ 添加'));
      return;
    }

    // 全部视图：顶部「继续观看」+「最近」快捷区，然后按分组完整列表
    if(last && !kw){
      list.appendChild(heading('继续观看'));
      list.appendChild(makeRow(last.n,last.u,'▶'));
    }
    if(hist.length && !kw){
      list.appendChild(heading('最近观看'));
      var shown=0;
      for(var k=0;k<hist.length && shown<6;k++){
        var hh=hist[k];
        if(hh && hh.u!==(last?last.u:'')){
          list.appendChild(makeRow(hh.n,hh.u,fmtTime(hh.t))); shown++; count++;
        }
      }
    }
    var groups={}, order=[];
    for(var m=0;m<CH.length;m++){
      var c=CH[m], g=c.g||'其他';
      if(!filterMatch(c.n,g)) continue;
      if(!groups[g]){ groups[g]=[]; order.push(g); }
      groups[g].push(c); count++;
    }
    for(var n=0;n<order.length;n++){
      list.appendChild(heading(order[n]));
      var arr=groups[order[n]];
      for(var x=0;x<arr.length;x++){
        list.appendChild(makeRow(arr[x].n,arr[x].u,''));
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
    hist=[]; last=null; lsSet(K_HIST,hist); lsSet(K_LAST,last); render();
  };
  bRetry.onclick=function(){
    if(!currentUrl) return;
    var u=currentUrl;
    if(u.indexOf('iptv.freelamp.com/live/')>=0){
      u += (u.indexOf('?')>=0?'&':'?') + '_r=' + Date.now();
    }
    now.textContent='重试：'+currentName;
    setHide(bRetry,true);
    v.src=u; v.load();
    var p=v.play(); if(p && p['catch']) p['catch'](function(){});
  };
  q.addEventListener('input', function(){
    kw=q.value.replace(/^\s+|\s+$/g,'').toLowerCase();
    render();
  });
  v.onerror=function(){
    now.textContent='⚠️ 播放失败：'+currentName+'（源可能已失效或 302 超时）';
    setHide(bRetry,false);
  };
  render();
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
