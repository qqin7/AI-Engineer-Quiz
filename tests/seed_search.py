"""在空库生成 Library 检索样本。运行 python -m tests.seed_search。"""
import io
import uuid

from keepstack import ingest
from keepstack.db import get_conn, init_db, transaction
from keepstack.seed import _make_image

DESCRIPTION = '港口, "东区"\r\n第二行'
SPECIAL_TAG = '港口, "东区" / 航拍'
BASE_TAGS = ("approved", "campaign")


def seed_search():
    init_db()
    conn = get_conn()
    if conn.execute("SELECT 1 FROM assets LIMIT 1").fetchone():
        raise SystemExit("请选择空的 KEEPSTACK_DATA_DIR 生成检索样本。")
    with transaction():
        cid = conn.execute(
            "INSERT INTO collections (uuid, name, created_at) VALUES (?, ?, ?)",
            (str(uuid.uuid4()), "Harbor Campaign", "2026-01-01T00:00:00Z"),
        ).lastrowid

    def add(number, *, tags=BASE_TAGS, member=True, status="active", title="Harbor", doc=False):
        label = f"{title} {number:02}"
        content = label.encode() if doc else _make_image(number, label)
        filename = f"sample-{number:02}." + ("txt" if doc else "jpg")
        asset = ingest.ingest_stream(io.BytesIO(content), filename, run_ai=False, title=label)
        aid = asset["id"]
        # 日期交错，按 ID 排序与按日期排序产生不同次序。
        date = f"2026-01-0{1 + number % 2}T00:00:00Z"
        with transaction():
            conn.execute(
                "UPDATE assets SET description=?, created_at=?, status=? WHERE id=?",
                (DESCRIPTION, date, status, aid),
            )
            ingest._set_tags(conn, aid, [(tag, 1.0) for tag in tags], "manual")
            if member:
                conn.execute("INSERT INTO collection_assets (collection_id, asset_id) VALUES (?, ?)",
                             (cid, aid))
        ingest.reindex_fts(aid)
        return asset["uuid"]

    matched = [add(i, tags=(*BASE_TAGS, SPECIAL_TAG)) for i in range(1, 28)]
    add(28, tags=("approved", "campaigns"))
    add(29, tags=("campaign",))
    add(30, tags=(*BASE_TAGS, "internal"))
    add(31, member=False)
    add(32, status="deleted")
    add(33, title="Forest")
    add(34, doc=True)
    add(35, tags=(*BASE_TAGS, "draft", "internal"))
    return cid, matched


if __name__ == "__main__":
    seed_search()
    print("Harbor Campaign 样本共 35 条，组合筛选匹配 27 张图片。")
