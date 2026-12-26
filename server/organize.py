"""Local ranking. Only same-space, opted-in titles leave this module."""

import re

from search import canonical


def terms(text):
    return {
        canonical(t)
        for t in re.findall(r"[^\W_]{3,}", text.lower())
        if t
        not in {
            "как",
            "для",
            "это",
            "что",
            "под",
            "над",
            "или",
            "без",
            "есть",
            "ссылка",
            "при",
            "все",
            "рецепт",
            "видео",
            "заметка",
            "скриншот",
            "фото",
        }
    }


def rank(db, row, content):
    space = row["space_id"]
    query = terms(content[:2400])
    groups = {
        str(g["id"]): {
            "id": str(g["id"]),
            "title": g["title"],
            "examples": [],
            "score": 0,
            "recent": 0,
        }
        for g in db.execute(
            "SELECT id,title FROM groups WHERE space_id=%s AND title<>'Недавние'",
            (space,),
        )
    }
    for g in groups.values():
        topic = terms(g["title"])
        overlap = topic & query
        if overlap:
            g["score"] = 3 * len(overlap) + 2 * len(overlap) / len(topic)
    if not groups:
        return []
    # GIN full text search includes summary and topics. Keep one matching
    # exemplar and one recent title per group, regardless of item age.
    ts = " | ".join(sorted(query)[:120])
    rows = db.execute(
        """WITH scored AS (
      SELECT i.id,p.group_id,i.created_at,
      CASE WHEN %s<>'' AND i.search @@ to_tsquery('russian',%s) THEN 1 ELSE 0 END hit
      FROM placements p JOIN items i ON i.id=p.item_id
      WHERE p.space_id=%s AND i.space_id=%s AND p.is_primary AND i.id<>%s
      AND i.provider='local_codex' AND i.state='ready'
    ), picks AS (
      SELECT *, row_number() over(partition by group_id,hit order by created_at desc) rn FROM scored
    )
    SELECT group_id,extract(epoch from created_at)::float age,e.result_json doc
    FROM picks JOIN LATERAL (SELECT result_json FROM extractions WHERE item_id=picks.id AND provider='local_codex' ORDER BY id DESC LIMIT 1) e ON true
    WHERE rn<=3 ORDER BY hit DESC,created_at DESC""",
        (ts, ts or "muninn", space, space, row["id"]),
    )
    examples = {}
    for e in rows:
        key = str(e["group_id"])
        if key not in groups:
            continue
        g = groups[key]
        g["recent"] = max(g["recent"], e["age"])
        doc = e["doc"]
        title = doc.get("title", "")[:90]
        words = terms(
            " ".join([title, doc.get("summary") or "", *doc.get("topics", [])])[:700]
        )
        n = len(words & query)
        title_terms = terms(title)
        score = min(8, 2 * n) + int(n > 0 and bool(query & title_terms))
        if title_terms and title_terms <= query:
            score = max(score, 5)
        g["score"] = max(g["score"], score)
        if title:
            examples.setdefault(key, []).append((score, title))
    if row.get("embedding"):
        for e in db.execute(
            """SELECT DISTINCT ON (p.group_id) p.group_id,i.embedding FROM items i JOIN placements p ON i.id=p.item_id
        WHERE i.space_id=%s AND p.space_id=%s AND p.is_primary AND i.id<>%s AND i.embedding IS NOT NULL
        ORDER BY p.group_id,i.created_at DESC""",
            (space, space, row["id"]),
        ):
            g = groups.get(str(e["group_id"]))
            if g:
                similarity = sum(
                    a * b for a, b in zip(row["embedding"], e["embedding"])
                )
                if similarity >= 0.77:
                    g["score"] += similarity * 6
    ordered = sorted(
        groups.values(), key=lambda g: (-g["score"], -g["recent"], g["id"])
    )
    remaining = 6
    for g in ordered:
        if remaining and g["id"] in examples:
            g["examples"] = [max(examples[g["id"]])[1]]
            remaining -= 1
    return ordered


def context(db, row):
    return [
        {k: g[k] for k in ("id", "title", "examples")}
        for g in rank(db, row, row["raw_text"] or row.get("title") or "")[:80]
    ]


def suggest(db, row, result, proposal, groups):
    content = " ".join(
        [
            result.title,
            *result.topics,
            proposal.proposal_title or "",
            result.summary or "",
        ]
    )
    ranked = rank(db, row, content)
    if proposal.proposal_title:
        for g in groups.values():
            if (
                canonical(g["title"]) == canonical(proposal.proposal_title)
                and not proposal.primary_group_id
            ):
                return g
    if proposal.primary_group_id in groups:
        return groups[proposal.primary_group_id]
    if (
        ranked
        and ranked[0]["score"] >= 5
        and (len(ranked) == 1 or ranked[0]["score"] >= ranked[1]["score"] + 1)
    ):
        return groups[ranked[0]["id"]]
    return None
