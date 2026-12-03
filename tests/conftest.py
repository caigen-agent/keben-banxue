from app import db

TABLES = ("users", "sessions", "quiz_sets", "attempts", "wrong_book",
          "chats", "chat_messages", "events", "settings", "user_llm")


def reset_pg() -> None:
    """Postgres 下测试共用一个库，每个用例前清空；SQLite 用临时文件，不用管。"""
    if db.IS_PG:
        with db.conn() as c:
            c.execute("TRUNCATE " + ", ".join(TABLES))
