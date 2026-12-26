"""Сцены для сравнения M3 и M4. Только одноразовый стенд."""

import os
import sys
from io import BytesIO
from pathlib import Path

import layout
import storage
from PIL import Image, ImageDraw

n = int(sys.argv[1])
assert n in (0, 3, 40)
assert os.getenv("NIGHT_QA") == "1" and os.environ["PGHOST"] == "db"
root = Path("/tmp/m4")
photos = sorted(root.glob("*.jpg"))
if n and not photos:
    raise RuntimeError("Supply test photographs under /tmp/m4")
storage.pool.open()


def shot(i):
    img = Image.new("RGB", (420, 874), "#faf9f2")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 420, 82), fill="#213f33")
    d.text((24, 22), f"NOTES   /   {i:02}", font_size=28, fill="white")
    d.text((24, 138), "Field journal", font_size=46, fill="#192717")
    for j in range(12):
        d.text(
            (25, 251 + j * 38),
            f"0{j + 1}     Light study     {i + j:02} : 00",
            font_size=21,
            fill="#424945",
        )
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


try:
    with storage.transaction() as (db, store):
        assert db.execute(
            "SELECT current_database() name,system_identifier::text id FROM pg_control_system()"
        ).fetchone() == {"name": "nightqa", "id": os.environ["NIGHT_CLUSTER"]}
        assert not db.execute(
            "SELECT id FROM items WHERE space_id='personal' AND author_id<>'scene_m4' LIMIT 1"
        ).fetchone()
        db.execute(
            "INSERT INTO trash SELECT storage_key FROM assets JOIN items ON item_id=items.id WHERE author_id='scene_m4' AND space_id='personal'"
        )
        db.execute(
            "DELETE FROM items WHERE space_id='personal' AND author_id='scene_m4'"
        )
        topics = ["В горах", "Рецепты", "Мастерская", "Путешествия", "Дневник"]
        db.execute(
            "DELETE FROM groups WHERE space_id='personal' AND title=ANY(%s)", (topics,)
        )
        for i in range(n):
            k = 0 if i == 0 else 1 if n == 3 else i // 8
            title = (
                ["Озеро у перевала", "Салат с зеленью", "Заправка с лимоном"][i]
                if i < 3
                else [
                    "План маршрута",
                    "На рассвете",
                    "Эскиз",
                    "Дорога к озеру",
                    "Заметки о свете",
                ][k]
                + " · "
                + str(i + 1)
            )
            typ = [0, 2, 3][i] if n == 3 else [0, 0, 1, 3, 4, 0, 2, 3][i % 8]
            raw = (
                title + "\nЗайти за свежей зеленью и записать пропорции."
                if typ == 3
                else None
            )
            url = "https://example.org/trail/" + str(i) if typ == 4 else None
            row = db.execute(
                """INSERT INTO items(space_id,title,author_id,provider,state,raw_text,source_url,search)
            VALUES('personal',%s,'scene_m4','manual',%s,%s,%s,to_tsvector('russian',%s)) RETURNING id""",
                (title, "link_only" if url else "manual", raw, url, title),
            ).fetchone()
            item = row["id"]
            layout.place(db, "personal", item, layout.group(db, "personal", topics[k]))
            if typ == 0:
                store.add(db, item, photos[(k * 2 + i % 8) % len(photos)].read_bytes())
            if typ == 1:
                store.add(db, item, shot(i))
            if typ == 2:
                store.add(db, item, (root / "night.mp4").read_bytes())
    storage.garbage_collect()
    print("scene", n)
finally:
    storage.pool.close()
