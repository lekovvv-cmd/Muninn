"""Только для изолированного профиля Muninn QA с пустым личным пространством."""

import os
import sys
import psycopg

assert (
    os.environ.get("MUNINN_PROFILE") == "manual"
    and os.environ.get("SCALE_QA") == "muninn15check"
)
size = int(sys.argv[1])
assert size in (0, 1000, 10000)
with psycopg.connect() as db:
    assert not db.execute(
        "SELECT id FROM items WHERE space_id='personal' AND author_id<>'scale_qa' LIMIT 1"
    ).fetchone()
    db.execute("DELETE FROM items WHERE space_id='personal' AND author_id='scale_qa'")
    if size:
        db.execute(
            """WITH seed AS (
            SELECT k,'Экспедиция маркер'||k||'х' AS title FROM generate_series(1,%s) k
        ), added AS (
          INSERT INTO items(space_id,author_id,title,state,provider,search,embedding,raw_text)
          SELECT 'personal','scale_qa',title,'manual','manual',to_tsvector('russian',title),
            array_fill(0::real,ARRAY[383])||ARRAY[1::real],title FROM seed RETURNING id
        )
        INSERT INTO placements(space_id,item_id,group_id,x,y)
        SELECT 'personal',added.id,g.id,(row_number() OVER () %% 100)*260,(row_number() OVER () / 100)*280
        FROM added CROSS JOIN groups g WHERE g.space_id='personal' AND g.title='Недавние'""",
            (size,),
        )
        db.execute("ANALYZE items")
        db.execute("ANALYZE placements")
    print("scale", size)
