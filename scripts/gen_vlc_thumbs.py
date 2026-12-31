#!/usr/bin/env python3
"""为 iOS VLC 2.9 的媒体库生成频道缩略图（文件名必须是 <ZTHUMBNAILNAME>.png）。

VLC 的「所有文件」列表里每一行显示该文件的缩略图；若没有缩略图就回退到默认
的灰色播放图标。文件夹（MLLabel）的图标是**由它下面 3 个文件的缩略图自动拼贴**
出来的（VLCThumbnailsCache -clusterThumbFromFiles:andNumber:blur:），
所以给每个频道生成一张自制缩略图，文件夹图标也就自动变好看了。

用法：
    # 先从手机上拉数据库拿 UUID 映射
    scp iphone5-jailbreak:"<APPGROUP>/MediaLibrary.sqlite" ml.sqlite
    python3 scripts/gen_vlc_thumbs.py ml.sqlite <输出目录>

输出：<输出目录>/<UUID>.png —— 480x270（iPhone 5 @2x，16:9）
"""
import re
import sqlite3
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_BOLD = "/home/axu/.fonts/NotoSansCJKsc-Bold.otf"
FONT_REG = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"

W, H = 480, 270

# 每个类别一个主色（与 gen_vlc_singles.py 的目录名对应）
CATEGORY_COLORS = {
    "宁波台": (0x1f, 0x6f, 0xb2),
    "中央台": (0xb0, 0x2a, 0x2a),
    "省级卫视": (0xc0, 0x5a, 0x18),
    "省级地面": (0xa8, 0x76, 0x10),
    "地级台": (0x4a, 0x6f, 0x2a),
    "县级台": (0x5c, 0x7d, 0x1f),
    "港澳台": (0x7a, 0x3f, 0x9c),
    "国外财经": (0x0f, 0x6b, 0x63),
    "国外新闻": (0x1d, 0x4e, 0x8c),
    "影视剧场": (0x8c, 0x2f, 0x4a),
    "动画少儿": (0xb3, 0x4a, 0x8c),
    "春晚": (0xb0, 0x1f, 0x2f),
    "FM 宁波": (0x2a, 0x6f, 0x4f),
    "FM 中国": (0x37, 0x62, 0x7a),
    "FM 海外": (0x4a, 0x5a, 0x8c),
    "其他": (0x44, 0x4a, 0x52),
}

DEFAULT = (0x33, 0x38, 0x3f)


def cat_of(path: str) -> str:
    parts = [p for p in path.strip("/").split("/") if p]
    if not parts:
        return "其他"
    if parts[0] == "FM 广播":
        return "FM " + parts[1].replace("FM", "").strip()
    return parts[0].split(" ", 1)[1] if " " in parts[0] else parts[0]


def _tokens(text: str):
    """切成「不可拆单元」：中文逐字，英文/数字按词（含尾部空格）"""
    out, buf = [], ""
    for ch in text:
        if ord(ch) < 0x2E80 and not ch.isspace():
            buf += ch
        elif ch.isspace():
            if buf:
                out.append(buf)
                buf = ""
            out.append(" ")
        else:
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
    if buf:
        out.append(buf)
    return out


def wrap(draw, text, font, max_width):
    """中文逐字、英文逐词折行"""
    lines, cur = [], ""
    for tok in _tokens(text):
        if tok == " " and not cur:
            continue
        if draw.textlength(cur + tok, font=font) <= max_width:
            cur += tok
            continue
        if tok == " ":
            lines.append(cur.rstrip())
            cur = ""
            continue
        if cur:
            lines.append(cur.rstrip())
            cur = ""
        # 单个 token 本身就超宽（长英文单词）→ 拆开
        if draw.textlength(tok, font=font) > max_width:
            part = ""
            for ch in tok:
                if draw.textlength(part + ch, font=font) > max_width and part:
                    lines.append(part)
                    part = ch
                else:
                    part += ch
            cur = part
        else:
            cur = tok
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [text]


def best_fit(draw, text, box_w, box_h, font_path, start=64, min_size=22, max_lines=3):
    """从大到小试字号，找到能塞进 box 的最大字号，返回 (font, lines)"""
    size = start
    while size >= min_size:
        font = ImageFont.truetype(font_path, size)
        lines = wrap(draw, text, font, box_w)
        if len(lines) <= max_lines and lines[0] != "":
            line_h = size * 1.25
            if line_h * len(lines) <= box_h:
                return font, lines
        size -= 3
    font = ImageFont.truetype(font_path, min_size)
    return font, wrap(draw, text, font, box_w)[:max_lines]


def monogram(title: str) -> str:
    """取一个「徽标」：中文取首字，拉丁取有意义的缩写（CCTV-13→13、Sky News HD→SN）"""
    t = title.strip()
    if not t:
        return "?"
    if ord(t[0]) >= 0x2E80:
        return t[0]
    m = re.match(r"^(\d{4})\D", t)          # 1987年春晚 → 87
    if m:
        return m.group(1)[-2:]
    words = [w for w in re.split(r"[\s\-_/]+", t) if w]
    # 带纯数字后缀的（CCTV-13 / QTV-1）→ 用数字，辨识度最高
    for w in words[1:]:
        if w.isdigit() and len(w) <= 3:
            return w
    if len(words) >= 2:
        return (words[0][:1] + words[1][:1]).upper()
    return words[0][:3].upper()


def make_tile(title: str, category: str, is_fm: bool, out: Path):
    base = CATEGORY_COLORS.get(category, DEFAULT)
    # 竖向渐变背景（上亮下暗，方便 VLC 叠加的白色标题文字）
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        k = 0.62 - 0.40 * t
        d.line([(0, y), (W, y)], fill=tuple(int(c * k) for c in base))

    # 左侧类别色竖条
    d.rectangle([0, 0, 10, H], fill=base)

    # 中央徽标（VLC 拼贴文件夹图标时只取中间 160px，所以徽标必须在正中）
    mono = monogram(title)
    size = {1: 150, 2: 100, 3: 80}.get(len(mono), 64)
    mfont = ImageFont.truetype(FONT_BOLD, size)
    mw = d.textlength(mono, font=mfont)
    bbox = mfont.getbbox(mono)
    mh = bbox[3] - bbox[1]
    mx = (W - mw) / 2
    my = (H - mh) / 2 - bbox[1] - 8
    # 半透明徽标（肉眼可见但不抢 VLC 叠加的标题文字）
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.text((mx, my), mono, font=mfont, fill=(255, 255, 255, 92))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)

    img.save(out, format="PNG", optimize=True)


def main():
    db_path = Path(sys.argv[1])
    outdir = Path(sys.argv[2])
    outdir.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(db_path)
    cur = db.cursor()
    cur.execute("select ZTHUMBNAILNAME, ZPATH, ZTITLE from ZFILE")
    rows = cur.fetchall()
    db.close()

    n = 0
    skipped = 0
    for uuid, path, title in rows:
        if not uuid:
            skipped += 1
            continue
        category = cat_of(path)
        # 频道名用磁盘文件名（中文名），比 ZTITLE 更准
        name = Path(path).stem
        is_fm = category.startswith("FM")
        make_tile(name, category, is_fm, outdir / f"{uuid}.png")
        n += 1

    print(f"生成 {n} 张缩略图 -> {outdir}（跳过 {skipped} 个无 UUID 的）")


if __name__ == "__main__":
    main()
