from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import fitz
import httpx

from . import catalog
from .config import BOOK_DIR, DOWNLOAD_DIR, EXTRACT_DIR, PAGE_DIR

_executor = ThreadPoolExecutor(max_workers=2)
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_local_locks: dict[str, threading.Lock] = {}
_local_lock_guard = threading.Lock()

CHUNK = 1024 * 256


def _book_lock(book_id: str) -> threading.Lock:
    with _local_lock_guard:
        return _local_locks.setdefault(book_id, threading.Lock())


def pdf_path(book_id: str):
    return BOOK_DIR / f"{book_id}.pdf"


def extract_path(book_id: str):
    return EXTRACT_DIR / f"{book_id}.json"


def job_status(job_id: str) -> dict | None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def _update(job_id: str, **kw) -> None:
    with _jobs_lock:
        if job_id in _jobs:
            _jobs[job_id].update(kw)


def start_prepare(book_id: str) -> dict:
    book = catalog.get(book_id)
    if not book:
        raise KeyError("教材不存在")
    if extract_path(book_id).exists():
        return {"id": "ready-" + book_id, "status": "done", "progress": 100,
                "message": "教材已就绪", "book_id": book_id}
    with _jobs_lock:
        for j in _jobs.values():
            if j["book_id"] == book_id and j["status"] in ("queued", "running"):
                return dict(j)
    job_id = f"job{int(time.time() * 1000)}"
    job = {"id": job_id, "book_id": book_id, "title": book["title"],
           "status": "queued", "progress": 0, "message": "排队中", "error": ""}
    with _jobs_lock:
        _jobs[job_id] = job
    _executor.submit(_run_prepare, job_id, book)
    return dict(job)


def _run_prepare(job_id: str, book: dict) -> None:
    _update(job_id, status="running", message="连接教材库…", progress=2)
    try:
        with _book_lock(book["id"]):
            if not pdf_path(book["id"]).exists():
                _download(book, job_id)
            _update(job_id, message="抽取文字和目录…", progress=80)
            data = extract_book(book)
        _update(job_id, status="done", progress=100,
                message=f"就绪：{len(data['chapters'])} 个章节，共 {data['page_count']} 页")
    except Exception as exc:  # noqa: BLE001
        _update(job_id, status="error", message="准备失败", error=str(exc)[:300], progress=0)


def _download(book: dict, job_id: str) -> None:
    urls = book.get("part_urls") or [book["url"]]
    total = sum(book.get("sizes") or []) or book.get("size") or 0
    parts_dir = DOWNLOAD_DIR / book["id"]
    parts_dir.mkdir(parents=True, exist_ok=True)
    got = 0
    headers = {"User-Agent": "Mozilla/5.0 keben-banxue/1.0"}
    with httpx.Client(timeout=httpx.Timeout(120.0, connect=30.0), follow_redirects=True, headers=headers) as client:
        for idx, url in enumerate(urls):
            target = parts_dir / f"part{idx:03d}"
            if target.exists() and target.stat().st_size > 0:
                got += target.stat().st_size
                continue
            _update(job_id, message=f"下载教材 {idx + 1}/{len(urls)}…",
                    progress=5 + int(70 * (got / total if total else idx / len(urls))))
            try:
                with client.stream("GET", url) as resp:
                    if resp.status_code >= 400:
                        raise RuntimeError(f"下载失败（HTTP {resp.status_code}）。检查网络，或稍后重试。")
                    with open(target, "wb") as f:
                        for chunk in resp.iter_bytes(CHUNK):
                            f.write(chunk)
                            got += len(chunk)
                            if total:
                                _update(job_id, progress=min(75, 5 + int(70 * got / total)))
            except httpx.HTTPError as exc:
                raise RuntimeError(f"网络中断：{exc}. 教材库在 GitHub，若访问不稳定请稍后重试。") from exc
    merged = pdf_path(book["id"])
    tmp = merged.with_suffix(".tmp")
    with open(tmp, "wb") as out:
        for idx in range(len(urls)):
            with open(parts_dir / f"part{idx:03d}", "rb") as f:
                while True:
                    buf = f.read(CHUNK * 4)
                    if not buf:
                        break
                    out.write(buf)
    with open(tmp, "rb") as f:
        if f.read(5) != b"%PDF-":
            os.remove(tmp)
            raise RuntimeError("下载到的文件不是 PDF，可能被网络拦截，请稍后重试。")
    tmp.replace(merged)
    for f in parts_dir.glob("part*"):
        f.unlink(missing_ok=True)
    parts_dir.rmdir()


# ---------- 抽取 ----------

def _norm_text(text: str) -> str:
    text = text.replace(" ", " ").replace("　", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _compact(s: str) -> str:
    return re.sub(r"[\s·•.…\-—_:：,，、0-9０-９]+", "", s).lower()


TOC_LINE = re.compile(
    r"^\s*(?P<title>(?:第?[一二三四五六七八九十百零〇\d]+[单元章节讲课篇]|[一二三四五六七八九十]+[、.．]|\d+[、.．]|[（(]?\d+[）)]?).{2,60}?)"
    r"[\s.·…⋯⋯\-—]{1,}?(?P<page>\d{1,3})\s*$"
)


def _parse_toc_lines(text: str) -> list[dict]:
    entries = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or len(line) < 3:
            continue
        m = TOC_LINE.match(line)
        if not m:
            continue
        title = re.sub(r"[\s.·…⋯⋯\-—]+$", "", m.group("title")).strip()
        page = int(m.group("page"))
        if not (1 <= page <= 400) or len(title) < 2:
            continue
        if re.fullmatch(r"[\d\s.]+", title):
            continue
        # 目录页自身常见噪声
        if any(x in title for x in ("目录", "教材", "书名", "主编", "定价")):
            continue
        entries.append({"title": title, "printed": page})
    # 去掉明显重复项
    seen, out = set(), []
    for e in entries:
        key = _compact(e["title"])
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


TOC_BLOCK_LINE = re.compile(
    r"(?P<title>[^\d.·…⋯⋯]{2,60}?)\s*(?:[.·…⋯⋯]\s*){2,}(?P<page>\d{1,3})(?=\s|$)"
)


def _parse_toc_block(text: str) -> list[dict]:
    """目录常常把书名和页码拆成两三行，先压平再按点线切。"""
    flat = re.sub(r"\s+", " ", text)
    entries = []
    for m in TOC_BLOCK_LINE.finditer(flat):
        title = re.sub(r"^目\s*录\s*", "", m.group("title")).strip()
        title = re.sub(r"^[\s.·…⋯⋯\-—]+|[\s.·…⋯⋯\-—]+$", "", title)
        title = re.sub(r"(?<=[一-鿿])(?<![一二三四五六七八九十])\s+(?=[一-鿿])", "", title)
        title = re.sub(r"\s*——\s*", "——", title)
        page = int(m.group("page"))
        if len(title) < 2 or not (1 <= page <= 400):
            continue
        if re.fullmatch(r"[\d\s.]+", title):
            continue
        if any(x in title for x in ("目录", "书名", "主编", "定价")):
            continue
        entries.append({"title": title, "printed": page})
    seen, out = set(), []
    for e in entries:
        key = _compact(e["title"])
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


def _find_toc(pages: list[dict]) -> list[dict]:
    """找目录页：带“目录”或点线密集的连续页，合并后再解析。"""
    best: list[dict] = []
    i = 0
    candidates = []
    for p in pages[:24]:
        text = p["text"] or ""
        dots = len(re.findall(r"[.·…⋯]", text))
        if "目录" in text or "目 录" in text or dots >= 6:
            candidates.append(p["n"])
    blocks = []
    for n in candidates:
        if blocks and n - blocks[-1][-1] <= 2:
            blocks[-1].append(n)
        else:
            blocks.append([n])
    by_n = {p["n"]: p["text"] for p in pages}
    for block in blocks:
        text = "\n".join(by_n.get(n, "") for n in block)
        entries = _parse_toc_block(text)
        if len(entries) > len(best):
            best = entries
    return best if len(best) >= 2 else []


def _calibrate(pages: list[dict], entries: list[dict]) -> int:
    offsets = []
    # 目录页自己也含章节名，会让偏移算成 0；先排除点线密集的目录页。
    content = [p for p in pages if len(re.findall(r"[.·…⋯]", p["text"])) < 6]
    compact_pages = [(_compact(p["text"][:400]), p["n"]) for p in content]
    for e in entries[:12]:
        key = _compact(e["title"])[:10]
        if not key:
            continue
        for text, n in compact_pages:
            if key in text:
                offsets.append(n - e["printed"])
                break
    if not offsets:
        return 0
    return Counter(offsets).most_common(1)[0][0]


HEADING_RE = re.compile(r"(第[一二三四五六七八九十百零〇\d]+[单元章节讲课篇]|Unit\s*\d+|[一二三四五六七八九十]+、\s*\S)")


def _chapters_from_headings(pages: list[dict]) -> list[dict]:
    starts = []
    seen = set()
    for p in pages:
        head = p["text"][:300]
        for m in HEADING_RE.finditer(head):
            title = m.group(1).strip()
            if title in seen:
                continue
            seen.add(title)
            starts.append({"title": title, "n": p["n"]})
            break
    if len(starts) < 2:
        return []
    starts.sort(key=lambda x: x["n"])
    return starts


def extract_book(book: dict) -> dict:
    path = pdf_path(book["id"])
    if not path.exists():
        raise RuntimeError("PDF 不存在，请先下载")
    doc = fitz.open(path)
    if doc.needs_pass:
        raise RuntimeError("该 PDF 有密码保护，暂不支持")
    pages = []
    for i, page in enumerate(doc):
        pages.append({"n": i + 1, "text": _norm_text(page.get_text("text") or "")})
    page_count = len(pages)

    entries = _find_toc(pages)
    source = "toc"
    chapters = []
    if entries:
        offset = _calibrate(pages, entries)
        for idx, e in enumerate(entries):
            start = max(1, min(page_count, e["printed"] + offset))
            chapters.append({"title": e["title"], "printed": e["printed"], "start": start})
        # 防止逆序
        chapters.sort(key=lambda c: c["start"])
        fixed = []
        last = 0
        for c in chapters:
            start = max(c["start"], last + 1)
            if start > page_count:
                continue
            fixed.append({**c, "start": start})
            last = start
        chapters = fixed
        for idx, c in enumerate(chapters):
            c["end"] = (chapters[idx + 1]["start"] - 1) if idx + 1 < len(chapters) else page_count
            c["id"] = f"c{idx + 1}"
    if len(chapters) < 2:
        source = "headings"
        starts = _chapters_from_headings(pages)
        chapters = []
        for idx, s in enumerate(starts):
            end = starts[idx + 1]["n"] - 1 if idx + 1 < len(starts) else page_count
            chapters.append({"id": f"c{idx + 1}", "title": s["title"], "start": s["n"], "end": end, "printed": s["n"]})
    if len(chapters) < 2:
        source = "chunks"
        step = 15
        chapters = [{"id": f"c{i // step + 1}", "title": f"第 {i + 1}–{min(i + step, page_count)} 页",
                     "start": i + 1, "end": min(i + step, page_count), "printed": i + 1}
                    for i in range(0, page_count, step)]

    data = {
        "book_id": book["id"],
        "title": book["title"],
        "stage": book.get("stage", ""),
        "subject": book.get("subject", ""),
        "publisher": book.get("publisher", ""),
        "grade": book.get("grade", ""),
        "volume": book.get("volume", ""),
        "page_count": page_count,
        "toc_source": source,
        "chapters": chapters,
        "pages": pages,
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    tmp = extract_path(book["id"]).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(extract_path(book["id"]))
    return data


def load_extract(book_id: str) -> dict | None:
    path = extract_path(book_id)
    if not path.exists():
        return None
    return json.loads(path.read_text())


def public_meta(book_id: str) -> dict:
    book = catalog.get(book_id)
    data = load_extract(book_id)
    out = dict(book or {})
    out.pop("part_urls", None)
    out["ready"] = bool(data)
    if data:
        out["page_count"] = data["page_count"]
        out["chapters"] = data["chapters"]
        out["toc_source"] = data["toc_source"]
    return out


def chapter(book_id: str, chapter_id: str) -> tuple[dict, dict] | None:
    data = load_extract(book_id)
    if not data:
        return None
    for ch in data["chapters"]:
        if ch["id"] == chapter_id:
            text = "\n".join(p["text"] for p in data["pages"] if ch["start"] <= p["n"] <= ch["end"])
            return data, {**ch, "text": text}
    return None


def page_image(book_id: str, page_no: int) -> bytes:
    if not pdf_path(book_id).exists():
        raise FileNotFoundError("PDF 尚未下载")
    out_dir = PAGE_DIR / book_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{page_no}.png"
    if out.exists():
        return out.read_bytes()
    doc = fitz.open(pdf_path(book_id))
    if page_no < 1 or page_no > doc.page_count:
        raise IndexError("页码超出范围")
    pix = doc[page_no - 1].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    pix.save(out)
    return out.read_bytes()


def chapter_text_for_ai(book_id: str, chapter_id: str, limit: int = 9000) -> str:
    got = chapter(book_id, chapter_id)
    if not got:
        raise KeyError("章节不存在")
    data, ch = got
    text = ch["text"]
    text = re.sub(r"\n{2,}", "\n", text)
    if len(text) > limit:
        text = text[:limit] + "\n……（后文略）"
    return text


def is_ready(book_id: str) -> bool:
    return extract_path(book_id).exists() and pdf_path(book_id).exists()
