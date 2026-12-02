"""从 TapXWorld/ChinaTextbook 的 Git 树生成教材目录数据。

用法：python scripts/build_catalog.py [--tree /path/to/tree.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "catalog.json"
REPO = "TapXWorld/ChinaTextbook"
BRANCH = "master"
TREE_API = f"https://api.github.com/repos/{REPO}/git/trees/{BRANCH}?recursive=1"

STAGES = ["小学", "小学（五•四学制）", "初中", "初中（五•四学制）", "高中", "大学"]
GRADE_RE = re.compile(r"^([一二三四五六七八九\d]+至?[一二三四五六七八九\d]*年级|高[一二三]|初[一二三]|必修|选择性必修|大学|研究生)")
VOLUME_RE = re.compile(r"(上|下|全一)册")
EXAM_DIR = "学数学最重要的刷习题在这里"


def clean_publisher(name: str) -> str:
    name = re.sub(r"（主编：[^）]*）", "", name)
    name = re.sub(r"-[^-]*出版社$", "", name)
    name = re.sub(r"（[^）]*版）$", "", name)
    return name.strip()


def base_title(filename: str) -> str:
    name = re.sub(r"\.pdf(\.\d+)?$", "", filename)
    return name.strip()


def is_answer_path(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return ("答案" in name or "解析" in name or "习题全解" in name or "辅导" in name or "附册" in name)


def guess_grade(segments: list[str], title: str) -> str:
    for seg in segments:
        m = GRADE_RE.match(seg)
        if m:
            return m.group(1)
    m = re.search(r"([一二三四五六七八九]年级|高[一二三]|初[一二三])", title)
    if m:
        return m.group(1)
    if "必修" in title:
        if "选择性必修" in title:
            return "选择性必修"
        return "必修"
    return ""


def guess_volume(title: str) -> str:
    m = VOLUME_RE.search(title)
    return m.group(0) if m else ""


def book_id_for(path: str) -> str:
    return "b" + hashlib.sha1(path.encode("utf-8")).hexdigest()[:11]


def raw_url(path: str) -> str:
    return f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/" + urllib.parse.quote(path, safe="/")


def parse_path(path: str) -> dict | None:
    if path.lower().endswith(".djvu"):
        return None
    parts = path.split("/")
    m = re.match(r"^(.*\.pdf)(?:\.(\d+))?$", path)
    if not m:
        return None
    group_path, part_no = m.group(1), m.group(2)
    filename = group_path.rsplit("/", 1)[-1]
    title = base_title(filename)
    dirs = group_path.split("/")[:-1]

    rec = {
        "id": book_id_for(group_path),
        "type": "textbook",
        "stage": "",
        "subject": "",
        "publisher": "",
        "grade": "",
        "volume": guess_volume(title),
        "title": title,
        "path": group_path,
        "parts": [],
        "size": 0,
        "split": False,
    }

    if path.startswith(EXAM_DIR + "/"):
        rest = dirs[1:]  # 初中练习题_带答案 / 具体试卷
        rec.update(
            type="exam",
            stage="初中",
            subject="数学",
            publisher=clean_publisher(rest[0]) if rest else "中考真题",
            grade="中考",
            title=title,
        )
        if is_answer_path(path):
            rec["type"] = "answer"
        return rec

    if not dirs or dirs[0] not in STAGES:
        return rec

    rec["stage"] = dirs[0]
    if len(dirs) > 1:
        rec["subject"] = dirs[1]
    remainder = dirs[2:]
    if remainder:
        rec["publisher"] = clean_publisher(remainder[0])
    if rec["stage"] == "大学":
        rec["grade"] = "大学"
        if len(remainder) > 1:
            rec["publisher"] = remainder[-1]
        rec["publisher"] = rec["publisher"] or "大学教材"
    else:
        rec["grade"] = guess_grade(remainder, title)
    if is_answer_path(path):
        rec["type"] = "answer"
    rec["url"] = raw_url(group_path)
    rec["_group"] = group_path
    rec["_part"] = int(part_no) if part_no else None
    return rec


def build(tree: dict) -> dict:
    blobs = [x for x in tree.get("tree", []) if x.get("type") == "blob"]
    groups: dict[str, dict] = {}
    for blob in blobs:
        path = blob["path"]
        rec = parse_path(path)
        if not rec:
            continue
        key = rec.pop("_group", None) or rec["path"]
        part = rec.pop("_part", None)
        entry = groups.setdefault(key, {**{k: v for k, v in rec.items() if k != "size"}, "size": 0, "parts": []})
        entry["parts"].append({"path": path, "size": blob.get("size", 0), "part": part})
        entry["size"] += blob.get("size", 0)
        entry["type"] = rec["type"] if rec["type"] != "textbook" else entry.get("type", "textbook")

    books = []
    for key, entry in groups.items():
        entry["parts"].sort(key=lambda p: (p["part"] is None, p["part"] or 0))
        entry["split"] = len(entry["parts"]) > 1
        entry["part_paths"] = [p["path"] for p in entry["parts"]]
        entry["part_urls"] = [raw_url(p["path"]) for p in entry["parts"]]
        entry["url"] = raw_url(entry["path"])
        entry.pop("parts", None)
        books.append(entry)

    books.sort(key=lambda b: (STAGES.index(b["stage"]) if b["stage"] in STAGES else 99,
                              b["subject"], b["publisher"], b["title"]))
    stats = {
        "total": len(books),
        "textbook": sum(1 for b in books if b["type"] == "textbook"),
        "exam": sum(1 for b in books if b["type"] == "exam"),
        "answer": sum(1 for b in books if b["type"] == "answer"),
        "split": sum(1 for b in books if b["split"]),
        "size_gb": round(sum(b["size"] for b in books) / 1024 ** 3, 2),
    }
    return {
        "repo": REPO,
        "branch": BRANCH,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stats": stats,
        "books": books,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", help="本地缓存的 Git tree JSON；不传则在线拉取")
    args = ap.parse_args()
    if args.tree:
        tree = json.loads(Path(args.tree).read_text())
    else:
        req = urllib.request.Request(TREE_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "keben-banxue"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            tree = json.load(resp)
    catalog = build(tree)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(catalog, ensure_ascii=False, indent=1))
    print(f"写入 {OUT}：{catalog['stats']}")


if __name__ == "__main__":
    main()
