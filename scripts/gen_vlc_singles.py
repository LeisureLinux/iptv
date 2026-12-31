#!/usr/bin/env python3
"""把 all.m3u + ningbo.m3u + fm.m3u 拆成「一个频道一个 .m3u 文件」，并按类别放进子目录。

用途：iOS 版 VLC 2.9 不能在播放列表里切台（VideoLAN #22246），
但媒体库里的单个文件可以直接点开播放。文件名 = 频道名，
目录 = 频道类别，配合 VLC 的下拉搜索框就能按名字找到台。

用法：
    python3 scripts/gen_vlc_singles.py [输出目录]
默认输出到 ./vlc-singles/

分类原则：按「频道实际归属」分类，而不是照抄源里的 group-title
（源分组很乱：4K 组里混着卫视、iptv-org 组是英文、☘️XX频道 里
既有省台地面频道也有市台县台）。规则见 classify()。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TV_SOURCES = ["all.m3u", "ningbo.m3u"]
FM_SOURCES = ["fm.m3u"]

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


# ---------------------------------------------------------------- 分类规则
# 顺序敏感：从上往下第一条命中即定类。
TV_RULES = [
    # --- 宁波台（ningbo.m3u 单独归类，见 emit 的 source 判断） ---
    # --- 港澳台（源分组明确） ---
    (r"港澳台|港澳代理", "07 港澳台", "group"),

    # --- 中央台：CCTV / CGTN / 央视系 ---
    (r"^(CCTV|CGTN|央视频道)|中国交通$|直播中国$", "02 中央台", "name"),

    # --- 省级卫视：带「卫视」的，以及省级国际频道 ---
    (r"卫视|^湖南\s*TV$|^Hunan TV$|^Hebei TV$|浙江国际|Zhejiang International|Dragon TV International|康巴|^Kangba",
     "03 省级卫视", "name"),

    # --- 省级地面频道（省台的非卫星频道） ---
    (r"^(河北公共|河北农民|河北影视|河北经济|河北都市|河北4K)$", "04 省级地面", "name"),
    (r"^(浙江教科|浙江民生|浙江经济|之江纪录)$", "04 省级地面", "name"),
    (r"^辽宁(体育|公共|北方|影视|生活|都市|青少)$", "04 省级地面", "name"),
    (r"^宁夏(公共|文旅|经济)$", "04 省级地面", "name"),
    (r"^海南(公共|少儿|文旅|新闻|自贸)$", "04 省级地面", "name"),
    (r"^Xinjiang TV|新疆", "04 省级地面", "name"),

    # --- 县级台（县/区级） ---
    (r"^(乐至综合|旺苍新闻综合|昌黎综合|江夏新闻综合)$", "06 县级台", "name"),

    # --- 地级台（市台，含省会城市台） ---
    (r"^(苏州|哈尔滨|河源|广州|邢台|邯郸|广安|七台河|兰州|赤峰|楚雄|白城|四平|潮州)", "05 地级台", "name"),
    (r"^(QTV-\d|Baicheng|Chaozhou|Guangzhou TV|Siping TV|Chifeng|Chuxiong|Lanzhou)", "05 地级台", "name"),
    (r"^(南国都市|四川科教|新纪实|1905电影网)", "05 地级台", "name"),

    # --- 国外财经 ---
    (r"^财经\s*·|Bloomberg|CNBC|^Business$|Yahoo! Finance|Reuters TV|BFM Business|Zee Business|Al Arabiya Business|Atameken|News Capital Market|Pro Business",
     "08 国外财经", "name"),

    # --- 国外新闻（国际新闻台 / 英文新闻；源分组「国际频道」也归这里） ---
    (r"国际频道", "09 国外新闻", "group"),
    (r"^(新闻\s*·\s*(国际|美国)|英文新闻)|^(News|Sky News|Arirang|DW |France 24|CNA|WION|CBC|ABC News|NBC News|Newsmax|Fox News|GB News|SABC|NDTV|Republic|RT |Wild Earth|Trace Sports)",
     "09 国外新闻", "name"),
    (r"(?i)^(Sky News|Arirang|NBC News|Newsmax|Fox News|GB News|WION|NDTV|Republic|Al Jazeera|WionNews)", "09 国外新闻", "name"),

    # --- 影视剧场 ---
    (r"电视剧频道|虎牙影视|^Movies$", "10 影视剧场", "group"),

    # --- 动画少儿 ---
    (r"动画频道|^Kids|少儿", "11 动画少儿", "group"),

    # --- 春晚 ---
    (r"春晚", "12 春晚", "group"),

    # --- 其它 ---
    (r".", "99 其他", "name"),
]

FM_RULES = [
    (r"^宁波\s*·\s*FM", "FM 广播/宁波FM", "group"),
    (r"^中国\s*·\s*FM", "FM 广播/中国FM", "group"),
    (r"^(美国|加拿大|澳大利亚|英国|日本|新加坡)\s*·\s*FM", "FM 广播/海外FM", "group"),
    (r".", "FM 广播/其它FM", "group"),
]


def classify(group: str, name: str, rules):
    for pattern, category, where in rules:
        target = group if where == "group" else name
        if re.search(pattern, target):
            return category
    return "99 其他"


def safe(name: str) -> str:
    name = BAD_CHARS.sub("_", name).strip()
    return name[:80] or "unnamed"


def main():
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "vlc-singles"
    outdir.mkdir(parents=True, exist_ok=True)

    seen = {}
    stats = {}

    def emit(src_name, rules):
        for extinf, url, group, name in parse(ROOT / src_name):
            category = classify(group, name, rules)
            if src_name == "ningbo.m3u":
                category = "01 宁波台"
            base = safe(name)
            n = seen.get(base, 0) + 1
            seen[base] = n
            fname = base if n == 1 else f"{base}-{n}"
            d = outdir / category
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{fname}.m3u").write_text(f"#EXTM3U\n{extinf}\n{url}\n", encoding="utf-8")
            stats[category] = stats.get(category, 0) + 1

    for s in TV_SOURCES:
        if (ROOT / s).exists():
            emit(s, TV_RULES)
    for s in FM_SOURCES:
        if (ROOT / s).exists():
            emit(s, FM_RULES)

    total = sum(stats.values())
    print(f"生成 {total} 个单频道 m3u -> {outdir}")
    for cat in sorted(stats):
        print(f"  {cat:20s} {stats[cat]:3d}")
    print(f"重名 {sum(1 for v in seen.values() if v > 1)} 组（已加 -2/-3 后缀）")


if __name__ == "__main__":
    main()
