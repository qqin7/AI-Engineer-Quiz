"""通过 HTTP 验证素材库的组合筛选和分页。"""
import csv
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from keepstack import db, ingest
from keepstack.app import app
from keepstack.config import Config, config
from tests.seed_search import DESCRIPTION, SPECIAL_TAG, seed_search

LIST = "/api/assets"


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("KEEPSTACK_DATA_DIR", str(tmp_path_factory.mktemp("library")))
        patch.setattr(db, "_local", threading.local())
        patch.setattr(config, "__dict__", vars(Config()))
        patch.setattr(config, "ocr_enabled", False)
        patch.setattr(config, "ai_enabled", False)
        cid, ids = seed_search()
        with TestClient(app) as client:
            login = client.post("/api/auth/login", json={
                "username": config.admin_user, "password": config.admin_password,
            })
            client.headers["Authorization"] = "Bearer " + login.json()["token"]
            yield client, cid, ids
        db.get_conn().close()


@pytest.fixture
def filters(catalog):
    return dict(q=' "harbor"* ', collection_id=catalog[1], media_type="image",
                include_tag=["Approved", "campaign", " approved "], exclude_tag=["INTERNAL"])


def test_combination(catalog, filters):
    client, _, ids = catalog

    def query(**changes):
        params = {**filters, **changes}
        response = client.get(LIST, params={k: v for k, v in params.items() if v is not None})
        assert response.status_code == 200
        return response.json()["total"]

    assert query() == len(ids)
    assert query(media_type="document") == 1
    assert query(collection_id=None) == 28
    assert query(q="  ") == 28
    assert query(q='* - " ( )') == 0
    assert query(exclude_tag=["draft", "internal", "DRAFT"]) == 27
    assert query(exclude_tag=["draft"]) == 28
    assert query(exclude_tag=["Approved"]) == 0
    assert query(include_tag=["approve"]) == 0
    assert query(include_tag=[SPECIAL_TAG]) == 27
    assert query(include_tag=[], tag="campaign") == 28


@pytest.mark.parametrize("sort", ["newest", "oldest"])
def test_time_order_across_pages(catalog, filters, sort):
    client, _, ids = catalog
    expected = ids[1::2] + ids[::2]
    if sort == "newest":
        expected.reverse()
    seen = []
    for offset in (0, 12, 24, 36):
        page = client.get(LIST, params=dict(filters, sort=sort, limit=12, offset=offset)).json()
        assert page["total"] == 27
        assert len(page["items"]) == len(expected[offset:offset + 12])
        seen.extend(item["uuid"] for item in page["items"])
    assert seen == expected


@pytest.mark.parametrize("params", [
    {"limit": 0}, {"limit": 201}, {"limit": -1}, {"offset": -1},
    {"offset": "abc"}, {"offset": 2**63},
])
def test_invalid_paging(catalog, params):
    assert catalog[0].get(LIST, params=params).status_code == 422


def test_list_accepts_only_active_status(catalog):
    client, _, _ = catalog
    active = client.get(LIST, params={"status": "active"})
    rejected = client.get(LIST, params={"status": "deleted"})

    assert active.is_success and active.json()["total"] == 34
    assert rejected.status_code == 422
    assert rejected.json()["detail"][0]["loc"] == ["query", "status"]


@pytest.mark.parametrize("parameter", ["collection_id", "tag", "include_tag", "exclude_tag", "sort"])
def test_semantic_query_rejects_unsupported_filters(catalog, parameter):
    client, collection_id, _ = catalog
    values = {
        "collection_id": collection_id, "tag": "approved", "include_tag": "missing",
        "exclude_tag": "internal", "sort": "newest",
    }
    response = client.get(LIST, params={
        "q": "harbor", "mode": "semantic", parameter: values[parameter],
    })

    assert response.status_code == 422
    assert parameter in response.json()["detail"]


def test_semantic_query_keeps_media_type_and_paging(catalog):
    client, _, _ = catalog
    params = dict(q="harbor", mode="semantic", media_type="document", limit=1)
    response = client.get(LIST, params=params)
    next_page = client.get(LIST, params=dict(params, offset=1))

    assert response.is_success
    assert response.json()["mode"] == "semantic"
    item, = response.json()["items"]
    assert item["filename"] == "sample-34.txt"
    assert next_page.is_success and next_page.json()["items"] == []


def test_collection_count_matches_active_library_results(catalog):
    client, collection_id, _ = catalog
    collections = client.get("/api/collections").json()["collections"]
    collection, = collections
    results = client.get(LIST, params={"collection_id": collection_id}).json()

    assert collection["id"] == collection_id
    assert collection["asset_count"] == results["total"] == 33


EXPORT = LIST + "/export.csv"


def csv_rows(client, **params):
    response = client.get(EXPORT, params=params)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    reader = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline=""))
    assert reader.fieldnames == [
        "uuid", "title", "description", "filename", "media_type", "tags", "created_at",
    ]
    return list(reader)


@pytest.mark.parametrize("sort", ["newest", "oldest"])
def test_csv_matches_all_pages(catalog, filters, sort):
    client, _, _ = catalog
    params = dict(filters, sort=sort)
    pages = [client.get(LIST, params=dict(params, offset=i, limit=12)).json()
             for i in (0, 12, 24)]
    rows = csv_rows(client, **params, limit=12, offset=12)
    assert len(rows) == pages[0]["total"] == 27
    assert [row["uuid"] for row in rows] == [
        item["uuid"] for page in pages for item in page["items"]
    ]
    for row in rows:
        assert row["description"] == DESCRIPTION
        assert json.loads(row["tags"]) == ["approved", "campaign", SPECIAL_TAG]
        assert row["media_type"] == "image"


def test_csv_empty_and_auth(catalog):
    client, _, _ = catalog
    assert csv_rows(client, include_tag="unknown") == []
    assert client.get(EXPORT, headers={"Authorization": ""}).status_code == 401


def test_edits_refresh_list_and_export(catalog):
    client, _, _ = catalog
    upload = client.post(LIST, files={"files": ("notes.txt", b"meeting notes")})
    uid = upload.json()["created"][0]["uuid"]
    path = f"{LIST}/{uid}"

    def check(present, **params):
        expected = [uid] if present else []
        result = client.get(LIST, params=params).json()
        assert [item["uuid"] for item in result["items"]] == expected
        rows = csv_rows(client, **params)
        assert [row["uuid"] for row in rows] == expected
        return rows

    assert client.patch(path, json={"title": "Oldquay", "description": "Oldpier"}).is_success
    check(True, q="Oldquay Oldpier")
    changes = {"title": '新码头, "Newquay"', "description": "Newpier\n港口"}
    assert client.patch(path, json=changes).is_success
    check(False, q="Oldquay")
    check(False, q="Oldpier")
    row, = check(True, q="Newquay Newpier")
    assert row["title"] == changes["title"] and row["description"] == changes["description"]
    assert json.loads(row["tags"]) == []
    tag = "Fleet/2026"
    assert client.post(path + "/tags", json={"name": tag}).is_success
    check(True, q="fleet", include_tag=tag)
    check(False, q="Newpier", exclude_tag=tag)
    assert client.delete(path + "/tags/" + quote(tag, safe="")).is_success
    check(False, q="fleet")
    check(False, include_tag=tag)
    row, = check(True, q="Newpier", exclude_tag=tag)
    assert json.loads(row["tags"]) == []


def test_asset_edit_and_fts_become_visible_in_one_commit(catalog, monkeypatch):
    client, _, _ = catalog
    asset = ingest.ingest_stream(io.BytesIO(b"review draft"), "review-draft.txt",
                                 title="OriginalQuay", run_ai=False)
    path = f"{LIST}/{asset['uuid']}"
    indexing = threading.Event()
    resume = threading.Event()
    metadata_text = ingest.metadata.metadata_text

    def pause_indexing(raw_metadata):
        indexing.set()
        if not resume.wait(timeout=10):
            raise TimeoutError("等待检查编辑提交状态")
        return metadata_text(raw_metadata)

    monkeypatch.setattr(ingest.metadata, "metadata_text", pause_indexing)
    with ThreadPoolExecutor(max_workers=1) as pool:
        update = pool.submit(client.patch, path, json={"title": "UpdatedPier"})
        try:
            assert indexing.wait(timeout=10)
            before = client.get(path).json()["asset"]["title"]
            rows_before = csv_rows(client, q="OriginalQuay")
        finally:
            resume.set()
        response = update.result(timeout=10)

    assert response.is_success
    assert before == "OriginalQuay"
    assert [row["title"] for row in rows_before] == ["OriginalQuay"]
    assert client.get(LIST, params={"q": "OriginalQuay"}).json()["total"] == 0
    result = client.get(LIST, params={"q": "UpdatedPier"}).json()
    assert [item["uuid"] for item in result["items"]] == [asset["uuid"]]
    assert [row["title"] for row in csv_rows(client, q="UpdatedPier")] == ["UpdatedPier"]


def test_delete_tag_by_id_updates_search_and_preserves_asset(catalog):
    client, _, _ = catalog
    asset = ingest.ingest_stream(io.BytesIO(b"review tagged"), "review-tagged.txt",
                                 title="ReviewMarker", run_ai=False)
    path = f"{LIST}/{asset['uuid']}"
    assert client.post(path + "/tags", json={"name": "Quay/Schedule"}).is_success
    tag, = client.get(path).json()["tags"]
    assert client.get(LIST, params={"q": "Schedule"}).json()["total"] == 1

    assert "id" in tag
    response = client.delete(path + "/tags", params={"tag_id": tag["id"]})

    assert response.is_success
    detail = client.get(path).json()
    assert detail["asset"]["status"] == "active"
    assert detail["tags"] == []
    assert client.get(LIST, params={"q": "Schedule"}).json()["total"] == 0
    assert csv_rows(client, include_tag="Quay/Schedule") == []
    assert [row["uuid"] for row in csv_rows(client, q="ReviewMarker")] == [asset["uuid"]]


def test_csv_beyond_default_page_and_buffer(catalog):

    client, _, _ = catalog
    ids = []
    for index in range(65):
        asset = ingest.ingest_stream(
            io.BytesIO(f"manifest {index}".encode()), f"manifest-{index}.txt",
            title=f"Breakwater {index}", run_ai=False,
        )
        ids.append(asset["uuid"])
    # 一个大字段跨过输出缓冲阈值，后续记录仍需完整导出。
    description = "海" * 65536
    assert client.patch(f"{LIST}/{ids[0]}", json={"description": description}).is_success
    params = dict(q="Breakwater", sort="oldest")
    page = client.get(LIST, params=params).json()
    assert len(page["items"]) == 60 and page["total"] == 65
    rows = csv_rows(client, **params)
    assert [row["uuid"] for row in rows] == ids
    assert rows[0]["description"] == description
