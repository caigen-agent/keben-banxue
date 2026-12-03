import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app

from conftest import reset_pg


@pytest.fixture(scope="module")
def anon(tmp_path_factory):
    """独立数据库，第一个注册的 tester 成为管理员；返回未登录的客户端。"""
    db.DB_FILE = tmp_path_factory.mktemp("db") / "study.db"
    db.init()
    reset_pg()
    c = TestClient(app)
    r = c.post("/api/auth/register", json={"username": "tester", "password": "secret123",
                                           "nickname": "测试同学"})
    assert r.status_code == 200, r.text
    c.cookies.clear()
    return c


@pytest.fixture(scope="module")
def client(anon):
    r = anon.post("/api/auth/login", json={"username": "tester", "password": "secret123"})
    assert r.status_code == 200, r.text
    return anon


def test_requires_login(anon):
    r = anon.get("/api/bootstrap")
    assert r.status_code == 401
    assert r.json()["needs_login"] is True


def test_auth_status_is_public(anon):
    r = anon.get("/api/auth/status")
    assert r.status_code == 200
    data = r.json()
    assert data["registered"] is True
    assert "invite_required" in data


def test_register_login_logout():
    reg = TestClient(app)
    r = reg.post("/api/auth/register", json={"username": "second", "password": "secret123"})
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "user"  # 不是第一个账号

    dup = reg.post("/api/auth/register", json={"username": "second", "password": "secret123"})
    assert dup.status_code == 409

    bad = reg.post("/api/auth/login", json={"username": "second", "password": "wrong"})
    assert bad.status_code == 400

    ok = reg.post("/api/auth/login", json={"username": "second", "password": "secret123"})
    assert ok.status_code == 200
    assert reg.get("/api/auth/me").json()["user"]["username"] == "second"

    reg.post("/api/auth/logout")
    assert reg.get("/api/auth/me").status_code == 401


def test_admin_lists_users_without_secrets(client):
    TestClient(app).post("/api/auth/register", json={"username": "listed", "password": "secret123"})
    r = client.get("/api/admin/users")
    assert r.status_code == 200
    items = r.json()["items"]
    names = {u["username"] for u in items}
    assert {"tester", "listed"} <= names
    tester = next(u for u in items if u["username"] == "tester")
    assert tester["role"] == "admin"
    assert tester["created_at"]
    assert isinstance(tester["attempts"], int)
    assert isinstance(tester["wrong_open"], int)
    for u in items:
        assert "password_hash" not in u and "salt" not in u


def test_non_admin_cannot_list_users():
    reg = TestClient(app)
    reg.post("/api/auth/register", json={"username": "curious", "password": "secret123"})
    r = reg.get("/api/admin/users")
    assert r.status_code == 403


def test_bootstrap(client):
    r = client.get("/api/bootstrap")
    assert r.status_code == 200
    data = r.json()
    assert data["meta"]["stages"]
    assert data["user"]["username"] == "tester"
    assert "stats" in data and "llm" in data


def test_stats_lists_today_practice_records(client):
    uid = db.get_user_by_username("tester")["id"]
    db.save_attempt(uid, "quiz-today", "book-x", "chapter-x", "第一章 认识加法", 4, 5, [], {})
    stats = db.stats(uid)
    top = stats["today_records"][0]
    assert top["chapter_title"] == "第一章 认识加法"
    assert (top["score"], top["total"]) == (4, 5)
    assert top["created_at"]


def test_catalog_and_exams(client):
    r = client.get("/api/catalog", params={"stage": "小学", "subject": "数学", "limit": 10})
    assert r.status_code == 200
    items = r.json()["items"]
    assert items and all(b["subject"] == "数学" for b in items)

    r = client.get("/api/catalog/exams")
    assert r.status_code == 200
    assert r.json()["groups"]


def test_book_detail_and_404(client):
    first = client.get("/api/catalog", params={"limit": 1}).json()["items"][0]
    r = client.get(f"/api/books/{first['id']}")
    assert r.status_code == 200
    assert r.json()["id"] == first["id"]
    assert client.get("/api/books/not-a-book").status_code == 404


def test_settings_report_presets_without_leaking_key(client):
    r = client.get("/api/settings/llm")
    assert r.status_code == 200
    data = r.json()
    assert "deepseek" in data["presets"]
    assert "api_key" not in data["settings"]
    assert data["can_edit"] is True  # 每个账号都能改自己的


def test_each_user_has_own_llm_settings():
    reg = TestClient(app)
    reg.post("/api/auth/register", json={"username": "third", "password": "secret123"})
    r = reg.post("/api/settings/llm", json={"provider": "deepseek", "api_key": "sk-third-secret"})
    assert r.status_code == 200
    assert r.json()["settings"]["has_key"] is True
    assert r.json()["settings"]["key_tail"] == "cret"
    assert r.json()["ready"] is True

    # 另一个账号看不到，也不会用到别人的 Key
    other = TestClient(app)
    other.post("/api/auth/register", json={"username": "fourth", "password": "secret123"})
    mine = other.get("/api/settings/llm").json()
    assert mine["settings"]["has_key"] is False
    assert mine["ready"] is False

    # 留空保存不会清掉已经存好的 Key
    reg.post("/api/settings/llm", json={"provider": "deepseek"})
    assert reg.get("/api/settings/llm").json()["settings"]["has_key"] is True


def test_wrong_book_is_private():
    a = TestClient(app)
    a.post("/api/auth/register", json={"username": "alice", "password": "secret123"})
    b = TestClient(app)
    b.post("/api/auth/register", json={"username": "bob", "password": "secret123"})
    uid_a = db.get_user_by_username("alice")["id"]
    db.add_wrong(uid_a, "b1", "c1", "第一章", "加法", {"stem": "1+1=?", "type": "fill"}, "1", "2", "")
    assert len(a.get("/api/wrongbook").json()["items"]) == 1
    assert b.get("/api/wrongbook").json()["items"] == []
    wid = a.get("/api/wrongbook").json()["items"][0]["id"]
    b.post(f"/api/wrongbook/{wid}/mastered")
    assert len(a.get("/api/wrongbook").json()["items"]) == 1


def test_index_and_favicon(anon):
    assert anon.get("/").status_code == 200
    assert anon.get("/favicon.svg").status_code == 200
