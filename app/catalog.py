from __future__ import annotations

import json
import threading

from .config import CATALOG_FILE

_cache: dict | None = None
_mtime: float = 0.0
_lock = threading.Lock()


def load() -> dict:
    global _cache, _mtime
    with _lock:
        mtime = CATALOG_FILE.stat().st_mtime if CATALOG_FILE.exists() else 0
        if _cache is None or mtime != _mtime:
            _cache = json.loads(CATALOG_FILE.read_text()) if CATALOG_FILE.exists() else {"books": [], "stats": {}}
            _mtime = mtime
        return _cache


def meta() -> dict:
    data = load()
    stages: dict[str, dict[str, set]] = {}
    for b in data["books"]:
        if b["type"] != "textbook" or not b["stage"]:
            continue
        st = stages.setdefault(b["stage"], {"subjects": {}, "count": 0})
        st["count"] += 1
        if b["subject"]:
            st["subjects"].setdefault(b["subject"], {"publishers": set(), "count": 0})
            sj = st["subjects"][b["subject"]]
            sj["count"] += 1
            if b["publisher"]:
                sj["publishers"].add(b["publisher"])
    order = ["小学", "小学（五•四学制）", "初中", "初中（五•四学制）", "高中", "大学"]
    out = []
    for name in sorted(stages, key=lambda x: order.index(x) if x in order else 99):
        st = stages[name]
        out.append({
            "name": name,
            "count": st["count"],
            "subjects": [
                {"name": k, "count": v["count"], "publishers": sorted(v["publishers"])}
                for k, v in sorted(st["subjects"].items(), key=lambda kv: -kv[1]["count"])
            ],
        })
    return {"repo": data.get("repo"), "stats": data.get("stats"), "stages": out}


def get(book_id: str) -> dict | None:
    for b in load()["books"]:
        if b["id"] == book_id:
            return b
    return None


STAGE_ORDER = ["小学", "小学（五•四学制）", "初中", "初中（五•四学制）", "高中", "大学"]
GRADE_ORDER = {
    "一年级": 1, "二年级": 2, "三年级": 3, "四年级": 4, "五年级": 5, "六年级": 6,
    "七年级": 7, "八年级": 8, "九年级": 9,
    "必修": 11, "选择性必修": 12, "大学": 20,
}
VOLUME_ORDER = {"上册": 1, "下册": 2, "全一册": 3}


def _rank(stage: str, grade: str, volume: str, title: str) -> tuple:
    return (
        STAGE_ORDER.index(stage) if stage in STAGE_ORDER else 99,
        GRADE_ORDER.get(grade, 99),
        VOLUME_ORDER.get(volume, 0),
        title,
    )


def search(stage: str = "", subject: str = "", publisher: str = "", q: str = "",
           type_: str = "textbook", limit: int = 300) -> list[dict]:
    out = []
    q = q.strip().lower()
    for b in load()["books"]:
        if type_ and b["type"] != type_:
            continue
        if stage and b["stage"] != stage:
            continue
        if subject and b["subject"] != subject:
            continue
        if publisher and b["publisher"] != publisher:
            continue
        if q and q not in (b["title"] + b["grade"] + b["publisher"]).lower():
            continue
        out.append(b)
    out.sort(key=lambda b: _rank(b["stage"], b["grade"], b["volume"], b["title"]))
    return out[:limit]


def exam_groups() -> list[dict]:
    groups: dict[str, list] = {}
    for b in load()["books"]:
        if b["type"] in ("exam", "answer"):
            groups.setdefault(b["publisher"], []).append(b)
    return [{"name": k, "books": v} for k, v in groups.items()]
