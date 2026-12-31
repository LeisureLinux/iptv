#!/usr/bin/env bash
# vlc_sync_adb.sh —— 一键把 iptv 频道推到 Android 手机（VLC for Android）
#
# 与 iPhone 的 vlc_sync.sh 不同，Android 的 VLC 能正常在播放列表里切台、
# 也能正确显示 EXTINF 里的频道名，所以不需要「单频道文件 + Show/Album 数据库」
# 那一套绕路。这里只做两件事：
#   1. 生成分类目录 + 单频道 m3u（跟 iPhone 同款目录结构，方便按类翻阅）
#   2. 另外生成一个「全部频道.m3u」合并播放列表（290 个频道，⏮/⏭ 直接切台）
# 然后 adu push 到 /sdcard/Documents/IPTV/
#
# 用法：  scripts/vlc_sync_adb.sh [设备序列号]
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEV="${1:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
DEST="/sdcard/Documents/IPTV"

say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }

[ -n "$DEV" ] || { echo "没有 adb 设备" >&2; exit 1; }
work="$(mktemp -d /tmp/vlc_adb.XXXXXX)"
trap 'rm -rf "$work"' EXIT

say "设备 $DEV"
adb -s "$DEV" shell 'getprop ro.product.marketname; getprop ro.build.version.release'

say "1/4 生成分类单频道 m3u"
python3 "$ROOT/scripts/gen_vlc_singles.py" "$work/tree" | tail -3

say "2/4 生成合并播放列表 全部频道.m3u"
python3 - "$work/tree" "$work/全部频道.m3u" <<'EOF'
import sys
from pathlib import Path
base, out_path = Path(sys.argv[1]), Path(sys.argv[2])
lines = ['#EXTM3U']
n = 0
def walk(d):
    global n
    for p in sorted(d.iterdir()):
        if p.is_dir():
            walk(p)
        elif p.suffix == '.m3u':
            for l in p.read_text(encoding='utf-8').splitlines():
                if l.strip() and not l.startswith('#EXTM3U'):
                    lines.append(l.strip())
            n += 1
walk(base)
out_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print(f'合并 {n} 个频道')
EOF

say "3/4 推送（先清空旧目录）"
tar czf "$work/iptv.tar.gz" -C "$work/tree" .
adb -s "$DEV" shell "mkdir -p '$DEST' && rm -rf '$DEST'/*"
adb -s "$DEV" push "$work/全部频道.m3u" "$DEST/" >/dev/null
# uu-player 自带的频道列表（assets/leisurelinux.m3u，67 个台，其中 50 个不在 all.m3u 里）
UU="$ROOT/../uu-player/assets/leisurelinux.m3u"
if [ -f "$UU" ]; then
    adb -s "$DEV" push "$UU" "$DEST/uu-player.m3u" >/dev/null
    echo "已附上 uu-player.m3u（$(grep -c '^#EXTINF' "$UU") 个频道）"
fi
adb -s "$DEV" push "$work/iptv.tar.gz" "$DEST/" >/dev/null
adb -s "$DEV" shell "cd '$DEST' && tar xzf iptv.tar.gz && rm iptv.tar.gz"

say "4/4 检查权限与结果"
adb -s "$DEV" shell "
  appops get org.videolan.vlc MANAGE_EXTERNAL_STORAGE 2>/dev/null | head -1
  find '$DEST' -name '*.m3u' | wc -l
  ls '$DEST' | head -20"

cat <<'TIPS'

提示：
  · 若 VLC 提示「无法访问您的所有文件」，执行
        adb shell appops set org.videolan.vlc MANAGE_EXTERNAL_STORAGE allow
  · VLC → 浏览 → 内部存储 → Documents → IPTV，点右上角 ♥ 可加到「收藏」
  · 「全部频道.m3u」是合并列表，播放后底部 ⏮ ⏭ 直接切台
  · 若「播放列表」tab 是空的：VLC → 更多 → 设置 → 媒体库文件夹 →
    内部存储 → Documents → 勾选 IPTV（VLC 只把媒体库扫到的 m3u 当播放列表）
  · 「视频」tab 空着是正常的：那是视频文件（mp4/mkv）的媒体库，m3u 不算视频
TIPS
