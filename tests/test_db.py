from app import auth, db

from conftest import reset_pg


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "study.db")
    db.init()
    reset_pg()


def test_wrong_book_does_not_duplicate_same_question(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    q = {"stem": "3/4 × 8 的结果是？", "type": "choice", "options": ["A. 3", "B. 6"]}
    db.add_wrong(0, "b1", "c1", "第一章", "分数乘法", q, "A", "B", "3×8=24")
    db.add_wrong(0, "b1", "c1", "第一章", "分数乘法", q, "A", "B", "3×8=24")
    items = db.list_wrong(0)
    assert len(items) == 1
    assert items[0]["question"]["stem"] == q["stem"]


def test_mastered_wrong_is_not_reused(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    q = {"stem": "1/2 × 5 = ?", "type": "fill", "options": []}
    db.add_wrong(0, "b1", "c1", "第一章", "分数乘法", q, "2/5", "5/2", "")
    db.mark_mastered(0, db.list_wrong(0)[0]["id"])
    db.add_wrong(0, "b1", "c1", "第一章", "分数乘法", q, "2/5", "5/2", "")
    assert len(db.list_wrong(0)) == 1
    assert len(db.list_wrong(0, mastered=1)) == 1


def test_study_data_is_isolated_between_users(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    a = _add_user("小明")
    b = _add_user("小红")
    q = {"stem": "5+5=?", "type": "fill", "options": []}
    db.add_wrong(a, "b1", "c1", "第一章", "加法", q, "10", "10", "")
    db.save_attempt(a, "q1", "b1", "c1", "第一章", 1, 1, [], {"1": "10"})
    assert len(db.list_wrong(a)) == 1
    assert db.list_wrong(b) == []
    assert db.stats(a)["total_practice"] == 1
    assert db.stats(b)["total_practice"] == 0
    # 别人的错题不能被他标记
    wid = db.list_wrong(a)[0]["id"]
    db.mark_mastered(b, wid)
    assert len(db.list_wrong(a, mastered=0)) == 1


def test_quiz_and_chat_are_owned_by_user(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    a = _add_user("小明")
    b = _add_user("小红")
    db.save_quiz(a, "qabc", "b1", "c1", "第一章", [{"id": 1}])
    assert db.get_quiz("qabc", a) is not None
    assert db.get_quiz("qabc", b) is None
    db.create_chat(a, "chat1", "b1", "c1")
    assert db.own_chat(a, "chat1")
    assert not db.own_chat(b, "chat1")
    assert db.chat_history("chat1", b) == []


def test_register_login_session_and_password_change(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    salt, digest = auth.hash_password("secret123")
    user = db.create_user("xiaoming", digest, salt, "小明", "admin")
    assert user["role"] == "admin"
    assert db.count_users() == 1
    assert db.get_user_by_username("xiaoming")["nickname"] == "小明"

    token = auth.new_token()
    db.create_session(token, user["id"])
    assert db.session_user(token)["username"] == "xiaoming"

    # 改密码后旧会话失效（保留当前会话）
    salt2, digest2 = auth.hash_password("newpass456")
    db.update_password(user["id"], digest2, salt2)
    db.delete_user_sessions(user["id"], keep=token)
    assert db.session_user(token) is not None
    fresh = db.get_user_by_username("xiaoming")
    assert auth.verify_password("newpass456", fresh["salt"], fresh["password_hash"])
    assert not auth.verify_password("secret123", fresh["salt"], fresh["password_hash"])

    db.delete_session(token)
    assert db.session_user(token) is None


def test_expired_session_is_rejected(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    salt, digest = auth.hash_password("secret123")
    user = db.create_user("xiaoming", digest, salt, "小明")
    token = auth.new_token()
    db.create_session(token, user["id"], days=-1)
    assert db.session_user(token) is None


def test_profile_updates(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    salt, digest = auth.hash_password("secret123")
    user = db.create_user("xiaoming", digest, salt, "小明")
    p = db.update_profile(user["id"], nickname="明明", grade="七年级", daily_goal=15)
    assert p["nickname"] == "明明"
    assert p["grade"] == "七年级"
    assert p["daily_goal"] == 15
    assert "password_hash" not in p and "salt" not in p


def test_user_llm_is_isolated_per_account(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    a = _add_user("小明")
    b = _add_user("小红")
    db.save_user_llm(a, {"provider": "deepseek", "kind": "openai",
                         "base_url": "https://api.deepseek.com",
                         "model": "deepseek-chat", "api_key": "sk-a"})
    assert db.get_user_llm(a)["api_key"] == "sk-a"
    assert db.get_user_llm(b) is None


def test_legacy_global_llm_migrates_to_admin_once(tmp_path, monkeypatch):
    from app.config import migrate_global_llm_to_admin

    _fresh(tmp_path, monkeypatch)
    salt, digest = auth.hash_password("secret123")
    admin = db.create_user("admin1", digest, salt, "管理员", "admin")
    db.set_meta("llm", '{"provider":"deepseek","kind":"openai",'
                       '"base_url":"https://api.deepseek.com","model":"deepseek-chat",'
                       '"api_key":"sk-legacy"}')
    migrate_global_llm_to_admin()
    row = db.get_user_llm(admin["id"])
    assert row and row["api_key"] == "sk-legacy"

    # 已经有个人配置后不再重复迁移，也不覆盖
    db.save_user_llm(admin["id"], {**row, "api_key": "sk-new"})
    migrate_global_llm_to_admin()
    assert db.get_user_llm(admin["id"])["api_key"] == "sk-new"


def test_meta_setting_roundtrip(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    assert db.get_meta("llm") is None
    db.set_meta("llm", '{"provider": "deepseek"}')
    assert db.get_meta("llm") == '{"provider": "deepseek"}'
    db.set_meta("llm", '{"provider": "qwen"}')
    assert db.get_meta("llm") == '{"provider": "qwen"}'


def _add_user(name: str) -> int:
    salt, digest = auth.hash_password("secret123")
    return db.create_user(name, digest, salt, name)["id"]
