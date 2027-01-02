#!/usr/bin/env python3
"""按类别生成「多轨道」播放列表 —— 每个类别一个 m3u，里面是该类全部频道。

和 gen_vlc_singles.py 的区别：
  · gen_vlc_singles.py → 一个频道一个 m3u（1 条轨道），给「浏览」按文件夹翻
  · 本脚本           → 一个类别一个 m3u（N 条轨道），给 VLC 的「播放列表」tab 用，
                        打开后 ⏮/⏭ 就在这个类别内切台

用法：  python3 scripts/gen_category_playlists.py [输出目录]
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ["all.m3u", "ningbo.m3u", "fm.m3u"]

# 与 gen_vlc_singles.py / vlc_organize.py 保持同一套分类与编号
from importlib import import_module
sys.path.insert(0, str(ROOT / "scripts"))
_singles = import_module("gen_vlc_singles")          # noqa: E402


def main():
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "vlc-categories"
    outdir.mkdir(parents=True, exist_ok=True)

    cats = {}          # category -> [(extinf, url)]
    for src in SOURCES:
        p = ROOT / src
        if not p.exists():
            continue
        for extinf, url, group, name in _singles.parse(p):
            cat = _singles.classify(group, name, _singles.TV_RULES if src != "fm.m3u" else _singles.FM_RULES)
            if src == "ningbo.m3u":
                cat = "01 宁波台"
            cats.setdefault(cat, []).append((extinf, url))

    total = 0
    for cat in sorted(cats):
        items = cats[cat]
        lines = ["#EXTM3U"]
        for extinf, url in items:
            lines.append(extinf)
            lines.append(url)
        # 文件名沿用分类名（"01 宁波台" 这种带序号前缀的），VLC 播放列表 tab 按字母排
        target = outdir / f"{cat}.m3u"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        total += len(items)
        print(f"  {cat:16s} {len(items):3d} 条轨道")

    print(f"生成 {len(cats)} 个分类播放列表（合计 {total} 条轨道）-> {outdir}")


if __name__ == "__main__":
    main()
