"""Search and discovery.

Three complementary modes over one catalog:

  * keyword  - FTS5 full-text across title, description, tags, metadata
  * filter   - faceted structured filters (media type, tag, status, dates)
  * semantic - embedding cosine ranking ("natural language" / more-like-this)

Facet counts are returned alongside results so the UI can render a live,
drill-down sidebar.
"""
from __future__ import annotations

import csv
import io
import json
from itertools import groupby
from typing import Optional

from . import ai
from .db import get_conn

SORTS = {
    "newest": "a.created_at DESC, a.id DESC",
    "oldest": "a.created_at ASC, a.id ASC",
    "name": "a.title ASC, a.id ASC",
    "largest": "a.size DESC, a.id DESC",
}


def _fts_query(q: str) -> str:
    """Turn user text into a safe FTS5 prefix query."""
    terms = [t for t in "".join(c if c.isalnum() or c.isspace() else " " for c in q).split() if t]
    return " ".join(f'"{t}"*' for t in terms)


def _matches(*, q="", media_type=None, collection_id=None, tag=None,
             include_tag=(), exclude_tag=(), sort="newest"):
    """列表、计数和清单共用筛选条件，每条素材只产生一行。"""
    where = ["a.status = 'active'"]
    params = []
    if q.strip():
        terms = _fts_query(q)
        if terms:
            where.append("a.id IN (SELECT rowid FROM asset_fts WHERE asset_fts MATCH ?)")
            params.append(terms)
        else:
            where.append("0")
    if media_type:
        where.append("a.media_type = ?")
        params.append(media_type)
    if collection_id is not None:
        where.append("a.id IN (SELECT asset_id FROM collection_assets WHERE collection_id = ?)")
        params.append(collection_id)

    def names(values):
        return sorted({v.strip().lower() for v in values if v and v.strip()})

    required = names([*include_tag, tag])
    excluded = names(exclude_tag)
    for tags, include in ((required, True), (excluded, False)):
        if not tags:
            continue
        placeholders = ",".join("?" for _ in tags)
        matching = f"""FROM asset_tags at JOIN tags t ON t.id = at.tag_id
                       WHERE at.asset_id = a.id AND t.name IN ({placeholders})"""
        params.extend(tags)
        if include:
            # (asset_id, tag_id) 唯一，计数相同表示全部命中。
            where.append(f"(SELECT COUNT(*) {matching}) = ?")
            params.append(len(tags))
        else:
            where.append(f"NOT EXISTS (SELECT 1 {matching})")

    return "FROM assets a WHERE " + " AND ".join(where), params, SORTS[sort]


def search(
    *,
    q: str = "",
    media_type: Optional[str] = None,
    mode: str = "keyword",
    limit: int = 60,
    offset: int = 0,
    **filters,
) -> dict:
    if mode == "semantic" and q.strip():
        return _semantic_search(q, media_type, "active", limit, offset)

    conn = get_conn()
    source, params, order = _matches(q=q, media_type=media_type, **filters)
    total = conn.execute(f"SELECT COUNT(*) {source}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT a.* {source} ORDER BY {order} LIMIT ? OFFSET ?",
        [*params, limit, offset],
    )
    return {
        "total": total,
        "items": [_card(dict(r)) for r in rows],
        "facets": _facets("active"),
        "mode": mode,
    }


CSV_FIELDS = ("uuid", "title", "description", "filename", "media_type", "tags", "created_at")


def export_csv(**filters):
    """按列表顺序分批写出 CSV，同一素材的标签按名称排列。"""
    source, params, order = _matches(**filters)
    rows = get_conn().execute(
        f"""SELECT a.uuid, a.title, a.description, a.filename, a.media_type,
                   a.created_at, t.name AS tag
            FROM (SELECT a.* {source}) AS a
            LEFT JOIN asset_tags at ON at.asset_id = a.id
            LEFT JOIN tags t ON t.id = at.tag_id
            ORDER BY {order}, t.name""",
        params,
    )
    buffer = io.StringIO(newline="")
    buffer.write("\ufeff")
    writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for _, group in groupby(rows, key=lambda row: row["uuid"]):
        first = dict(next(group))
        tag = first.pop("tag")
        tags = [] if tag is None else [tag, *(row["tag"] for row in group)]
        writer.writerow({**first, "tags": json.dumps(tags, ensure_ascii=False)})
        if buffer.tell() >= 65536:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()


def _semantic_search(q, media_type, status, limit, offset) -> dict:
    conn = get_conn()
    qvec = ai.embed(q)
    where = ["status = ?", "embedding IS NOT NULL"]
    params: list = [status]
    if media_type:
        where.append("media_type = ?")
        params.append(media_type)
    rows = conn.execute(
        f"SELECT * FROM assets WHERE {' AND '.join(where)}", params
    ).fetchall()
    scored = []
    for r in rows:
        score = ai.cosine(qvec, ai.unpack_embedding(r["embedding"]))
        scored.append((score, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    page = scored[offset:offset + limit]
    items = []
    for score, r in page:
        card = _card(dict(r))
        card["score"] = round(score, 4)
        items.append(card)
    return {"total": len(scored), "items": items, "facets": _facets(status), "mode": "semantic"}


def more_like(asset_id: int, limit: int = 12) -> list[dict]:
    conn = get_conn()
    base = conn.execute("SELECT embedding FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if not base or not base["embedding"]:
        return []
    bvec = ai.unpack_embedding(base["embedding"])
    rows = conn.execute(
        "SELECT * FROM assets WHERE id != ? AND status = 'active' AND embedding IS NOT NULL",
        (asset_id,),
    ).fetchall()
    scored = [(ai.cosine(bvec, ai.unpack_embedding(r["embedding"])), r) for r in rows]
    scored.sort(key=lambda x: x[0], reverse=True)
    out = []
    for score, r in scored[:limit]:
        card = _card(dict(r))
        card["score"] = round(score, 4)
        out.append(card)
    return out


def _facets(status: str) -> dict:
    conn = get_conn()
    media = conn.execute(
        "SELECT media_type, COUNT(*) c FROM assets WHERE status = ? GROUP BY media_type ORDER BY c DESC",
        (status,),
    ).fetchall()
    tags = conn.execute(
        """SELECT t.name, COUNT(*) c FROM tags t
           JOIN asset_tags at ON at.tag_id = t.id
           JOIN assets a ON a.id = at.asset_id AND a.status = ?
           GROUP BY t.name ORDER BY c DESC LIMIT 25""",
        (status,),
    ).fetchall()
    return {
        "media_types": [{"value": r["media_type"], "count": r["c"]} for r in media],
        "tags": [{"value": r["name"], "count": r["c"]} for r in tags],
    }


def _card(a: dict) -> dict:
    """Compact asset representation for grid/list views."""
    return {
        "id": a["id"],
        "uuid": a["uuid"],
        "title": a["title"],
        "filename": a["filename"],
        "media_type": a["media_type"],
        "mime_type": a["mime_type"],
        "ext": a["ext"],
        "size": a["size"],
        "width": a["width"],
        "height": a["height"],
        "alt_text": a["alt_text"],
        "status": a["status"],
        "created_at": a["created_at"],
    }
