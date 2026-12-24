from collections import defaultdict
from itertools import count
from math import floor

from storage import check


def spiral():
    yield 0, 0
    for radius in count(1):
        for i in range(-radius, radius):
            yield radius, i + 1
            yield -i - 1, radius
            yield -radius, -i - 1
            yield i + 1, -radius


def group(db, s, title):
    check(title.strip() and len(title) <= 80, "Введите название группы до 80 символов")
    title = title.strip()
    rows = db.execute("SELECT * FROM groups WHERE space_id=%s", (s,)).fetchall()
    for row in rows:
        if row["title"].casefold() == title.casefold():
            return row
    used = {(g["x"], g["y"]) for g in rows}
    x, y = next(
        (x * 1350, y * 1070) for x, y in spiral() if (x * 1350, y * 1070) not in used
    )
    return db.execute(
        "INSERT INTO groups(space_id,title,x,y) VALUES(%s,%s,%s,%s) RETURNING *",
        (s, title, x, y),
    ).fetchone()


def place(db, s, item, g, manual=False):
    old = db.execute(
        "SELECT * FROM placements WHERE item_id=%s AND is_primary", (item,)
    ).fetchone()
    if old and (old["manual"] or old["pinned"]) and not manual:
        return
    if old and old["group_id"] == g["id"]:
        if manual:
            db.execute(
                "UPDATE placements SET manual=true WHERE item_id=%s AND is_primary",
                (item,),
            )
        return
    cells = defaultdict(list)
    loaded = -1
    for block_x, block_y in spiral():
        radius = max(abs(block_x), abs(block_y))
        if radius > loaded:
            loaded = 1 if loaded < 0 else 2 * loaded + 1
            occupied = db.execute(
                """SELECT x,y FROM placements WHERE space_id=%s AND is_primary AND item_id<>%s
              AND x BETWEEN %s AND %s AND y BETWEEN %s AND %s""",
                (
                    s,
                    item,
                    g["x"] - 1350 * loaded - 272,
                    g["x"] + 1350 * loaded + 1124,
                    g["y"] - 1070 * loaded - 276,
                    g["y"] + 1070 * loaded + 852,
                ),
            ).fetchall()
            cells.clear()
            for pos in occupied:
                cells[floor(pos["x"] / 272), floor(pos["y"] / 276)].append(pos)
        for i in range(12):
            x = g["x"] + 1350 * block_x + 284 * (i % 4)
            y = g["y"] + 1070 * block_y + 288 * (i // 4)
            cx, cy = floor(x / 272), floor(y / 276)
            nearby = (
                p
                for a in range(cx - 1, cx + 2)
                for b in range(cy - 1, cy + 2)
                for p in cells.get((a, b), ())
            )
            if all(abs(p["x"] - x) >= 272 or abs(p["y"] - y) >= 276 for p in nearby):
                if old and old["pinned"]:
                    x, y = old["x"], old["y"]
                db.execute(
                    "DELETE FROM placements WHERE item_id=%s AND (is_primary OR group_id=%s)",
                    (item, g["id"]),
                )
                db.execute(
                    """INSERT INTO placements(space_id,item_id,group_id,x,y,manual,version,pinned)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        s,
                        item,
                        g["id"],
                        x,
                        y,
                        manual,
                        old["version"] + 1 if old else 1,
                        bool(old and old["pinned"]),
                    ),
                )
                return


def related(db, s, item, g, manual):
    db.execute(
        """INSERT INTO placements(space_id,item_id,group_id,x,y,is_primary,manual)
       SELECT %s,%s,id,x,y,false,%s FROM groups WHERE id=%s AND space_id=%s
       ON CONFLICT(item_id,group_id) DO NOTHING""",
        (s, item, manual, g, s),
    )
