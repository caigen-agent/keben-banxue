from app import agent, db


def _quiz():
    return {
        "id": "qtest", "book_id": "b1", "chapter_id": "c1", "chapter_title": "测试章节",
        "questions": [
            {"id": 1, "type": "choice", "stem": "1+1=?", "options": ["A. 1", "B. 2", "C. 3", "D. 4"],
             "answer": "B", "explanation": "基础加法", "knowledge_point": "加法"},
            {"id": 2, "type": "judge", "stem": "0 是自然数。", "options": [],
             "answer": "对", "explanation": "自然数从 0 开始", "knowledge_point": "自然数"},
            {"id": 3, "type": "fill", "stem": "3 的平方是____。", "options": [],
             "answer": "9", "explanation": "3×3=9", "knowledge_point": "平方"},
            {"id": 4, "type": "short", "stem": "说说你的思路。", "options": [],
             "answer": "先算乘法再算加法", "explanation": "运算顺序", "knowledge_point": "运算顺序"},
        ],
    }


def test_normalize_questions_filters_and_renumbers():
    raw = [
        {"type": "choice", "stem": "选一个", "options": ["A. 对", "B. 错"], "answer": "A", "knowledge_point": "x" * 40},
        {"type": "choice", "stem": "没有选项", "options": [], "answer": "A"},
        {"type": "judge", "stem": "天空是蓝的", "options": [], "answer": "对"},
        {"type": "weird", "stem": "会被当作选择题", "options": ["A. 1", "B. 2"], "answer": "B"},
    ]
    out = agent._normalize_questions(raw)
    assert len(out) == 3
    assert [q["id"] for q in out] == [1, 2, 3]
    assert len(out[0]["knowledge_point"]) <= 20


def test_choice_letter_and_judge_normalization():
    opts = ["A. 苹果", "B. 梨"]
    assert agent._choice_letter("B", opts) == "B"
    assert agent._choice_letter("b", opts) == "B"
    assert agent._choice_letter("苹果", opts) == "A"
    assert agent._norm_judge("正确") == "对"
    assert agent._norm_judge("×") == "错"


def test_grade_quiz_objective_and_ai(monkeypatch):
    saved = {}
    monkeypatch.setattr(db, "save_attempt", lambda *a, **k: saved.update(attempt=a))
    monkeypatch.setattr(db, "add_wrong", lambda *a, **k: saved.update(wrong=True))
    monkeypatch.setattr(agent, "_ai_grade", lambda quiz, questions, answers, uid=0: {
        4: {"correct": True, "feedback": "思路正确"},
    })
    result = agent.grade_quiz(_quiz(), {"1": "B", "2": "对", "3": "9", "4": "先乘后加"})
    assert result["score"] == 4
    assert result["accuracy"] == 100
    assert result["weak_points"] == []
    assert saved.get("attempt")


def test_grade_quiz_collects_wrong_points(monkeypatch):
    captured = []
    monkeypatch.setattr(db, "save_attempt", lambda *a, **k: None)
    monkeypatch.setattr(db, "add_wrong", lambda *a, **k: captured.append(a))
    monkeypatch.setattr(agent, "_ai_grade", lambda quiz, questions, answers, uid=0: {
        4: {"correct": False, "feedback": "漏了步骤"},
    })
    result = agent.grade_quiz(_quiz(), {"1": "A", "2": "错", "3": "6", "4": "不知道"})
    assert result["score"] == 0
    assert set(result["weak_points"]) == {"加法", "自然数", "平方", "运算顺序"}
    assert len(captured) == 4
