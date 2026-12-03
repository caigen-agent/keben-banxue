from __future__ import annotations

import base64
import hmac
import os
import re
import time

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import agent, books, catalog, db
from .auth import COOKIE_NAME, SESSION_DAYS, hash_password, new_token, verify_password
from .config import (PROVIDER_PRESETS, WEB_DIR, migrate_global_llm_to_admin,
                     update_user_llm, user_llm_settings)
from .llm import LLMError, NotConfigured, chat as llm_chat, current_settings

app = FastAPI(title="课本伴学", version="1.1")
db.init()
migrate_global_llm_to_admin()

ACCESS_USER = os.environ.get("KEBEN_ACCESS_USER", "keben")
ACCESS_PASSWORD = os.environ.get("KEBEN_ACCESS_PASSWORD", "")
INVITE_CODE = os.environ.get("KEBEN_INVITE_CODE", "")

USERNAME_RE = re.compile(r"[A-Za-z0-9_一-龥]{2,20}")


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


class NeedsLogin(Exception):
    pass


@app.exception_handler(NeedsLogin)
async def _needs_login(_: Request, exc: NeedsLogin):
    return JSONResponse({"error": "请先登录", "needs_login": True}, status_code=401)


@app.exception_handler(NotConfigured)
async def _not_configured(_: Request, exc: NotConfigured):
    return JSONResponse({"error": str(exc), "needs_setup": True}, status_code=409)


@app.exception_handler(LLMError)
async def _llm_error(_: Request, exc: LLMError):
    return JSONResponse({"error": str(exc)}, status_code=502)


@app.exception_handler(KeyError)
async def _key_error(_: Request, exc: KeyError):
    return JSONResponse({"error": str(exc).strip("'")}, status_code=404)


@app.exception_handler(StarletteHTTPException)
async def _http_error(_: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code,
                        headers=getattr(exc, "headers", None))


def current_user(request: Request) -> dict:
    token = request.cookies.get(COOKIE_NAME, "")
    user = db.session_user(token) if token else None
    if not user:
        raise NeedsLogin()
    return user


def _set_session(resp: Response, token: str, request: Request) -> None:
    resp.set_cookie(COOKIE_NAME, token, max_age=SESSION_DAYS * 86400, httponly=True,
                    samesite="lax", secure=request.url.scheme == "https", path="/")


# ---------- 登录与账号 ----------

class RegisterBody(BaseModel):
    username: str = Field(min_length=2, max_length=20)
    password: str = Field(min_length=6, max_length=64)
    nickname: str = ""
    invite_code: str = ""


@app.post("/api/auth/register")
def register(body: RegisterBody, request: Request):
    if INVITE_CODE and body.invite_code.strip() != INVITE_CODE:
        raise HTTPException(400, "邀请码不正确")
    username = body.username.strip()
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(400, "用户名可用中文、字母、数字、下划线，2–20 位")
    if db.get_user_by_username(username):
        raise HTTPException(409, "这个用户名已经被注册了")
    salt, digest = hash_password(body.password)
    role = "admin" if db.count_users() == 0 else "user"
    user = db.create_user(username, digest, salt, body.nickname.strip() or username, role)
    token = new_token()
    db.create_session(token, user["id"])
    resp = JSONResponse({"user": db.public_user(user)})
    _set_session(resp, token, request)
    return resp


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=64)


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request):
    user = db.get_user_by_username(body.username.strip())
    if not user or not verify_password(body.password, user["salt"], user["password_hash"]):
        raise HTTPException(400, "用户名或密码不对")
    token = new_token()
    db.create_session(token, user["id"])
    resp = JSONResponse({"user": db.public_user(user)})
    _set_session(resp, token, request)
    return resp


@app.post("/api/auth/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE_NAME, "")
    if token:
        db.delete_session(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@app.get("/api/auth/status")
def auth_status():
    """登录页需要的信息：是否要邀请码、有没有账号、数据存哪。不含任何用户数据。"""
    return {"invite_required": bool(INVITE_CODE), "registered": db.count_users() > 0,
            "storage": "postgres" if db.IS_PG else "sqlite"}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {"user": db.public_user(user)}


class PasswordBody(BaseModel):
    old_password: str = Field(min_length=1, max_length=64)
    new_password: str = Field(min_length=6, max_length=64)


@app.post("/api/auth/password")
def change_password(body: PasswordBody, request: Request, user: dict = Depends(current_user)):
    if not verify_password(body.old_password, user["salt"], user["password_hash"]):
        raise HTTPException(400, "原密码不对")
    salt, digest = hash_password(body.new_password)
    db.update_password(user["id"], digest, salt)
    db.delete_user_sessions(user["id"], keep=request.cookies.get(COOKIE_NAME, ""))
    return {"ok": True}


@app.get("/api/admin/users")
def admin_users(user: dict = Depends(current_user)):
    """管理员查看注册用户概况。不返回密码哈希、盐等敏感字段。"""
    if user["role"] != "admin":
        raise HTTPException(403, "只有管理员能查看用户列表")
    items = db.list_users()
    return {"items": items, "total": len(items)}


# ---------- 教材 ----------

@app.get("/api/bootstrap")
def bootstrap(user: dict = Depends(current_user)):
    profile = db.get_profile(user["id"])
    current = None
    if profile.get("current_book"):
        try:
            current = books.public_meta(profile["current_book"])
        except Exception:
            current = None
    return {
        "meta": catalog.meta(),
        "profile": profile,
        "user": db.public_user(user),
        "current_book": current,
        "stats": db.stats(user["id"]),
        "llm": user_llm_settings(user["id"]),
        "ready": current_settings(user["id"])["ready"],
        "invite_required": bool(INVITE_CODE),
    }


@app.get("/api/catalog")
def get_catalog(stage: str = "", subject: str = "", publisher: str = "",
                q: str = "", type: str = "textbook", limit: int = 300,
                user: dict = Depends(current_user)):
    items = catalog.search(stage, subject, publisher, q, type, min(limit, 500))
    slim = [{k: b.get(k, "") for k in ("id", "title", "stage", "subject", "publisher", "grade", "volume", "size", "split", "type")} for b in items]
    return {"items": slim, "total": len(slim)}


@app.get("/api/catalog/exams")
def get_exams(user: dict = Depends(current_user)):
    return {"groups": catalog.exam_groups()}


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


@app.get("/api/books/{book_id}")
def get_book(book_id: str, user: dict = Depends(current_user)):
    _book_or_404(book_id)
    return books.public_meta(book_id)


@app.post("/api/books/{book_id}/prepare")
def prepare_book(book_id: str, user: dict = Depends(current_user)):
    _book_or_404(book_id)
    return books.start_prepare(book_id)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user: dict = Depends(current_user)):
    job = books.job_status(job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    return job


@app.get("/api/books/{book_id}/chapters/{chapter_id}")
def get_chapter(book_id: str, chapter_id: str, user: dict = Depends(current_user)):
    got = books.chapter(book_id, chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在，或教材尚未准备")
    data, ch = got
    text = ch.pop("text")
    return {"book_id": book_id, "chapter": ch, "text": text[:20000], "page_count": data["page_count"]}


@app.get("/api/books/{book_id}/page/{page_no}")
def get_page(book_id: str, page_no: int, user: dict = Depends(current_user)):
    try:
        data = books.page_image(book_id, page_no)
    except FileNotFoundError as exc:
        raise HTTPException(409, str(exc)) from exc
    except IndexError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=604800"})


@app.get("/api/books/{book_id}/pdf")
def get_pdf(book_id: str, user: dict = Depends(current_user)):
    path = books.pdf_path(book_id)
    if not path.exists():
        raise HTTPException(409, "PDF 尚未下载")
    return FileResponse(path, media_type="application/pdf", filename=f"{book_id}.pdf")


# ---------- 学习记录 ----------

class ProfileBody(BaseModel):
    nickname: str | None = None
    grade: str | None = None
    current_book: str | None = None
    daily_goal: int | None = None


@app.post("/api/profile")
def set_profile(body: ProfileBody, user: dict = Depends(current_user)):
    return db.update_profile(user["id"], **{k: v for k, v in body.model_dump().items()
                                            if v is not None})


@app.get("/api/stats")
def get_stats(user: dict = Depends(current_user)):
    return db.stats(user["id"])


class QuizBody(BaseModel):
    book_id: str
    chapter_id: str
    count: int = Field(5, ge=1, le=20)
    types: list[str] = ["choice", "fill", "judge"]
    difficulty: int = Field(2, ge=1, le=3)


@app.post("/api/quiz")
def make_quiz(body: QuizBody, user: dict = Depends(current_user)):
    book = _ready_or_409(body.book_id)
    got = books.chapter(body.book_id, body.chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在")
    _, ch = got
    return agent.generate_quiz(book, ch, body.count, body.types, body.difficulty, user["id"])


class GradeBody(BaseModel):
    answers: dict[str, str]


@app.post("/api/quiz/{quiz_id}/grade")
def grade_quiz(quiz_id: str, body: GradeBody, user: dict = Depends(current_user)):
    quiz = db.get_quiz(quiz_id, user["id"])
    if not quiz:
        raise HTTPException(404, "这份练习不存在")
    return agent.grade_quiz(quiz, body.answers, user["id"])


class ChatBody(BaseModel):
    book_id: str
    chapter_id: str
    message: str = Field(min_length=1, max_length=2000)
    chat_id: str | None = None


@app.post("/api/chat")
def ask_teacher(body: ChatBody, user: dict = Depends(current_user)):
    book = _ready_or_409(body.book_id)
    got = books.chapter(body.book_id, body.chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在")
    _, ch = got
    if body.chat_id and not db.own_chat(user["id"], body.chat_id):
        raise HTTPException(404, "这段对话不存在")
    return agent.ask(book, ch, body.message.strip(), body.chat_id, user["id"])


class ExplainBody(BaseModel):
    book_id: str
    chapter_id: str


@app.post("/api/explain")
def explain(body: ExplainBody, user: dict = Depends(current_user)):
    book = _ready_or_409(body.book_id)
    got = books.chapter(body.book_id, body.chapter_id)
    if not got:
        raise HTTPException(404, "章节不存在")
    _, ch = got
    return agent.explain_chapter(book, ch, user["id"])


@app.get("/api/wrongbook")
def wrongbook(mastered: int = 0, user: dict = Depends(current_user)):
    return {"items": db.list_wrong(user["id"], mastered)}


@app.post("/api/wrongbook/{wid}/mastered")
def mastered(wid: int, user: dict = Depends(current_user)):
    db.mark_mastered(user["id"], wid)
    return {"ok": True}


@app.get("/api/settings/llm")
def get_llm_settings(user: dict = Depends(current_user)):
    """每个账号读自己的 AI 配置；Key 只回传尾号。"""
    return {"settings": user_llm_settings(user["id"]), "ready": current_settings(user["id"])["ready"],
            "presets": PROVIDER_PRESETS, "can_edit": True}


class LLMBody(BaseModel):
    provider: str | None = None
    kind: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


@app.post("/api/settings/llm")
def save_llm(body: LLMBody, user: dict = Depends(current_user)):
    """保存当前账号自己的模型配置和 Key，不影响其他账号。"""
    settings = update_user_llm(user["id"], body.provider, body.kind, body.base_url,
                               body.model, body.api_key)
    return {"settings": settings, "ready": current_settings(user["id"])["ready"]}


@app.post("/api/settings/llm/test")
def test_llm(user: dict = Depends(current_user)):
    """用当前账号自己的 Key 试连一次。"""
    t0 = time.time()
    resp = llm_chat([{"role": "user", "content": "只回复两个字：正常"}],
                    temperature=0, max_tokens=20, uid=user["id"])
    return {"ok": True, "reply": resp.content[:50], "ms": int((time.time() - t0) * 1000)}


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/favicon.svg")
def favicon():
    return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")
