from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

from .config import DATA_DIR

DB_FILE = DATA_DIR / "study.db"
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  nickname TEXT NOT NULL DEFAULT '同学',
  grade TEXT NOT NULL DEFAULT '',
  current_book TEXT NOT NULL DEFAULT '',
  daily_goal INTEGER NOT NULL DEFAULT 10,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz_sets (
  id TEXT PRIMARY KEY,
  book_id TEXT NOT NULL,
  chapter_id TEXT NOT NULL,
  chapter_title TEXT NOT NULL,
  questions TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  quiz_id TEXT NOT NULL,
  book_id TEXT NOT NULL,
  chapter_id TEXT NOT NULL,
  chapter_title TEXT NOT NULL,
  score INTEGER NOT NULL,
  total INTEGER NOT NULL,
  detail TEXT NOT NULL,
  answers TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wrong_book (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  book_id TEXT NOT NULL,
  chapter_id TEXT NOT NULL,
  chapter_title TEXT NOT NULL,
  knowledge_point TEXT NOT NULL,
  question TEXT NOT NULL,
  my_answer TEXT NOT NULL,
  correct_answer TEXT NOT NULL,
  explanation TEXT NOT NULL,
  mastered INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
  id TEXT PRIMARY KEY,
  book_id TEXT NOT NULL,
  chapter_id TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  book_id TEXT NOT NULL DEFAULT '',
  chapter_id TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_FILE)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init() -> None:
    with _lock, conn() as c:
        c.executescript(SCHEMA)
        row = c.execute("SELECT id FROM profile WHERE id=1").fetchone()
        if not row:
            c.execute("INSERT INTO profile(id, created_at) VALUES(1, ?)", (now(),))


def get_profile() -> dict:
    with conn() as c:
        row = c.execute("SELECT * FROM profile WHERE id=1").fetchone()
    return dict(row) if row else {"nickname": "同学", "grade": "", "current_book": "", "daily_goal": 10}


def update_profile(**fields) -> dict:
    allowed = {"nickname", "grade", "current_book", "daily_goal"}
    pairs = [(k, v) for k, v in fields.items() if k in allowed]
    if pairs:
        with _lock, conn() as c:
            c.execute(f"UPDATE profile SET {', '.join(k + '=?' for k, _ in pairs)} WHERE id=1",
                      [v for _, v in pairs])
    return get_profile()


def add_event(kind: str, book_id: str = "", chapter_id: str = "", detail: dict | None = None) -> None:
    with _lock, conn() as c:
        c.execute("INSERT INTO events(kind, book_id, chapter_id, detail, created_at) VALUES(?,?,?,?,?)",
                  (kind, book_id, chapter_id, json.dumps(detail or {}, ensure_ascii=False), now()))


def save_quiz(quiz_id: str, book_id: str, chapter_id: str, chapter_title: str, questions: list[dict]) -> None:
    with _lock, conn() as c:
        c.execute("INSERT OR REPLACE INTO quiz_sets(id, book_id, chapter_id, chapter_title, questions, created_at) "
                  "VALUES(?,?,?,?,?,?)",
                  (quiz_id, book_id, chapter_id, chapter_title,
                   json.dumps(questions, ensure_ascii=False), now()))


def get_quiz(quiz_id: str) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM quiz_sets WHERE id=?", (quiz_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["questions"] = json.loads(d["questions"])
    return d


def save_attempt(quiz_id: str, book_id: str, chapter_id: str, chapter_title: str,
                 score: int, total: int, detail: list[dict], answers: dict) -> int:
    with _lock, conn() as c:
        cur = c.execute(
            "INSERT INTO attempts(quiz_id, book_id, chapter_id, chapter_title, score, total, detail, answers, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (quiz_id, book_id, chapter_id, chapter_title, score, total,
             json.dumps(detail, ensure_ascii=False), json.dumps(answers, ensure_ascii=False), now()))
        return int(cur.lastrowid)


def add_wrong(book_id: str, chapter_id: str, chapter_title: str, kp: str, question: dict,
              my_answer: str, correct: str, explanation: str) -> None:
    payload = json.dumps(question, ensure_ascii=False)
    with _lock, conn() as c:
        # 同一道题重复做错时只保留一条，刷新答案和时间，不再堆出重复错题。
        rows = c.execute("SELECT id, question FROM wrong_book "
                         "WHERE book_id=? AND chapter_id=? AND mastered=0",
                         (book_id, chapter_id)).fetchall()
        for row in rows:
            try:
                if json.loads(row["question"]).get("stem") == question.get("stem"):
                    c.execute("UPDATE wrong_book SET knowledge_point=?, question=?, my_answer=?, "
                              "correct_answer=?, explanation=?, created_at=? WHERE id=?",
                              (kp, payload, my_answer, correct, explanation, now(), row["id"]))
                    return
            except (json.JSONDecodeError, TypeError):
                continue
        c.execute("INSERT INTO wrong_book(book_id, chapter_id, chapter_title, knowledge_point, question, "
                  "my_answer, correct_answer, explanation, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                  (book_id, chapter_id, chapter_title, kp, payload, my_answer, correct, explanation, now()))


def list_wrong(mastered: int = 0, limit: int = 100) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT * FROM wrong_book WHERE mastered=? ORDER BY id DESC LIMIT ?",
                         (mastered, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["question"] = json.loads(d["question"])
        out.append(d)
    return out


def mark_mastered(wid: int) -> None:
    with _lock, conn() as c:
        c.execute("UPDATE wrong_book SET mastered=1 WHERE id=?", (wid,))


def create_chat(chat_id: str, book_id: str, chapter_id: str) -> None:
    with _lock, conn() as c:
        c.execute("INSERT OR IGNORE INTO chats(id, book_id, chapter_id, created_at) VALUES(?,?,?,?)",
                  (chat_id, book_id, chapter_id, now()))


def add_chat_message(chat_id: str, role: str, content: str) -> None:
    with _lock, conn() as c:
        c.execute("INSERT INTO chat_messages(chat_id, role, content, created_at) VALUES(?,?,?,?)",
                  (chat_id, role, content, now()))


def chat_history(chat_id: str, limit: int = 20) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT role, content FROM chat_messages WHERE chat_id=? ORDER BY id DESC LIMIT ?",
                         (chat_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def stats() -> dict:
    today = date.today().isoformat()
    with conn() as c:
        total = c.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(score),0) s FROM attempts").fetchone()
        today_row = c.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(score),0) s "
                              "FROM attempts WHERE created_at LIKE ?", (today + "%",)).fetchone()
        streak_rows = c.execute("SELECT DISTINCT substr(created_at,1,10) d FROM attempts ORDER BY d DESC").fetchall()
        wrong = c.execute("SELECT COUNT(*) n FROM wrong_book WHERE mastered=0").fetchone()["n"]
        recent = c.execute("SELECT * FROM attempts ORDER BY id DESC LIMIT 5").fetchall()
        kp = c.execute("SELECT knowledge_point, COUNT(*) n FROM wrong_book WHERE mastered=0 "
                       "GROUP BY knowledge_point ORDER BY n DESC LIMIT 8").fetchall()
        week = c.execute(
            "SELECT substr(created_at,1,10) d, SUM(score) s, SUM(total) t FROM attempts "
            "WHERE created_at >= date('now','-6 day') GROUP BY d ORDER BY d").fetchall()
    days = [r["d"] for r in streak_rows]
    streak = 0
    cur = date.today()
    if days and days[0] != today:
        from datetime import timedelta
        cur = cur - timedelta(days=1)
    dset = set(days)
    from datetime import timedelta
    while cur.isoformat() in dset:
        streak += 1
        cur -= timedelta(days=1)
    return {
        "total_practice": total["t"],
        "total_correct": total["s"],
        "accuracy": round(total["s"] / total["t"] * 100) if total["t"] else 0,
        "today_practice": today_row["t"],
        "today_accuracy": round(today_row["s"] / today_row["t"] * 100) if today_row["t"] else 0,
        "today_sets": today_row["n"],
        "streak": streak,
        "wrong_count": wrong,
        "recent": [dict(r) for r in recent],
        "weak_points": [dict(r) for r in kp],
        "week": [{"date": r["d"], "score": r["s"] or 0, "total": r["t"] or 0} for r in week],
    }
