#!/usr/bin/env python3
"""给 iOS VLC 2.9 的媒体库数据库写入「虚拟文件夹」（MLLabel）标签。

背景：VLC 2.9 iOS 的「所有文件」视图是**平铺**列表，不显示磁盘子目录；
它的「文件夹」是 Core Data 里的 MLLabel 记录（ZLABEL + Z_3LABELS 关联表）。

另外：VLC 显示文件夹时是**按名字降序**排的（实测），所以标签名用倒序编号
（16 宁波台 … 01 其他），这样界面上从上到下才是 01→16 的顺序。

用法：
    # 先停掉 VLC，把数据库拉下来
    scp iphone5-jailbreak:"$APPGROUP/MediaLibrary.sqlite" ml.sqlite
    python3 scripts/vlc_labels.py ml.sqlite
    # 再写回去并重启 VLC
"""
import sqlite3
import sys
from pathlib import Path

# 期望的显示顺序（从上到下）
ORDER = [
    "宁波台", "中央台", "省级卫视", "省级地面", "地级台", "县级台", "港澳台",
    "国外财经", "国外新闻", "影视剧场", "动画少儿", "春晚",
    "FM 宁波", "FM 中国", "FM 海外", "其他",
]


def label_for(path: str) -> str:
    parts = [p for p in path.strip("/").split("/") if p]
    if len(parts) == 1:
        return "其他"
    if parts[0] == "FM 广播":
        return "FM " + parts[1].replace("FM", "").strip()
    # 磁盘目录名带序号前缀（"01 宁波台"），去掉前缀
    return parts[0].split(" ", 1)[1] if " " in parts[0] else parts[0]


def main():
    db_path = Path(sys.argv[1] if len(sys.argv) > 1 else "ml.sqlite")
    db = sqlite3.connect(db_path)
    cur = db.cursor()

    cur.execute("select Z_PK, ZPATH from ZFILE")
    files = cur.fetchall()
    mapping = {}
    for pk, path in files:
        mapping.setdefault(label_for(path), []).append(pk)

    unknown = set(mapping) - set(ORDER)
    if unknown:
        print("警告：出现未分类的目录 ->", sorted(unknown))
        mapping["其他"] = mapping.get("其他", []) + sum(
            (mapping.pop(k) for k in list(unknown)), [])

    n = len(ORDER)
    name_map = {cat: f"{n - i:02d} {cat}" for i, cat in enumerate(ORDER)}

    cur.execute("delete from Z_3LABELS")
    cur.execute("delete from ZLABEL")
    label_pk = {}
    for i, cat in enumerate(ORDER, start=1):
        cur.execute("insert into ZLABEL (Z_PK, Z_ENT, Z_OPT, ZNAME) values (?,?,?,?)",
                    (i, 4, 1, name_map[cat]))
        label_pk[cat] = i

    for cat, pks in mapping.items():
        lp = label_pk[cat]
        for fpk in pks:
            cur.execute("insert into Z_3LABELS (Z_3FILES, Z_4LABELS) values (?,?)", (fpk, lp))

    cur.execute("update Z_PRIMARYKEY set Z_MAX=? where Z_ENT=4", (len(ORDER),))
    db.commit()

    for cat in ORDER:
        print(f"  {name_map[cat]:16s} {len(mapping.get(cat, [])):3d} 个")
    print(f"共 {len(files)} 个文件、{len(ORDER)} 个文件夹")
    db.close()


if __name__ == "__main__":
    main()
