"""Проверка двоичной выдачи PostgreSQL и инвалидации без загрузки модели."""

from uuid import uuid4
import os

import psycopg
from psycopg.rows import dict_row
import vectors

assert os.environ["MUNINN_PROFILE"] == "manual"
a, b = uuid4(), uuid4()
first, second = [1.0, 0.0] + [0.0] * 382, [0.0, 1.0] + [0.0] * 382
vectors.engine = lambda text: first
with psycopg.connect(row_factory=dict_row) as db:
    db.execute("CREATE TEMP TABLE items (LIKE public.items INCLUDING DEFAULTS)")
    for i, v in [(a, first), (b, second)]:
        db.execute(
            """INSERT INTO items(id,space_id,title,state,provider,embedding)
        VALUES(%s,'personal','QA','ready','manual',%s)""",
            (i, v),
        )
    for _ in range(2):
        assert vectors.rank(db, "personal", "test") == {a: 1.0, b: 0.0}
    db.execute(
        "UPDATE items SET embedding=%s, revision=revision+1 WHERE id=%s", (first, b)
    )
    assert vectors.rank(db, "personal", "test")[b] == 1.0
    db.execute("DELETE FROM items WHERE id=%s", (a,))
    assert vectors.rank(db, "personal", "test") == {b: 1.0}
print("PASS float4, cache hit, invalidation, deletion")
