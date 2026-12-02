from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import DATA_DIR

DB_FILE = DATA_DIR / "study.db"
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  salt TEXT NOT NULL,
  nickname TEXT NOT NULL DEFAULT '同学',
  grade TEXT NOT NULL DEFAULT '',
  current_book TEXT NOT NULL DEFAULT '',
  daily_goal INTEGER NOT NULL DEFAULT 10,
  role TEXT NOT NULL DEFAULT 'user',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz_sets (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL DEFAULT 0,
  book_id TEXT NOT NULL,
  chapter_id TEXT NOT NULL,
  chapter_title TEXT NOT NULL,
  questions TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL DEFAULT 0,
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
  user_id INTEGER NOT NULL DEFAULT 0,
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
  user_id INTEGER NOT NULL DEFAULT 0,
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
  user_id INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL,
  book_id TEXT NOT NULL DEFAULT '',
  chapter_id TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
"""

# 老库升级：给历史表补 user_id 列（0 表示升级前的数据，不归属任何账号）。
MIGRATIONS = [
    ("quiz_sets", "user_id", "INTEGER NOT NULL DEFAULT 0"),
    ("attempts", "user_id", "INTEGER NOT NULL DEFAULT 0"),
    ("wrong_book", "user_id", "INTEGER NOT NULL DEFAULT 0"),
    ("chats", "user_id", "INTEGER NOT NULL DEFAULT 0"),
    ("events", "user_id", "INTEGER NOT NULL DEFAULT 0"),
]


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
        for table, column, decl in MIGRATIONS:
            cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
            if column not in cols:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        c.execute("CREATE INDEX IF NOT EXISTS idx_attempts_user ON attempts(user_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_wrong_user ON wrong_book(user_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")


# ---------- 账号与会话 ----------

def create_user(username: str, password_hash: str, salt: str, nickname: str,
                role: str = "user") -> dict:
    with _lock, conn() as c:
        cur = c.execute(
            "INSERT INTO users(username, password_hash, salt, nickname, role, created_at) "
            "VALUES(?,?,?,?,?,?)",
            (username, password_hash, salt, nickname or "同学", role, now()))
        uid = int(cur.lastrowid)
    return get_user_by_id(uid)


def get_user_by_username(username: str) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return dict(row) if row else None


def get_user_by_id(uid: int) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    return dict(row) if row else None


def count_users() -> int:
    with conn() as c:
        return int(c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"])


def update_password(uid: int, password_hash: str, salt: str) -> None:
    with _lock, conn() as c:
        c.execute("UPDATE users SET password_hash=?, salt=? WHERE id=?",
                  (password_hash, salt, uid))


def create_session(token: str, uid: int, days: int = 30) -> None:
    expires = (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")
    with _lock, conn() as c:
        c.execute("INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES(?,?,?,?)",
                  (token, uid, now(), expires))


def session_user(token: str) -> dict | None:
    if not token:
        return None
    with conn() as c:
        row = c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
                        "WHERE s.token=? AND s.expires_at > ?", (token, now())).fetchone()
    return dict(row) if row else None


def delete_session(token: str) -> None:
    with _lock, conn() as c:
        c.execute("DELETE FROM sessions WHERE token=?", (token,))


def delete_user_sessions(uid: int, keep: str = "") -> None:
    with _lock, conn() as c:
        c.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (uid, keep))


# ---------- 个人资料 ----------

PROFILE_FIELDS = ("nickname", "grade", "current_book", "daily_goal")


def public_user(user: dict | None) -> dict:
    if not user:
        return {}
    return {k: user.get(k, "") for k in PROFILE_FIELDS} | {
        "username": user.get("username", ""),
        "role": user.get("role", "user"),
    }


def get_profile(uid: int) -> dict:
    user = get_user_by_id(uid)
    return public_user(user)


def update_profile(uid: int, **fields) -> dict:
    pairs = [(k, v) for k, v in fields.items() if k in PROFILE_FIELDS]
    if pairs:
        with _lock, conn() as c:
            c.execute(f"UPDATE users SET {', '.join(k + '=?' for k, _ in pairs)} WHERE id=?",
                      [v for _, v in pairs] + [uid])
    return get_profile(uid)


# ---------- 学习记录 ----------

def add_event(uid: int, kind: str, book_id: str = "", chapter_id: str = "",
              detail: dict | None = None) -> None:
    with _lock, conn() as c:
        c.execute("INSERT INTO events(user_id, kind, book_id, chapter_id, detail, created_at) "
                  "VALUES(?,?,?,?,?,?)",
                  (uid, kind, book_id, chapter_id,
                   json.dumps(detail or {}, ensure_ascii=False), now()))


def save_quiz(uid: int, quiz_id: str, book_id: str, chapter_id: str, chapter_title: str,
              questions: list[dict]) -> None:
    with _lock, conn() as c:
        c.execute("INSERT OR REPLACE INTO quiz_sets(id, user_id, book_id, chapter_id, chapter_title, "
                  "questions, created_at) VALUES(?,?,?,?,?,?,?)",
                  (quiz_id, uid, book_id, chapter_id, chapter_title,
                   json.dumps(questions, ensure_ascii=False), now()))


def get_quiz(quiz_id: str, uid: int) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM quiz_sets WHERE id=? AND user_id=?",
                        (quiz_id, uid)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["questions"] = json.loads(d["questions"])
    return d


def save_attempt(uid: int, quiz_id: str, book_id: str, chapter_id: str, chapter_title: str,
                 score: int, total: int, detail: list[dict], answers: dict) -> int:
    with _lock, conn() as c:
        cur = c.execute(
            "INSERT INTO attempts(user_id, quiz_id, book_id, chapter_id, chapter_title, score, total, "
            "detail, answers, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (uid, quiz_id, book_id, chapter_id, chapter_title, score, total,
             json.dumps(detail, ensure_ascii=False), json.dumps(answers, ensure_ascii=False), now()))
        return int(cur.lastrowid)


def add_wrong(uid: int, book_id: str, chapter_id: str, chapter_title: str, kp: str,
              question: dict, my_answer: str, correct: str, explanation: str) -> None:
    payload = json.dumps(question, ensure_ascii=False)
    with _lock, conn() as c:
        # 同一道题重复做错时只保留一条，刷新答案和时间，不再堆出重复错题。
        rows = c.execute("SELECT id, question FROM wrong_book "
                         "WHERE user_id=? AND book_id=? AND chapter_id=? AND mastered=0",
                         (uid, book_id, chapter_id)).fetchall()
        for row in rows:
            try:
                if json.loads(row["question"]).get("stem") == question.get("stem"):
                    c.execute("UPDATE wrong_book SET knowledge_point=?, question=?, my_answer=?, "
                              "correct_answer=?, explanation=?, created_at=? WHERE id=?",
                              (kp, payload, my_answer, correct, explanation, now(), row["id"]))
                    return
            except (json.JSONDecodeError, TypeError):
                continue
        c.execute("INSERT INTO wrong_book(user_id, book_id, chapter_id, chapter_title, knowledge_point, "
                  "question, my_answer, correct_answer, explanation, created_at) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (uid, book_id, chapter_id, chapter_title, kp, payload, my_answer, correct,
                   explanation, now()))


def list_wrong(uid: int, mastered: int = 0, limit: int = 100) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT * FROM wrong_book WHERE user_id=? AND mastered=? "
                         "ORDER BY id DESC LIMIT ?", (uid, mastered, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["question"] = json.loads(d["question"])
        out.append(d)
    return out


def mark_mastered(uid: int, wid: int) -> None:
    with _lock, conn() as c:
        c.execute("UPDATE wrong_book SET mastered=1 WHERE id=? AND user_id=?", (wid, uid))


def create_chat(uid: int, chat_id: str, book_id: str, chapter_id: str) -> None:
    with _lock, conn() as c:
        c.execute("INSERT OR IGNORE INTO chats(id, user_id, book_id, chapter_id, created_at) "
                  "VALUES(?,?,?,?,?)", (chat_id, uid, book_id, chapter_id, now()))


def own_chat(uid: int, chat_id: str) -> bool:
    with conn() as c:
        row = c.execute("SELECT id FROM chats WHERE id=? AND user_id=?", (chat_id, uid)).fetchone()
    return bool(row)


def add_chat_message(chat_id: str, role: str, content: str) -> None:
    with _lock, conn() as c:
        c.execute("INSERT INTO chat_messages(chat_id, role, content, created_at) VALUES(?,?,?,?)",
                  (chat_id, role, content, now()))


def chat_history(chat_id: str, uid: int, limit: int = 20) -> list[dict]:
    if not own_chat(uid, chat_id):
        return []
    with conn() as c:
        rows = c.execute("SELECT role, content FROM chat_messages WHERE chat_id=? "
                         "ORDER BY id DESC LIMIT ?", (chat_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def stats(uid: int) -> dict:
    today = date.today().isoformat()
    with conn() as c:
        total = c.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(score),0) s "
                          "FROM attempts WHERE user_id=?", (uid,)).fetchone()
        today_row = c.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(score),0) s "
                              "FROM attempts WHERE user_id=? AND created_at LIKE ?",
                              (uid, today + "%")).fetchone()
        streak_rows = c.execute("SELECT DISTINCT substr(created_at,1,10) d FROM attempts "
                                "WHERE user_id=? ORDER BY d DESC", (uid,)).fetchall()
        wrong = c.execute("SELECT COUNT(*) n FROM wrong_book WHERE user_id=? AND mastered=0",
                          (uid,)).fetchone()["n"]
        recent = c.execute("SELECT * FROM attempts WHERE user_id=? ORDER BY id DESC LIMIT 5",
                           (uid,)).fetchall()
        kp = c.execute("SELECT knowledge_point, COUNT(*) n FROM wrong_book "
                       "WHERE user_id=? AND mastered=0 GROUP BY knowledge_point "
                       "ORDER BY n DESC LIMIT 8", (uid,)).fetchall()
        week = c.execute(
            "SELECT substr(created_at,1,10) d, SUM(score) s, SUM(total) t FROM attempts "
            "WHERE user_id=? AND created_at >= date('now','-6 day') GROUP BY d ORDER BY d",
            (uid,)).fetchall()
    days = [r["d"] for r in streak_rows]
    streak = 0
    cur = date.today()
    if days and days[0] != today:
        cur = cur - timedelta(days=1)
    dset = set(days)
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
