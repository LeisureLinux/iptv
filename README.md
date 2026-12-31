# IPTV Playlists

面向 **iOS / Android 通用** 的 IPTV 播放列表（M3U）。

全部条目均为 **纯 URL 直连、不依赖自定义请求头** —— iOS 端主流 IPTV 应用普遍不支持自定义 User-Agent，因此本仓库在生成时已剔除所有依赖 UA 的源。

## 订阅地址

```
https://iptv.freelamp.com/all.m3u       全量（中文 + 财经 + 英文新闻）
https://iptv.freelamp.com/china.m3u     中文频道
https://iptv.freelamp.com/news.m3u      外国频道（含各语种）
https://iptv.freelamp.com/english.m3u   国外英语频道（English only）
https://iptv.freelamp.com/ningbo.m3u    宁波市台（电视直播）
https://iptv.freelamp.com/fm.m3u        调频广播（FM）
https://iptv.freelamp.com/yuyao.m3u     余姚（节目点播）
https://iptv.freelamp.com/finance-podcast.m3u  财经播客（路透/WSJ/FT/彭博/经济学人/CNBC/巴伦/哈佛商学院）
```

## 播放器 APK（免费 / 无广告 / 中文界面）

本仓库只提供播放列表，不含播放器。Android TV 上可用的 **免费、无广告、带简体中文界面** 的 M3U 播放器（含 GitHub Releases 最新 APK 下载），见：

👉 **[apks.md](apks.md)** — 4 款推荐：M3UAndroid、LiteTV、极简TV、我的电视

## 包含内容

| 文件 | 条目 | 说明 |
|---|---|---|
| `all.m3u` | 261 | 全量，日常用这一个即可 |
| `china.m3u` | 209 | 央视、卫视、省市台、少儿动画等 |
| `news.m3u` | 52 | 外国频道（含各语种） |
| `english.m3u` | 24 | 国外英语频道（已剔除印地/阿语/西语等非英语台） |
| `ningbo.m3u` | 4 | 宁波电视台 4 路（Cloudflare Worker 实时签名，订阅永不过期） |
| `fm.m3u` | 25 | 调频广播（宁波 4 路经 Worker 实时签名 + 21 城市 FM）|
| `yuyao.m3u` | 20 | 余姚节目点播（mp4，非直播） |
| `finance-podcast.m3u` | 300 | 财经播客音频（路透 / WSJ / FT / Bloomberg / 经济学人 / CNBC / Barron's / 哈佛商学院，25 档各 12 集） |

### 自动刷新

| 列表 | 定时任务 | 说明 |
|---|---|---|
| `finance-podcast.m3u` | GitHub Actions，每天 2 次 | 必须跑在 runner（美国）——Bloomberg/FT/经济学人 在大陆直连超时，runner 直连即可达 |
| `yuyao.m3u` | GitHub Actions，每 2 小时 | 点播有更新时才产生 commit |
| `ningbo.m3u` / `fm.m3u` | **无需刷新** | 已改为 Cloudflare Worker 实时签名，订阅地址永不过期（含宁波 4 个 FM） |
| `all` / `china` / `news` / `english` | 无（手动） | 免费公开源，由 `./scripts/build.sh` 手动重建 |

> **`finance-podcast.m3u` 说明**
>
> - 每集标题带日期前缀，格式为 `节目名: [YYYY-MM-DD] 单集标题`（否则日更节目在播放器里标题全一样）。
> - **网络**：路透 / WSJ / HBS / HBR / CNBC / Barron's 大陆可直连；
>   标 `[需代理]` 的两组——Bloomberg（omny）、FT 与经济学人（acast）——大陆直连超时，需自备代理/VPN。
> - 重新生成：`python3 scripts/finance_podcast.py`（`--limit N` 调每档集数，`--list` 看各档最新日期，`--probe` 逐条探测可播性）。
> - 已剔除停更 feed：Money Talks（正片停 2025-04）与 Checks and Balance（停 2024-11），其内容已并入 The Intelligence。

## 为什么不用 `raw.githubusercontent.com`

**在中国大陆，`raw.githubusercontent.com` 不可直连**（连接超时／被重置）。而且以下地址最终都会 302 跳转到它，因此同样不可用：

- `github.com/<user>/<repo>/raw/...`
- `cdn.jsdelivr.net/gh/<user>/<repo>@<ref>/...`

实测只有 **GitHub Pages（`*.github.io`）** 在国内可直连且带有效 HTTPS 证书，所以本仓库通过 Pages 发布。

> 如果你的环境访问 `github.io` 也有问题，可自建反代，或使用 `Orange Pi + nginx` 之类自托管方案。

## iOS / Android 兼容性

生成时强制保证：

- 首行为 `#EXTM3U`
- 行尾为 **LF**（不使用 CRLF）
- **UTF-8 无 BOM**
- 每条 `#EXTINF` 与 URL 严格配对
- 仅保留 `http://` / `https://`（剔除 rtmp / rtsp / udp / rtp / mms）
- 无 IPv6 字面量 URL（避免仅 IPv4 环境不可用）
- 无超长行

## 本地 VLC 播放方案（iPhone 5 / 荣耀 都已实测）

两个一键脚本，都在 `scripts/`：

| 目标 | 脚本 | 做法 |
|---|---|---|
| iPhone 5（iOS 10.3 / VLC 2.9） | `vlc_sync.sh` | 走 SSH。VLC 2.9 有“播放列表不能切台”的 bug（VideoLAN #22246），所以拆成**一个频道一个 m3u**，并且往它的 Core Data 里写 Show/Album（填满“电视节目/音乐”两个 tab）+ 290 张自制缩略图 |
| Android（荣耀 畅玩 50 / MagicOS 8 / Android 14, VLC 3.7.2） | `vlc_sync_adb.sh` | 走 adb。Android 的 VLC 本来就能在一个播放列表里 ⏮⏭ 切台、也能读 EXTINF 的频道名，所以只需把分类目录 + 单频道 m3u + 「全部频道.m3u」推到 `/sdcard/Documents/IPTV/` |

### 两个平台的关键差异

- **Android 不需要那一套 Show/Album/缩略图敏强**：VLC Android 原生支持 playlist 切台。不过分类目录还是照搬了一份，方便按类翻阅。
- **Android 14 分区存储**：VLC 首次会提示“无法访问您的所有文件”，要 `adb shell appops set org.videolan.vlc MANAGE_EXTERNAL_STORAGE allow`（或手动在设置里给“所有文件访问权限”）。
- **Android 上 m3u 文件图标显示为警告三角形**（VLC 浏览器没给 `.m3u` 映射图标），不影响播放。
- **VLC Android 的「视频」tab 为什么空**：那是**视频文件**（mp4/mkv/ts…）的媒体库，m3u 播放列表不算视频。看频道用「浏览」或「播放列表」。
- **「播放列表」tab 一开始也是空的**：VLC 只把**媒体库文件夹扫到的** m3u 认作播放列表。要先去
  **更多 → 设置 → 媒体库文件夹 → 内部存储 → Documents → 勾选 IPTV**，之后 290 个单频道播放列表
  + 全部频道.m3u + uu-player.m3u 都会列在那里（每条显示「N 条轨道」）。
- **uu-player 的频道列表也一并推了**：`uu-player/assets/leisurelinux.m3u`（67 个台，覆盖 44 地方 + 11 纪录 + 4 宁波 + 4 卫视 + 2 数字 + 2 央视），其中 50 个不在 all.m3u 里，落在 `/sdcard/Documents/IPTV/uu-player.m3u`。
  而 `uu-player/vod-sources.json` 那套「影视采集接口」VLC 用不上——那是需要查 JSON API 的点播功能，只有 UU-Player 自己能做。
- **iPhone 那边 VLC 的偏好**：`network-caching=500`（默认 999）在 App 容器的 `Library/Preferences/org.videolan.vlc-ios.custom.plist` 里；`AutomaticallyPlayNextItem` 默认就是 YES，靠它才能建起整季播放列表、让 ⏮⏭ 能切台。

iPhone 5 上的详细踩坑记录见 `~/codex/fix-my-h3c-laptop/niri/docs/jailbrake-iphone5.md`（§7.6）。

## 更新

```bash
./scripts/build.sh              # 从 ~/iptv-playlists 重新生成三个列表
./scripts/build.sh --check      # 仅校验现有文件格式合规性（不写入）
```

脚本会自动完成：剔除依赖 UA 的条目 → 剔除需代理的条目 → 去重 → 格式化 → 输出报告。

来源目录可用环境变量覆盖：

```bash
SRC_DIR=/path/to/playlists ./scripts/build.sh
```

## 免责声明

- 本仓库**只聚合公开可访问的播放列表**，不提供、不托管、不销售任何频道、内容或订阅。
- 所有流地址均来自公开来源，版权归各自权利人所有。
- 列表中的源**随时可能失效**（免费公开源属正常现象），本仓库不保证长期可用。
- 请自行确认在你的所在地使用这些流是否符合当地法律法规。

Maintained by [FreeLAMP.com](https://freelamp.com) · [LeisureLinux](https://github.com/LeisureLinux)
