"""Ступенчатый прогон в тестовой БД. Идентификатор кластера передаёт хост."""

import json
import os
import sys
from pathlib import Path

import psycopg

size = int(sys.argv[1])
assert size in (0, 30, 1000, 10000)
assert os.environ.get("PGHOST") == "db" and os.environ.get("NIGHT_QA") == "1"
with psycopg.connect() as db:
    assert db.execute(
        "SELECT current_database(),system_identifier::text FROM pg_control_system()"
    ).fetchone() == ("nightqa", sys.argv[2])
    assert not db.execute(
        "SELECT id FROM items WHERE space_id='personal' AND author_id<>'scale_qa' LIMIT 1"
    ).fetchone()
    templates = "--templates" in sys.argv and size > 30
    if templates:
        db.execute("""CREATE TEMP TABLE templates AS
            SELECT row_number() over(order by title) as seq, embedding
            FROM (SELECT DISTINCT ON(embedding) title,embedding FROM items
            WHERE space_id='personal' AND author_id='scale_qa' AND embedding IS NOT NULL
            ORDER BY embedding,title LIMIT 30) t""")
        assert db.execute("SELECT count(*) FROM templates").fetchone() == (30,)
    db.execute("DELETE FROM items WHERE space_id='personal' AND author_id='scale_qa'")
    if not size:
        db.commit()
        sys.exit(0)
    db.execute(
        """WITH seed AS (
        SELECT k,'Экспедиция маркер'||k||'х' AS title FROM generate_series(1,%s) k
    ), added AS (
      INSERT INTO items(space_id,author_id,title,state,provider,search,raw_text)
      SELECT 'personal','scale_qa',title,'manual','manual',to_tsvector('russian',title),title FROM seed RETURNING id
    )
    INSERT INTO placements(space_id,item_id,group_id,x,y)
    SELECT 'personal',added.id,g.id,(row_number() OVER () %% 100)*280,(row_number() OVER () / 100)*280
    FROM added CROSS JOIN groups g WHERE g.space_id='personal' AND g.title='Недавние'""",
        (size,),
    )
    if templates:
        db.execute("""WITH slots AS (
          SELECT id,(row_number() over(order by title)-1)%30+1 AS seq FROM items
          WHERE space_id='personal' AND author_id='scale_qa')
          UPDATE items i SET embedding=t.embedding FROM slots s JOIN templates t USING(seq) WHERE i.id=s.id""")
    for table in ("items", "placements", "ingredients", "groups"):
        db.execute(f"ANALYZE {table}")
    db.commit()
    queries = [
        "select i.id,p.x from items i join placements p on i.id=p.item_id and p.is_primary where i.space_id='personal' order by i.created_at desc,i.id limit 100",
        "select i.id from items i where i.space_id='personal' and i.kind='recipe' and exists(select from ingredients t where t.item_id=i.id and t.canonical_id='кукуруз' and role='included') limit 100",
        "select g.id,count(*) from groups g join placements p on p.group_id=g.id where g.space_id='personal' group by g.id",
        "select id from items where space_id='personal' and (search @@ plainto_tsquery('russian','маркер4х') or lower(title) LIKE '%маркер4х%') limit 100",
    ]
    plans = [
        db.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + sql).fetchone()[0][0]
        for sql in queries
    ]


def stats():
    root = Path("/sys/fs/cgroup")
    return {
        f: (root / f).read_text().strip()
        for f in (
            "memory.current",
            "memory.peak",
            "memory.events",
            "cpu.stat",
            "memory.swap.current",
            "io.stat",
        )
        if (root / f).exists()
    } | {
        "wsl": Path("/proc/meminfo").read_text().splitlines()[:5],
        "rss": [
            r for r in Path("/proc/1/status").read_text().splitlines() if "RSS" in r
        ],
        "load": Path("/proc/loadavg").read_text(),
    }


print(json.dumps({"plans": plans, "stats": stats()}, ensure_ascii=False))
