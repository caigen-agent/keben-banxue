from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

import httpx

from .config import user_llm_config

TIMEOUT = httpx.Timeout(180.0, connect=20.0)


class LLMError(RuntimeError):
    pass


class NotConfigured(LLMError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


def current_settings(uid: int = 0) -> dict:
    """取某个账号自己的模型配置（各账号的 Key 互不共用）。"""
    llm = user_llm_config(uid)
    kind = llm.get("kind") or "openai"
    base = (llm.get("base_url") or "").rstrip("/")
    model = llm.get("model") or ""
    key = llm.get("api_key") or ""
    ready = bool(model and base and (key or "localhost" in base or "127.0.0.1" in base or kind == "mock"))
    return {**llm, "kind": kind, "ready": ready}


def _post(url: str, headers: dict, payload: dict) -> dict:
    last: Exception | None = None
    for attempt in range(3):
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                detail = resp.text[:500]
                raise LLMError(f"模型接口返回 {resp.status_code}：{detail}")
            return resp.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise LLMError(f"连接模型失败：{last}")


def chat(messages: list[dict], system: str = "", tools: list[dict] | None = None,
         temperature: float = 0.3, max_tokens: int = 4096, uid: int = 0) -> LLMResponse:
    """messages 使用 OpenAI 格式；内部自动适配 Anthropic 接口。uid 指定用谁的 Key。"""
    cfg = current_settings(uid)
    if not cfg["ready"]:
        raise NotConfigured("还没有配置 AI 模型。请在「我的 → AI 设置」里填写自己的接口和 API Key。")
    if cfg["kind"] == "mock":
        return _mock_response(messages, tools)
    if cfg["kind"] == "anthropic":
        return _chat_anthropic(cfg, messages, system, tools, temperature, max_tokens)
    return _chat_openai(cfg, messages, system, tools, temperature, max_tokens)


def _chat_openai(cfg: dict, messages: list[dict], system: str, tools, temperature, max_tokens) -> LLMResponse:
    msgs = ([{"role": "system", "content": system}] if system else []) + messages
    payload: dict = {
        "model": cfg["model"],
        "messages": msgs,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = [{"type": "function", "function": t} for t in tools]
        payload["tool_choice"] = "auto"
    headers = {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
    data = _post(cfg["base_url"] + "/chat/completions", headers, payload)
    choice = (data.get("choices") or [{}])[0].get("message") or {}
    calls = []
    for tc in choice.get("tool_calls") or []:
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append(ToolCall(id=tc.get("id") or f"call_{len(calls)}", name=fn.get("name", ""), arguments=args))
    return LLMResponse(content=(choice.get("content") or "").strip(), tool_calls=calls, raw=data)


def _to_anthropic_messages(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "tool":
            out.append({
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": m.get("tool_call_id", ""),
                             "content": str(m.get("content") or "")}],
            })
        elif role == "assistant" and m.get("tool_calls"):
            blocks = []
            if m.get("content"):
                blocks.append({"type": "text", "text": m["content"]})
            for tc in m["tool_calls"]:
                fn = tc.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                blocks.append({"type": "tool_use", "id": tc.get("id", ""), "name": fn.get("name", ""), "input": args})
            out.append({"role": "assistant", "content": blocks})
        else:
            content = m.get("content") or ""
            out.append({"role": role, "content": content})
    return out


def _chat_anthropic(cfg: dict, messages, system, tools, temperature, max_tokens) -> LLMResponse:
    payload: dict = {
        "model": cfg["model"],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": _to_anthropic_messages(messages),
    }
    if system:
        payload["system"] = system
    if tools:
        payload["tools"] = [{"name": t["name"], "description": t.get("description", ""),
                             "input_schema": t.get("parameters", {"type": "object"})} for t in tools]
    headers = {
        "x-api-key": cfg["api_key"],
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    data = _post(cfg["base_url"] + "/v1/messages", headers, payload)
    text_parts, calls = [], []
    for block in data.get("content") or []:
        if block.get("type") == "text":
            text_parts.append(block.get("text", ""))
        elif block.get("type") == "tool_use":
            calls.append(ToolCall(id=block.get("id", ""), name=block.get("name", ""),
                                  arguments=block.get("input") or {}))
    return LLMResponse(content="".join(text_parts).strip(), tool_calls=calls, raw=data)


def _mock_response(messages: list[dict], tools) -> LLMResponse:
    last = messages[-1].get("content", "") if messages else ""
    if "返回 JSON" in last or "只输出 JSON" in last:
        return LLMResponse(content='{"questions": []}')
    return LLMResponse(content="（演示模式）模型接口未配置，本条为本地占位回复。")


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, depth, in_str, escape = None, 0, False, False
    for i, ch in enumerate(text):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    start = None
    raise LLMError("模型返回的内容不是有效 JSON")


def json_chat(system: str, user: str, temperature: float = 0.2, retries: int = 1,
              uid: int = 0) -> dict:
    messages = [{"role": "user", "content": user}]
    last: Exception | None = None
    for _ in range(retries + 1):
        resp = chat(messages, system=system, temperature=temperature, uid=uid)
        try:
            return _extract_json(resp.content)
        except LLMError as exc:
            last = exc
            messages = messages + [
                {"role": "assistant", "content": resp.content[:2000]},
                {"role": "user", "content": "上面的输出无法解析。请只输出一个合法 JSON 对象，不要 markdown 代码块，不要任何解释。"},
            ]
    raise LLMError(f"模型连续返回了无法解析的内容：{last}")
