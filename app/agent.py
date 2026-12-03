from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from . import books, db
from .config import DATA_DIR
from .llm import LLMError, NotConfigured, chat, current_settings, json_chat

NOTES_DIR = DATA_DIR / "notes"
NOTES_DIR.mkdir(parents=True, exist_ok=True)

QUIZ_SYSTEM = """你是中国中小学教材的命题老师，负责根据教材原文出练习题。
要求：
1. 所有题目必须能在给定教材内容中找到依据，不超纲，不编造教材没有的知识点。
2. 题目和选项用简体中文，语言符合该年级学生的阅读水平。
3. 选择题固定 4 个选项，只有一个正确答案；填空、判断也要有唯一明确答案。
4. 解析要讲清“为什么”，不能只重复答案。
5. 只输出 JSON，不要 markdown 代码块，不要任何额外说明。"""


def _book_ctx(book: dict, ch: dict) -> str:
    return (f"学段：{book.get('stage','')} {book.get('grade','')}\n"
            f"学科：{book.get('subject','')}\n出版社：{book.get('publisher','')}\n"
            f"教材：{book.get('title','')}\n章节：{ch['title']}（第 {ch['start']}–{ch['end']} 页）")


def _type_rule(types: list[str]) -> str:
    names = {"choice": "单选题", "fill": "填空题", "judge": "判断题", "short": "简答题"}
    use = [names[t] for t in types if t in names] or ["单选题", "填空题"]
    return "、".join(use)


def generate_quiz(book: dict, ch: dict, count: int = 5, types: list[str] | None = None,
                  difficulty: int = 2, uid: int = 0) -> dict:
    types = types or ["choice", "fill", "judge"]
    count = max(1, min(20, count))
    text = books.chapter_text_for_ai(book["id"], ch["id"])
    if len(text) < 80:
        raise LLMError("这一章抽不到足够的文字（可能是扫描页），暂时无法出题。换一章或换一本试试。")
    user = f"""{_book_ctx(book, ch)}

题型：{_type_rule(types)}
难度：{difficulty}/3（1 基础，2 中等，3 提高）
数量：{count} 道

教材原文：
---
{text}
---

请出 {count} 道题，输出 JSON：
{{
  "questions": [
    {{
      "id": 1,
      "type": "choice|fill|judge|short",
      "stem": "题干",
      "options": ["A. …", "B. …", "C. …", "D. …"],
      "answer": "选择题填 A/B/C/D；判断题填 对/错；其他填参考答案",
      "explanation": "解析，说明思路和易错点",
      "knowledge_point": "知识点名称，8 字以内",
      "difficulty": 1
    }}
  ]
}}
非选择题的 options 给空数组。"""
    data = json_chat(QUIZ_SYSTEM, user, temperature=0.4, uid=uid)
    questions = _normalize_questions(data.get("questions") or [])
    if not questions:
        raise LLMError("模型没有返回有效题目，请重试")
    questions = questions[:count]

    verified = _verify_questions(book, ch, questions, text, uid)
    quiz_id = "q" + uuid.uuid4().hex[:12]
    db.save_quiz(uid, quiz_id, book["id"], ch["id"], ch["title"], questions)
    db.add_event(uid, "quiz_generate", book["id"], ch["id"], {"quiz_id": quiz_id, "count": len(questions),
                                                              "verified": verified})
    return {"id": quiz_id, "questions": questions, "chapter_title": ch["title"],
            "verified": verified, "total": len(questions)}


def _normalize_questions(raw: list) -> list[dict]:
    out = []
    for i, q in enumerate(raw):
        if not isinstance(q, dict):
            continue
        stem = str(q.get("stem") or "").strip()
        answer = str(q.get("answer") or "").strip()
        if not stem or not answer:
            continue
        qtype = str(q.get("type") or "choice")
        if qtype not in ("choice", "fill", "judge", "short"):
            qtype = "choice"
        options = q.get("options") or []
        if qtype == "choice":
            options = [str(o).strip() for o in options if str(o).strip()]
            if len(options) < 2:
                continue
            answer = _choice_letter(answer, options)
        out.append({
            "id": i + 1,
            "type": qtype,
            "stem": stem,
            "options": options if qtype == "choice" else [],
            "answer": answer,
            "explanation": str(q.get("explanation") or "").strip(),
            "knowledge_point": str(q.get("knowledge_point") or "本课知识点").strip()[:20],
            "difficulty": int(q.get("difficulty") or 2),
        })
    for i, q in enumerate(out):
        q["id"] = i + 1
    return out


def _choice_letter(answer: str, options: list[str]) -> str:
    m = re.match(r"^\s*([A-Da-d])", answer)
    if m:
        return m.group(1).upper()
    for i, opt in enumerate(options):
        if answer and (answer in opt or opt.endswith(answer)):
            return "ABCD"[i]
    return answer[:1].upper()


def _verify_questions(book: dict, ch: dict, questions: list[dict], text: str, uid: int = 0) -> int:
    """让模型独立做一遍，找出答案不一致的题并修正。返回通过校验的题数。"""
    if not questions:
        return 0
    stripped = [{"id": q["id"], "type": q["type"], "stem": q["stem"], "options": q["options"]} for q in questions]
    user = f"""你是审题老师。下面是教材原文和另一位老师出的题（不含答案）。
请先独立作答，再只输出 JSON：{{"answers": [{{"id": 1, "answer": "你的答案"}}]}}
选择题只写选项字母；判断题写 对/错；填空题给最终答案。

{_book_ctx(book, ch)}

教材原文：
---
{text[:7000]}
---

题目：
{json.dumps(stripped, ensure_ascii=False)}"""
    try:
        data = json_chat(QUIZ_SYSTEM, user, temperature=0.0, uid=uid)
        judged = {int(a["id"]): str(a.get("answer", "")).strip() for a in data.get("answers", [])
                  if str(a.get("id", "")).isdigit()}
    except (LLMError, ValueError, TypeError):
        return 0

    bad = []
    for q in questions:
        mine = judged.get(q["id"])
        if mine is None:
            continue
        if not _same_answer(q, mine):
            bad.append(q)
    if not bad:
        return len(questions)

    fix_user = f"""下面这些题，独立作答和标注答案不一致，请依据教材原文重新核对。
输出 JSON：{{"questions": [与输入同结构的修正后完整题目]}}

{_book_ctx(book, ch)}

教材原文：
---
{text[:6000]}
---

需要复核的题：
{json.dumps(bad, ensure_ascii=False)}"""
    try:
        fixed = json_chat(QUIZ_SYSTEM, fix_user, temperature=0.1, uid=uid)
        new_qs = {q["stem"]: q for q in _normalize_questions(fixed.get("questions") or [])}
    except LLMError:
        return len(questions) - len(bad)
    replaced = 0
    for i, q in enumerate(questions):
        new = new_qs.get(q["stem"])
        if new:
            new["id"] = q["id"]
            questions[i] = new
            replaced += 1
    return len(questions) - len(bad) + replaced


def _same_answer(q: dict, answer: str) -> bool:
    a, b = q["answer"].strip(), answer.strip()
    if q["type"] == "choice":
        return _choice_letter(a, q["options"]) == _choice_letter(b, q["options"])
    if q["type"] == "judge":
        return _norm_judge(a) == _norm_judge(b)
    return _compact(a) == _compact(b)


def _compact(s: str) -> str:
    return re.sub(r"[\s，。；：、,.!！?？\"'“”‘’（）()]+", "", s).lower()


def _norm_judge(s: str) -> str:
    s = s.strip()
    if s in ("对", "正确", "√", "true", "True", "是"):
        return "对"
    if s in ("错", "错误", "×", "false", "False", "否"):
        return "错"
    return s


def grade_quiz(quiz: dict, answers: dict[str, str], uid: int = 0) -> dict:
    questions = quiz["questions"]
    results = []
    needs_ai = []
    for q in questions:
        ans = str(answers.get(str(q["id"]), answers.get(q["id"], "")) or "").strip()
        if q["type"] in ("choice", "judge"):
            ok = _same_answer(q, ans)
            results.append({"id": q["id"], "correct": ok, "your_answer": ans, "confidence": "exact"})
        elif _compact(ans) == _compact(q["answer"]) and ans:
            results.append({"id": q["id"], "correct": True, "your_answer": ans, "confidence": "exact"})
        else:
            results.append({"id": q["id"], "correct": None, "your_answer": ans, "confidence": "ai"})
            needs_ai.append(q)

    if needs_ai:
        verdicts = _ai_grade(quiz, needs_ai, {str(r["id"]): r["your_answer"] for r in results}, uid)
        for r in results:
            if r["correct"] is None:
                v = verdicts.get(r["id"], {})
                r["correct"] = bool(v.get("correct"))
                r["ai_feedback"] = v.get("feedback", "")

    detail = []
    for q, r in zip(questions, results):
        detail.append({
            "id": q["id"], "stem": q["stem"], "type": q["type"], "options": q["options"],
            "your_answer": r["your_answer"], "correct_answer": q["answer"],
            "correct": bool(r["correct"]), "explanation": q["explanation"],
            "knowledge_point": q["knowledge_point"], "ai_feedback": r.get("ai_feedback", ""),
        })
    score = sum(1 for d in detail if d["correct"])
    total = len(detail)
    db.save_attempt(uid, quiz["id"], quiz["book_id"], quiz["chapter_id"], quiz["chapter_title"],
                    score, total, detail, answers)
    for d in detail:
        if not d["correct"]:
            db.add_wrong(uid, quiz["book_id"], quiz["chapter_id"], quiz["chapter_title"],
                         d["knowledge_point"], {"stem": d["stem"], "type": d["type"],
                                               "options": d["options"], "explanation": d["explanation"]},
                         d["your_answer"], d["correct_answer"], d["explanation"])
    wrong_kps = sorted({d["knowledge_point"] for d in detail if not d["correct"]})
    return {"score": score, "total": total, "accuracy": round(score / total * 100) if total else 0,
            "detail": detail, "weak_points": wrong_kps,
            "advice": _advice(score, total, wrong_kps)}


def _ai_grade(quiz: dict, questions: list[dict], my_answers: dict, uid: int = 0) -> dict:
    cfg = current_settings(uid)
    if not cfg["ready"]:
        return {q["id"]: {"correct": False, "feedback": "未配置 AI，无法批改主观题。"} for q in questions}
    payload = [{"id": q["id"], "stem": q["stem"], "reference_answer": q["answer"],
                "student_answer": my_answers.get(str(q["id"]), "")} for q in questions]
    user = f"""请按参考答案批改学生答案。判分从宽但要有依据：意思正确、表述不同算对；缺关键步骤或概念错误算错。
只输出 JSON：{{"verdicts": [{{"id": 1, "correct": true, "feedback": "一句话点评，指出对在哪/错在哪"}}]}}
章节：{quiz['chapter_title']}
题目：{json.dumps(payload, ensure_ascii=False)}"""
    try:
        data = json_chat("你是严谨的中国教材老师，负责批改作业。", user, temperature=0.0, uid=uid)
        return {int(v["id"]): {"correct": bool(v.get("correct")), "feedback": str(v.get("feedback", ""))}
                for v in data.get("verdicts", []) if str(v.get("id", "")).isdigit()}
    except (LLMError, ValueError, TypeError):
        return {q["id"]: {"correct": False, "feedback": "AI 批改失败，请对照参考答案自查。"} for q in questions}


def _advice(score: int, total: int, weak: list[str]) -> str:
    if total == 0:
        return "先做几道题看看掌握情况。"
    pct = score / total
    if pct >= 0.9:
        return "掌握得很扎实。可以试试提高难度的题，或者给同学讲一遍这道题。"
    if pct >= 0.7:
        tip = "、".join(weak[:2])
        return f"基础不错。重点回看「{tip}」，把错题的解析读完后自己做一遍。" if tip else "基础不错，把错题再做一遍。"
    if pct >= 0.4:
        return "这章还没吃透。建议先回到课本把例题看懂，再来一组基础题。"
    return "先别急着刷题。回到教材，把这节的例题和概念过一遍，再来练习。"


CHAT_SYSTEM = """你是「课本伴学」的 AI 老师，陪中国学生学教材。
规则：
1. 用简体中文，讲人话，句子短。面对的是{who}。
2. 先判断学生在问什么：概念不懂就拆开讲，题不会先给思路提示，不要一上来报答案。
3. 讲解要贴着教材内容，需要时引用原文页码（如果上下文有）。
4. 计算题一步一步写，关键步骤不能跳。
5. 不确定就直说“课本里没有写 / 我不确定”，绝不编造。
6. 一次回答不超过 350 字，除非学生要求展开。
7. 不聊与学习无关的内容，不收集学生隐私。"""


def chat_tools() -> list[dict]:
    return [
        {"name": "get_chapter_text", "description": "读取当前教材指定章节的原文。参数 chapter_id 可选，不传则读当前章节。",
         "parameters": {"type": "object", "properties": {"chapter_id": {"type": "string"}},
                        "required": []}},
        {"name": "list_chapters", "description": "列出当前教材的全部章节目录。",
         "parameters": {"type": "object", "properties": {}, "required": []}},
    ]


def ask(book: dict, ch: dict, message: str, chat_id: str | None = None, uid: int = 0) -> dict:
    cfg = current_settings(uid)
    if not cfg["ready"]:
        return {"chat_id": chat_id or "", "answer":
                "我还没有接上 AI 模型。点「我的 → AI 设置」，填上你自己的 API Key（推荐 DeepSeek），就能问我题目了。"
                "在那之前，你仍然可以看教材、读章节。", "needs_setup": True}
    chat_id = chat_id or "chat" + uuid.uuid4().hex[:10]
    db.create_chat(uid, chat_id, book["id"], ch["id"])
    history = db.chat_history(chat_id, uid, 12)
    db.add_chat_message(chat_id, "user", message)

    who = f"{book.get('grade','')}{book.get('subject','')}学生"
    system = CHAT_SYSTEM.format(who=who) + f"\n\n{_book_ctx(book, ch)}\n当前章节原文（节选）：\n{books.chapter_text_for_ai(book['id'], ch['id'], 6000)}"
    messages = [{"role": m["role"], "content": m["content"]} for m in history] + [{"role": "user", "content": message}]

    answer = ""
    for _ in range(5):
        resp = chat(messages, system=system, tools=chat_tools(), temperature=0.5, max_tokens=1500, uid=uid)
        if not resp.tool_calls:
            answer = resp.content
            break
        messages.append({
            "role": "assistant", "content": resp.content,
            "tool_calls": [{"id": tc.id, "type": "function",
                            "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)}}
                           for tc in resp.tool_calls],
        })
        for tc in resp.tool_calls:
            if tc.name == "get_chapter_text":
                target = tc.arguments.get("chapter_id") or ch["id"]
                try:
                    text = books.chapter_text_for_ai(book["id"], target, 7000)
                except KeyError:
                    text = "没有找到这个章节。"
            elif tc.name == "list_chapters":
                data = books.load_extract(book["id"])
                text = "\n".join(f"{c['id']} {c['title']}" for c in data["chapters"]) if data else "教材未就绪"
            else:
                text = "未知工具"
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": text})
    if not answer:
        answer = "这个问题我绕进去了，换个问法再试一次？"

    db.add_chat_message(chat_id, "assistant", answer)
    return {"chat_id": chat_id, "answer": answer}


def explain_chapter(book: dict, ch: dict, uid: int = 0) -> dict:
    path = NOTES_DIR / f"{book['id']}_{ch['id']}.json"
    if path.exists():
        return json.loads(path.read_text())
    text = books.chapter_text_for_ai(book["id"], ch["id"], 7000)
    user = f"""{_book_ctx(book, ch)}

根据下面教材原文，为学生整理这一节的知识卡片。只输出 JSON：
{{
  "summary": "3 句话以内说清这一节在讲什么",
  "key_points": [{{"point": "知识点", "detail": "用学生能懂的话解释", "example": "一个课本里的例子"}}],
  "common_mistakes": ["易错点 1", "易错点 2"],
  "check_question": "一个检验是否听懂的小问题"
}}
知识点 3–6 个，必须来自原文。

原文：
---
{text}
---"""
    data = json_chat(QUIZ_SYSTEM, user, temperature=0.3, uid=uid)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    db.add_event(uid, "explain", book["id"], ch["id"])
    return data
