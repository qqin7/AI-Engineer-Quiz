"""通过 HTTP 验证素材库的组合筛选和分页。"""
import threading

import pytest
from fastapi.testclient import TestClient

from keepstack import db
from keepstack.app import app
from keepstack.config import Config, config
from tests.seed_search import SPECIAL_TAG, seed_search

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
