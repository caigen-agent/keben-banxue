from __future__ import annotations

import base64
import hmac
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, books, catalog, db
from .config import PROVIDER_PRESETS, WEB_DIR, llm_settings, update_llm
from .llm import LLMError, NotConfigured, chat as llm_chat, current_settings

app = FastAPI(title="课本伴学", version="1.0")
db.init()

ACCESS_USER = os.environ.get("KEBEN_ACCESS_USER", "keben")
ACCESS_PASSWORD = os.environ.get("KEBEN_ACCESS_PASSWORD", "")


@app.middleware("http")
async def require_access(request: Request, call_next):
    """设了 KEBEN_ACCESS_PASSWORD 就启用 Basic Auth，方便把服务临时暴露到公网。"""
    if not ACCESS_PASSWORD:
        return await call_next(request)
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            raw = base64.b64decode(header[6:]).decode("utf-8")
            user, _, password = raw.partition(":")
            if user == ACCESS_USER and hmac.compare_digest(password, ACCESS_PASSWORD):
                return await call_next(request)
        except (ValueError, UnicodeDecodeError):
            pass
    return Response("需要访问密码", status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="Keben"'})


@app.exception_handler(NotConfigured)
async def _not_configured(_: Request, exc: NotConfigured):
    return JSONResponse({"error": str(exc), "needs_setup": True}, status_code=409)


@app.exception_handler(LLMError)
async def _llm_error(_: Request, exc: LLMError):
    return JSONResponse({"error": str(exc)}, status_code=502)


@app.exception_handler(KeyError)
async def _key_error(_: Request, exc: KeyError):
    return JSONResponse({"error": str(exc).strip("'")}, status_code=404)


def _book_or_404(book_id: str) -> dict:
    book = catalog.get(book_id)
    if not book:
        raise HTTPException(404, "教材不存在")
    return book


def _ready_or_409(book_id: str) -> dict:
    book = _book_or_404(book_id)
    if not books.is_ready(book_id):
        raise HTTPException(409, "教材还没准备好，请先点「准备教材」")
    return book


@app.get("/api/bootstrap")
def bootstrap():
    profile = db.get_profile()
    current = None
    if profile.get("current_book"):
        try:
            current = books.public_meta(profile["current_book"])
        except Exception:
            current = None
    return {
        "meta": catalog.meta(),
        "profile": profile,
        "current_book": current,
        "stats": db.stats(),
        "llm": llm_settings(),
        "ready": current_settings()["ready"],
    }


@app.get("/api/catalog")
def get_catalog(stage: str = "", subject: str = "", publisher: str = "",
                q: str = "", type: str = "textbook", limit: int = 300):
    items = catalog.search(stage, subject, publisher, q, type, min(limit, 500))
    slim = [{k: b.get(k, "") for k in ("id", "title", "stage", "subject", "publisher", "grade", "volume", "size", "split", "type")} for b in items]
    return {"items": slim, "total": len(slim)}


@app.get("/api/catalog/exams")
def get_exams():
    return {"groups": catalog.exam_groups()}


@app.get("/api/books/{book_id}")
def get_book(book_id: str):
    _book_or_404(book_id)
    return books.public_meta(book_id)


class PrepareBody(BaseModel):
    pass


@app.post("/api/books/{book_id}/prepare")
def prepare_book(book_id: str):
    _book_or_404(book_id)
    return books.start_prepare(book_id)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = books.job_status(job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    return job


@app.get("/api/books/{book_id}/chapters/{chapter_id}")
def get_chapter(book_id: str, chapter_id: str):
    got = books.chapter(book_id, chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在，或教材尚未准备")
    data, ch = got
    text = ch.pop("text")
    return {"book_id": book_id, "chapter": ch, "text": text[:20000], "page_count": data["page_count"]}


@app.get("/api/books/{book_id}/page/{page_no}")
def get_page(book_id: str, page_no: int):
    try:
        data = books.page_image(book_id, page_no)
    except FileNotFoundError as exc:
        raise HTTPException(409, str(exc)) from exc
    except IndexError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=604800"})


@app.get("/api/books/{book_id}/pdf")
def get_pdf(book_id: str):
    path = books.pdf_path(book_id)
    if not path.exists():
        raise HTTPException(409, "PDF 尚未下载")
    return FileResponse(path, media_type="application/pdf", filename=f"{book_id}.pdf")


class ProfileBody(BaseModel):
    nickname: str | None = None
    grade: str | None = None
    current_book: str | None = None
    daily_goal: int | None = None


@app.post("/api/profile")
def set_profile(body: ProfileBody):
    return db.update_profile(**{k: v for k, v in body.model_dump().items() if v is not None})


@app.get("/api/stats")
def get_stats():
    return db.stats()


class QuizBody(BaseModel):
    book_id: str
    chapter_id: str
    count: int = Field(5, ge=1, le=20)
    types: list[str] = ["choice", "fill", "judge"]
    difficulty: int = Field(2, ge=1, le=3)


@app.post("/api/quiz")
def make_quiz(body: QuizBody):
    book = _ready_or_409(body.book_id)
    got = books.chapter(body.book_id, body.chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在")
    _, ch = got
    return agent.generate_quiz(book, ch, body.count, body.types, body.difficulty)


class GradeBody(BaseModel):
    answers: dict[str, str]


@app.post("/api/quiz/{quiz_id}/grade")
def grade_quiz(quiz_id: str, body: GradeBody):
    quiz = db.get_quiz(quiz_id)
    if not quiz:
        raise HTTPException(404, "这份练习不存在")
    return agent.grade_quiz(quiz, body.answers)


class ChatBody(BaseModel):
    book_id: str
    chapter_id: str
    message: str = Field(min_length=1, max_length=2000)
    chat_id: str | None = None


@app.post("/api/chat")
def ask_teacher(body: ChatBody):
    book = _ready_or_409(body.book_id)
    got = books.chapter(body.book_id, body.chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在")
    _, ch = got
    return agent.ask(book, ch, body.message.strip(), body.chat_id)


class ExplainBody(BaseModel):
    book_id: str
    chapter_id: str


@app.post("/api/explain")
def explain(body: ExplainBody):
    book = _ready_or_409(body.book_id)
    got = books.chapter(body.book_id, body.chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在")
    _, ch = got
    return agent.explain_chapter(book, ch)


@app.get("/api/wrongbook")
def wrongbook(mastered: int = 0):
    return {"items": db.list_wrong(mastered)}


@app.post("/api/wrongbook/{wid}/mastered")
def mastered(wid: int):
    db.mark_mastered(wid)
    return {"ok": True}


@app.get("/api/settings/llm")
def get_llm_settings():
    return {"settings": llm_settings(), "ready": current_settings()["ready"],
            "presets": PROVIDER_PRESETS}


class LLMBody(BaseModel):
    provider: str | None = None
    kind: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


@app.post("/api/settings/llm")
def save_llm(body: LLMBody):
    settings = update_llm(body.provider, body.kind, body.base_url, body.model, body.api_key)
    return {"settings": settings, "ready": current_settings()["ready"]}


@app.post("/api/settings/llm/test")
def test_llm():
    t0 = time.time()
    resp = llm_chat([{"role": "user", "content": "只回复两个字：正常"}], temperature=0, max_tokens=20)
    return {"ok": True, "reply": resp.content[:50], "ms": int((time.time() - t0) * 1000)}


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/favicon.svg")
def favicon():
    return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")
