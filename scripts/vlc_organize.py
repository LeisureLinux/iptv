#!/usr/bin/env python3
"""把 iOS VLC 2.9 的媒体库整理成三层视图（直接改它的 Core Data sqlite）。

VLC 2.9 的三个 tab 分别对应三类 Core Data 实体（源码 VLCLibraryViewController.m）：

    「所有文件」 VLCLibraryModeAllFiles  →  Show + Label + （既非 show 也非 album 的文件）
    「音乐」     VLCLibraryModeAllAlbums  →  Album（要求 album.tracks.count > 1）
    「电视节目」 VLCLibraryModeAllSeries  →  Show（要求 show.episodes.count > 1）

注意 VLC 的 Show 在「所有文件」里也会被列出来，所以不能既建 Show 又给同一批文件
打 Label（否则 29 行重复）。本脚本的分配：

    电视类（13 个）→ MLShow + MLShowEpisode，不打 label（「所有文件」里显示为「N 集」）
    FM 类（3 个）  → MLLabel 文件夹 + MLAlbum + MLAlbumTrack（「所有文件」里是文件夹，「音乐」里是专辑）

标签/节目/专辑名字都用倒序编号（16 宁波台 … 01 其他），因为 VLC 列表是按名字降序排的。

用法：
    python3 scripts/vlc_organize.py ml.sqlite
"""
import sqlite3
import sys
from pathlib import Path

# 期望的显示顺序（从上到下）；VLC 按名字降序，所以编号倒着给
# 顺序即「所有文件」里的显示顺序：VLC 把 Album 排在 Show 前面，
# 所以 FM 的三个专辑放最前面，接下来的 Show 顺序不受影响。
ORDER = [
    "FM 宁波", "FM 中国", "FM 海外",
    "宁波台", "中央台", "省级卫视", "省级地面", "地级台", "县级台", "港澳台",
    "国外财经", "国外新闻", "影视剧场", "动画少儿", "春晚", "其他",
]
FM_CATEGORIES = {"FM 宁波", "FM 中国", "FM 海外"}

Z_ENT_ALBUM = 1
Z_ENT_ALBUMTRACK = 2
Z_ENT_LABEL = 4
Z_ENT_SHOW = 5
Z_ENT_EPISODE = 6


def category_of(path: str) -> str:
    parts = [p for p in path.strip("/").split("/") if p]
    if len(parts) == 1:
        return "其他"
    if parts[0] == "FM 广播":
        return "FM " + parts[1].replace("FM", "").strip()
    return parts[0].split(" ", 1)[1] if " " in parts[0] else parts[0]


def display_names():
    n = len(ORDER)
    return {cat: f"{n - i:02d} {cat}" for i, cat in enumerate(ORDER)}


def main():
    db_path = Path(sys.argv[1] if len(sys.argv) > 1 else "ml.sqlite")
    db = sqlite3.connect(db_path)
    cur = db.cursor()

    names = display_names()

    # ---- 清空旧数据（幂等） ----
    cur.execute("update ZFILE set ZSHOWEPISODE=null, ZSEASONNUMBER=null, ZEPISODENUMBER=null,"
                " ZALBUMTRACK=null, ZALBUMTRACKNUMBER=null, ZALBUM=null, ZARTIST=null")
    for t in ("Z_3LABELS", "ZLABEL", "ZSHOWEPISODE", "ZSHOW", "ZALBUMTRACK", "ZALBUM"):
        cur.execute(f"delete from {t}")
    # 直播频道没有「未看」概念，清掉未读标记（否则列表显示 "4 集，4 未看"）
    cur.execute("update ZFILE set ZUNREAD=0")

    cur.execute("select Z_PK, ZPATH from ZFILE")
    groups = {}
    for pk, path in cur.fetchall():
        groups.setdefault(category_of(path), []).append((pk, path))

    unknown = set(groups) - set(ORDER)
    if unknown:
        print("警告：未分类目录 ->", sorted(unknown))

    def next_pk(ent):
        cur.execute("select Z_MAX from Z_PRIMARYKEY where Z_ENT=?", (ent,))
        r = cur.fetchone()
        return (r[0] if r else 0) + 1

    pk_label = next_pk(Z_ENT_LABEL)
    pk_show = next_pk(Z_ENT_SHOW)
    pk_ep = next_pk(Z_ENT_EPISODE)
    pk_album = next_pk(Z_ENT_ALBUM)
    pk_track = next_pk(Z_ENT_ALBUMTRACK)

    stats = []
    for cat in ORDER:
        items = sorted(groups.get(cat, []), key=lambda x: Path(x[1]).stem)
        if not items:
            continue
        label_name = names[cat]

        if cat in FM_CATEGORIES:
            # 只建专辑（「音乐」里），不建 Label：VLC 的「所有文件」会把 Album 也列出来，
            # 再建 Label 就重复两行了；album track 不会被平铺显示（tracks.count >= 2）。
            cur.execute("insert into ZALBUM (Z_PK, Z_ENT, Z_OPT, ZNAME) values (?,?,?,?)",
                        (pk_album, Z_ENT_ALBUM, 1, label_name))
            for i, (fpk, path) in enumerate(items, start=1):
                title = Path(path).stem
                cur.execute("insert into ZALBUMTRACK "
                            "(Z_PK, Z_ENT, Z_OPT, ZTRACKNUMBER, ZUNREAD, ZALBUM, ZARTIST, ZTITLE)"
                            " values (?,?,?,?,?,?,?,?)",
                            (pk_track, Z_ENT_ALBUMTRACK, 1, i, 0, pk_album, "FM 广播", title))
                cur.execute("update ZFILE set ZALBUMTRACK=?, ZALBUMTRACKNUMBER=?, ZALBUM=?, ZARTIST=? where Z_PK=?",
                            (pk_track, i, label_name, "FM 广播", fpk))
                pk_track += 1
            pk_album += 1
            stats.append((cat, label_name, "FM 文件夹+专辑", len(items)))
        else:
            # 电视节目（Show + 每频道一个 episode）
            if len(items) < 2:
                continue
            cur.execute("insert into ZSHOW (Z_PK, Z_ENT, Z_OPT, ZNAME) values (?,?,?,?)",
                        (pk_show, Z_ENT_SHOW, 1, label_name))
            for i, (fpk, path) in enumerate(items, start=1):
                cur.execute("insert into ZSHOWEPISODE "
                            "(Z_PK, Z_ENT, Z_OPT, ZEPISODENUMBER, ZSEASONNUMBER, ZSHOULDBEDISPLAYED,"
                            " ZUNREAD, ZSHOW, ZNAME) values (?,?,?,?,?,?,?,?,?)",
                            (pk_ep, Z_ENT_EPISODE, 1, i, 1, 1, 0, pk_show, Path(path).stem))
                cur.execute("update ZFILE set ZSHOWEPISODE=?, ZSEASONNUMBER=1, ZEPISODENUMBER=? where Z_PK=?",
                            (pk_ep, i, fpk))
                pk_ep += 1
            pk_show += 1
            stats.append((cat, label_name, "电视节目 Show", len(items)))

    for ent, val in ((Z_ENT_LABEL, pk_label - 1), (Z_ENT_SHOW, pk_show - 1),
                     (Z_ENT_EPISODE, pk_ep - 1), (Z_ENT_ALBUM, pk_album - 1),
                     (Z_ENT_ALBUMTRACK, pk_track - 1)):
        cur.execute("update Z_PRIMARYKEY set Z_MAX=? where Z_ENT=?", (val, ent))

    db.commit()
    for cat, nm, kind, n in stats:
        print(f"  {nm:14s} {kind:16s} {n:3d}")
    print(f"文件总数 {sum(len(v) for v in groups.values())}，类别 {len(stats)}")
    db.close()


if __name__ == "__main__":
    main()
