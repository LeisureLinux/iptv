#!/usr/bin/env bash
# vlc_sync.sh —— 一键把 iptv 频道同步进 iPhone 5 的 VLC 媒体库
#
# 做四件事（全程走 SSH，不需要 USB）：
#   1. 本地生成「单频道 m3u + 分类目录」→ 推送到 VLC 的 Documents
#   2. 重启 VLC 让它重新扫描媒体库
#   3. 拉回 MediaLibrary.sqlite，写 Show/Album（电视节目 & 音乐两个 tab）+ 生成缩略图
#   4. 把数据库和缩略图写回，重启 VLC
#
# 用法：  scripts/vlc_sync.sh
# 环境变量： HOST（默认 iphone5-jailbreak）
#
set -euo pipefail

HOST=${HOST:-iphone5-jailbreak}
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUNDLE_ID="org.videolan.vlc-ios.custom"
GROUP_ID="group.org.videolan.vlc-ios"

WORK="$(mktemp -d /tmp/vlc_sync.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }

# ssh 重试：老 iPhone 的 Wi-Fi 会随时睡，第一次常失败
rsh() {
    local i
    for i in 1 2 3 4 5 6; do
        if ssh -o ConnectTimeout=10 "$HOST" "$@"; then return 0; fi
        sleep 3
    done
    echo "SSH 失败：$*" >&2
    return 1
}

say "探测设备上的容器路径"
APP_DIR=$(rsh 'grep -l "org.videolan.vlc-ios.custom" /var/mobile/Containers/Data/Application/*/.com.apple.mobile_container_manager.metadata.plist 2>/dev/null | head -1 | xargs dirname' | tail -1)
GROUP_DIR=$(rsh "grep -l \"$GROUP_ID\" /var/mobile/Containers/Shared/AppGroup/*/.com.apple.mobile_container_manager.metadata.plist 2>/dev/null | head -1 | xargs dirname" | tail -1)
DOCS="$APP_DIR/Documents"
THUMBS="$GROUP_DIR/Thumbnails"
DB="$GROUP_DIR/MediaLibrary.sqlite"
[ -n "$APP_DIR" ] && [ -n "$GROUP_DIR" ] || { echo "找不到 VLC 容器，退出" >&2; exit 1; }
echo "  Documents : $DOCS"
echo "  MediaLibrary: $DB"

say "1/6 本地生成单频道 m3u + 分类目录（gen_vlc_singles.py）"
python3 "$ROOT/scripts/gen_vlc_singles.py" "$WORK/singles" | tail -5
tar czf "$WORK/singles.tar.gz" -C "$WORK/singles" .

say "2/6 推送 m3u 到设备并清空旧文件"
scp -q "$WORK/singles.tar.gz" "$HOST:/var/tmp/singles.tar.gz"
rsh "kill -9 \$(ps aux | grep 'VLC for iOS' | grep -v grep | tr -s ' ' | cut -d' ' -f2) 2>/dev/null
     rm -rf '$DOCS'/* && tar xzf /var/tmp/singles.tar.gz -C '$DOCS' && chown -R mobile:mobile '$DOCS'
     find '$DOCS' -name '*.m3u' | wc -l"

say "3/6 启动 VLC 重新扫描媒体库（约 15s）"
rsh "uiopen --bundleid $BUNDLE_ID >/dev/null 2>&1; sleep 15
     ps aux | grep -c '[V]LC for iOS'"

say "4/6 关掉 VLC，拉回刚扫出来的媒体库数据库"
rsh "kill -9 \$(ps aux | grep 'VLC for iOS' | grep -v grep | tr -s ' ' | cut -d' ' -f2) 2>/dev/null; sleep 2
     cp '$DB' /var/tmp/ml.sqlite; chown mobile:mobile /var/tmp/ml.sqlite"
scp -q "$HOST:/var/tmp/ml.sqlite" "$WORK/MediaLibrary.sqlite"

say "5/6 写入电视节目/音乐 + 生成缩略图"
python3 "$ROOT/scripts/vlc_organize.py" "$WORK/MediaLibrary.sqlite" | tail -6
python3 "$ROOT/scripts/gen_vlc_thumbs.py" "$WORK/MediaLibrary.sqlite" "$WORK/thumbs" | tail -2
tar czf "$WORK/thumbs.tar.gz" -C "$WORK/thumbs" .

say "6/6 写回数据库 + 缩略图并重启 VLC"
scp -q "$WORK/MediaLibrary.sqlite" "$HOST:/var/tmp/ml_new.sqlite"
scp -q "$WORK/thumbs.tar.gz" "$HOST:/var/tmp/thumbs.tar.gz"
rsh "G='$GROUP_DIR'; T='$THUMBS'
     rm -f \"\$G\"/MediaLibrary.sqlite-*
     cp /var/tmp/ml_new.sqlite \"\$G/MediaLibrary.sqlite\"
     mkdir -p \"\$T\" && rm -f \"\$T\"/* && tar xzf /var/tmp/thumbs.tar.gz -C \"\$T\"
     chown -R mobile:mobile \"\$G\"
     rm -f /var/tmp/ml.sqlite /var/tmp/ml_new.sqlite /var/tmp/singles.tar.gz /var/tmp/thumbs.tar.gz
     uiopen --bundleid $BUNDLE_ID >/dev/null 2>&1; sleep 3
     echo -n '缩略图: '; ls \"\$T\" | wc -l"

say "完成。请在手机上打开 VLC 检查「所有文件 / 电视节目 / 音乐」三个 tab。"
