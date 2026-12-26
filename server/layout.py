import json
from collections import defaultdict
from math import ceil, floor, sqrt

from fastapi import APIRouter
from psycopg.types.json import Jsonb
from pydantic import BaseModel
from storage import check, digest, transaction

router = APIRouter()
W, H, DX, DY, GAP, LABEL = 256, 260, 276, 280, 64, 62


def boxes(db, s, skip=None):
    return {
        r["group_id"]: (r["l"], r["t"], r["r"], r["b"])
        for r in db.execute(
            """SELECT group_id,min(x) l,min(y) t,max(x)+256 r,max(y)+260 b
        FROM placements WHERE space_id=%s AND is_primary AND item_id IS DISTINCT FROM %s GROUP BY group_id""",
            (s, skip),
        )
    }


def apart(a, b):
    return (
        a[2] + GAP <= b[0]
        or b[2] + GAP <= a[0]
        or a[3] + GAP + LABEL <= b[1]
        or b[3] + GAP + LABEL <= a[1]
    )


def origin(taken, w=W, h=H):
    if not taken:
        return 0, 0
    left = min(b[0] for b in taken)
    top = min(b[1] for b in taken)
    right = max(b[2] for b in taken)
    bottom = max(b[3] for b in taken)
    opts = {(right + GAP, top), (left, bottom + GAP + LABEL)}
    for l, t, r, b in taken:
        opts.update([(r + GAP, t), (l, b + GAP + LABEL)])

    def cost(pt):
        x, y = pt
        width = max(right, x + w) - left
        height = max(bottom, y + h) - top
        return (max(width / 1.85, height), width * height, y, x)

    return next(
        (x, y)
        for x, y in sorted(opts, key=cost)
        if all(apart((x, y, x + w, y + h), b) for b in taken)
    )


def group(db, s, title):
    check(title.strip() and len(title) <= 80, "Введите название группы до 80 символов")
    title = title.strip()
    row = db.execute(
        "SELECT * FROM groups WHERE space_id=%s AND lower(title)=lower(%s)", (s, title)
    ).fetchone()
    if row:
        return row
    x, y = origin(list(boxes(db, s).values()))
    return db.execute(
        "INSERT INTO groups(space_id,title,x,y) VALUES(%s,%s,%s,%s) RETURNING *",
        (s, title, x, y),
    ).fetchone()


def place(db, s, item, g, manual=False):
    old = db.execute(
        "SELECT * FROM placements WHERE item_id=%s AND is_primary", (item,)
    ).fetchone()
    if (
        old
        and not manual
        and (
            old["manual"]
            or old["pinned"]
            or db.execute(
                "SELECT pinned FROM groups WHERE id=%s AND space_id=%s",
                (old["group_id"], s),
            ).fetchone()["pinned"]
        )
    ):
        return
    if old and old["group_id"] == g["id"]:
        if manual:
            db.execute(
                "UPDATE placements SET manual=true WHERE item_id=%s AND is_primary",
                (item,),
            )
        return
    if old and old["pinned"]:
        x, y = old["x"], old["y"]
    else:
        rects = boxes(db, s, item)
        mine = rects.pop(g["id"], None)
        if mine is None:
            x, y = origin(list(rects.values()))
            db.execute("UPDATE groups SET x=%s,y=%s WHERE id=%s", (x, y, g["id"]))
        else:
            x, y = free_cell(db, s, item, g, mine, list(rects.values()))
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


def free_cell(db, s, item, g, box, others):
    l, t, r, b = box
    cols = max(1, round((r - l - W) / DX) + 1)
    rows = max(1, round((b - t - H) / DY) + 1)
    # Try the interior and all four edges. Query only the area being filled.
    cells = defaultdict(list)
    for p in db.execute(
        """SELECT x,y FROM placements WHERE space_id=%s AND is_primary AND item_id<>%s
      AND x BETWEEN %s AND %s AND y BETWEEN %s AND %s""",
        (s, item, l - 2 * DX, r + 2 * DX, t - 2 * DY, b + 2 * DY),
    ):
        cells[floor(p["x"] / DX), floor(p["y"] / DY)].append(p)

    def fits(x, y):
        a, bx = floor(x / DX), floor(y / DY)
        return not any(
            abs(p["x"] - x) < DX and abs(p["y"] - y) < DY
            for i in range(a - 1, a + 2)
            for j in range(bx - 1, bx + 2)
            for p in cells.get((i, j), ())
        )

    # A distant pin must not cause an unbounded scan of empty space.
    for j in range(min(rows, len(cells) + 1)):
        for i in range(min(cols, len(cells) + 1)):
            x, y = l + DX * i, t + DY * j
            if fits(x, y) and all(apart((x, y, x + W, y + H), a) for a in others):
                return x, y
            if j * cols + i > len(cells) * 4 + 20:
                break
        if j * cols > len(cells) * 4 + 20:
            break
    edges = [(r + 20, t), (l, b + 20), (l - DX, t), (l, t - DY)]
    if cols > rows:
        edges = [edges[i] for i in (1, 0, 3, 2)]
    for x, y in edges:
        full = (min(l, x), min(t, y), max(r, x + W), max(b, y + H))
        if fits(x, y) and all(apart(full, a) for a in others):
            return x, y
    return origin(others + [box])


def related(db, s, item, g, manual):
    db.execute(
        """INSERT INTO placements(space_id,item_id,group_id,x,y,is_primary,manual)
       SELECT %s,%s,id,x,y,false,%s FROM groups WHERE id=%s AND space_id=%s
       ON CONFLICT(item_id,group_id) DO NOTHING""",
        (s, item, manual, g, s),
    )


def layout_rows(db, s):
    return db.execute(
        """SELECT p.item_id,p.group_id,p.x,p.y,p.version,p.pinned,g.pinned AS fixed
       FROM placements p JOIN groups g ON g.id=p.group_id WHERE p.space_id=%s AND p.is_primary
       ORDER BY g.title,p.y,p.x,p.item_id FOR UPDATE OF p,g""",
        (s,),
    ).fetchall()


def stamp(rows):
    return digest(json.dumps(rows, default=str).encode())


def compact(rows):
    by = defaultdict(list)
    taken = []
    result = []
    for p in rows:
        if p["pinned"] or p["fixed"]:
            taken.append((p["x"], p["y"], p["x"] + W, p["y"] + H))
        else:
            by[p["group_id"]].append(p)
    # Start near the world origin even if a pin sits far away.
    for members in sorted(by.values(), key=len, reverse=True):
        cols = ceil(sqrt(len(members) * 1.3)) if len(members) > 1 else 1
        w = (cols - 1) * DX + W
        h = (ceil(len(members) / cols) - 1) * DY + H
        x, y = (
            origin(taken, w, h)
            if any(not apart((0, 0, w, h), a) for a in taken)
            else (0, 0)
        )
        taken.append((x, y, x + w, y + h))
        for i, p in enumerate(members):
            xx, yy = x + (i % cols) * DX, y + (i // cols) * DY
            if (xx, yy) != (p["x"], p["y"]):
                result.append([str(p["item_id"]), xx, yy])
    return result


class LayoutChange(BaseModel):
    token: str


@router.get("/spaces/{s}/compact")
def preview(s: str):
    with transaction() as (db, _):
        rows = layout_rows(db, s)
        moves = compact(rows)
        history = db.execute(
            "SELECT stamp FROM layout_history WHERE space_id=%s", (s,)
        ).fetchone()
        token = stamp(rows)
        target = {i: (x, y) for i, x, y in moves}
        groups = defaultdict(list)
        for r in rows:
            groups[r["group_id"]].append(
                target.get(str(r["item_id"]), (r["x"], r["y"]))
            )
        names = {
            r["id"]: r["title"]
            for r in db.execute("SELECT id,title FROM groups WHERE space_id=%s", (s,))
        }
        rects = []
        for gid, points in groups.items():
            xs, ys = zip(*points)
            rects.append([min(xs), min(ys), max(xs) + W, max(ys) + H, names[gid]])
        return {
            "token": token,
            "rects": rects,
            "moves": len(moves),
            "undo": bool(history and history["stamp"] == token),
            "fixed": sum(p["pinned"] or p["fixed"] for p in rows),
        }


@router.post("/spaces/{s}/compact")
def rearrange(s: str, body: LayoutChange, undo: bool = False):
    with transaction() as (db, _):
        db.execute("SELECT id FROM spaces WHERE id=%s FOR UPDATE", (s,))
        rows = layout_rows(db, s)
        check(
            stamp(rows) == body.token,
            "Позиции изменились. Откройте предпросмотр заново",
            409,
        )
        if undo:
            saved = db.execute(
                "DELETE FROM layout_history WHERE space_id=%s AND stamp=%s RETURNING moves",
                (s, body.token),
            ).fetchone()
            check(saved, "После раскладки карта изменилась", 409)
            moves = saved["moves"]
        else:
            moves = compact(rows)
        check(moves, "Раскладка уже компактная")
        ids, xs, ys = zip(*moves)
        db.execute(
            """UPDATE placements p SET x=m.x,y=m.y,version=version+1 FROM
            unnest(%s::uuid[],%s::float8[],%s::float8[]) m(id,x,y)
            WHERE p.space_id=%s AND p.is_primary AND NOT p.pinned AND p.item_id=m.id""",
            (list(ids), list(xs), list(ys), s),
        )
        if not undo:
            changed = set(ids)
            prev = [
                [str(p["item_id"]), p["x"], p["y"]]
                for p in rows
                if str(p["item_id"]) in changed
            ]
            db.execute(
                """INSERT INTO layout_history VALUES(%s,%s,%s) ON CONFLICT(space_id)
                DO UPDATE SET stamp=excluded.stamp,moves=excluded.moves""",
                (s, stamp(layout_rows(db, s)), Jsonb(prev)),
            )
        db.execute("UPDATE spaces SET revision=revision+1 WHERE id=%s", (s,))
        return {"token": stamp(layout_rows(db, s)), "count": len(ids)}
