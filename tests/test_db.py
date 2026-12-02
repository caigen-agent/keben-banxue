from app import db


def test_wrong_book_does_not_duplicate_same_question(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "study.db")
    db.init()
    q = {"stem": "3/4 × 8 的结果是？", "type": "choice", "options": ["A. 3", "B. 6"]}
    db.add_wrong("b1", "c1", "第一章", "分数乘法", q, "A", "B", "3×8=24")
    db.add_wrong("b1", "c1", "第一章", "分数乘法", q, "A", "B", "3×8=24")
    items = db.list_wrong()
    assert len(items) == 1
    assert items[0]["question"]["stem"] == q["stem"]


def test_mastered_wrong_is_not_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "study.db")
    db.init()
    q = {"stem": "1/2 × 5 = ?", "type": "fill", "options": []}
    db.add_wrong("b1", "c1", "第一章", "分数乘法", q, "2/5", "5/2", "")
    db.mark_mastered(db.list_wrong()[0]["id"])
    db.add_wrong("b1", "c1", "第一章", "分数乘法", q, "2/5", "5/2", "")
    assert len(db.list_wrong()) == 1
    assert len(db.list_wrong(mastered=1)) == 1
