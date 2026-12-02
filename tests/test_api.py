from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_bootstrap():
    r = client.get("/api/bootstrap")
    assert r.status_code == 200
    data = r.json()
    assert data["meta"]["stages"]
    assert "stats" in data and "llm" in data


def test_catalog_and_exams():
    r = client.get("/api/catalog", params={"stage": "小学", "subject": "数学", "limit": 10})
    assert r.status_code == 200
    items = r.json()["items"]
    assert items and all(b["subject"] == "数学" for b in items)

    r = client.get("/api/catalog/exams")
    assert r.status_code == 200
    assert r.json()["groups"]


def test_book_detail_and_404():
    first = client.get("/api/catalog", params={"limit": 1}).json()["items"][0]
    r = client.get(f"/api/books/{first['id']}")
    assert r.status_code == 200
    assert r.json()["id"] == first["id"]
    assert client.get("/api/books/not-a-book").status_code == 404


def test_settings_reports_presets_without_leaking_key():
    r = client.get("/api/settings/llm")
    assert r.status_code == 200
    data = r.json()
    assert "deepseek" in data["presets"]
    assert "api_key" not in data["settings"]


def test_index_and_favicon():
    assert client.get("/").status_code == 200
    assert client.get("/favicon.svg").status_code == 200
