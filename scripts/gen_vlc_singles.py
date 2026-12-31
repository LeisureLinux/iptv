#!/usr/bin/env python3
"""把 all.m3u + ningbo.m3u 拆成「一个频道一个 .m3u 文件」。

用途：iOS 版 VLC 2.9 不能在播放列表里切台（VideoLAN #22246），
但媒体库里的单个文件可以直接点开播放。文件名 = 频道名，
配合 VLC 的搜索框就能按名字找到台。

用法：python3 scripts/gen_vlc_singles.py [输出目录]
默认输出到 ./vlc-singles/
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ["all.m3u", "ningbo.m3u"]

BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def parse(path: Path):
    """解析 m3u：返回 [(extinf_line, url, group, name)]"""
    out = []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    extinf = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            extinf = line
            continue
        if line.startswith("#"):
            continue
        if extinf is None:
            continue
        name = extinf.rsplit(",", 1)[-1].strip() or "unnamed"
        m = re.search(r'group-title="([^"]*)"', extinf)
        group = m.group(1) if m else ""
        out.append((extinf, line, group, name))
        extinf = None
    return out


def safe(name: str) -> str:
    name = BAD_CHARS.sub("_", name).strip()
    return name[:80] or "unnamed"


def main():
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "vlc-singles"
    outdir.mkdir(parents=True, exist_ok=True)

    seen = {}
    total = 0
    for src in SOURCES:
        p = ROOT / src
        if not p.exists():
            print(f"跳过（不存在）: {src}")
            continue
        for extinf, url, group, name in parse(p):
            base = safe(name)
            n = seen.get(base, 0) + 1
            seen[base] = n
            fname = base if n == 1 else f"{base}-{n}"
            target = outdir / f"{fname}.m3u"
            target.write_text(f"#EXTM3U\n{extinf}\n{url}\n", encoding="utf-8")
            total += 1

    print(f"生成 {total} 个单频道 m3u -> {outdir}")
    print(f"其中重名 {sum(1 for v in seen.values() if v > 1)} 组（已加 -2/-3 后缀）")


if __name__ == "__main__":
    main()
