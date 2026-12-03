from __future__ import annotations

import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
BOOK_DIR = DATA_DIR / "books"
EXTRACT_DIR = DATA_DIR / "extracted"
PAGE_DIR = DATA_DIR / "pages"
DOWNLOAD_DIR = DATA_DIR / "downloads"
CONFIG_FILE = DATA_DIR / "config.json"
WEB_DIR = BASE_DIR / "web"
CATALOG_FILE = DATA_DIR / "catalog.json"

for _d in (DATA_DIR, BOOK_DIR, EXTRACT_DIR, PAGE_DIR, DOWNLOAD_DIR):
    _d.mkdir(parents=True, exist_ok=True)

DEFAULT_LLM = {
    "provider": "deepseek",
    "kind": "openai",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-chat",
    "api_key": "",
}

PROVIDER_PRESETS = {
    "deepseek": {
        "label": "DeepSeek",
        "kind": "openai",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "hint": "国内访问稳定，价格低。在 platform.deepseek.com 创建 API Key。",
        "console": "https://platform.deepseek.com/api_keys",
    },
    "qwen": {
        "label": "通义千问",
        "kind": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "hint": "阿里云百炼控制台创建 API Key。",
        "console": "https://bailian.console.aliyun.com/",
    },
    "openai": {
        "label": "OpenAI",
        "kind": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "hint": "需要海外网络环境。",
        "console": "https://platform.openai.com/api-keys",
    },
    "anthropic": {
        "label": "Claude",
        "kind": "anthropic",
        "base_url": "https://api.anthropic.com",
        "model": "claude-sonnet-5-5",
        "hint": "Anthropic 官方 API。",
        "console": "https://console.anthropic.com/settings/keys",
    },
    "ollama": {
        "label": "本地 Ollama",
        "kind": "openai",
        "base_url": "http://localhost:11434/v1",
        "model": "qwen2.5:7b",
        "hint": "先在本机运行 ollama serve 并拉取模型，无需联网和 Key。",
    },
    "custom": {
        "label": "自定义接口",
        "kind": "openai",
        "base_url": "",
        "model": "",
        "hint": "任何兼容 OpenAI Chat Completions 的接口。",
    },
}


def _load_db_config() -> dict | None:
    """线上 AI 配置存数据库（Postgres），重启不丢；本地没库时返回空。"""
    try:
        from . import db
        raw = db.get_meta("llm")
        return json.loads(raw) if raw else None
    except Exception:
        return None


def load_config() -> dict:
    cfg = {"llm": dict(DEFAULT_LLM)}
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text())
            cfg["llm"].update(raw.get("llm") or {})
        except (json.JSONDecodeError, OSError):
            pass
    stored = _load_db_config()
    if stored:
        cfg["llm"].update(stored)
    env_key = os.environ.get("KEBEN_LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
    if env_key and not cfg["llm"].get("api_key"):
        cfg["llm"]["api_key"] = env_key
    return cfg


def user_llm_config(uid: int) -> dict:
    """当前账号自己的模型配置；没配过就用默认服务商和空 Key。"""
    cfg = dict(DEFAULT_LLM)
    try:
        from . import db
        row = db.get_user_llm(uid) if uid else None
    except Exception:
        row = None
    if row:
        for key in ("provider", "kind", "base_url", "model", "api_key"):
            if row.get(key) is not None:
                cfg[key] = row[key]
    return cfg


def user_llm_settings(uid: int) -> dict:
    """返回给前端的安全视图：Key 只给尾号，不回传明文。"""
    cfg = user_llm_config(uid)
    key = cfg.get("api_key") or ""
    return {
        "provider": cfg.get("provider", "deepseek"),
        "kind": cfg.get("kind", "openai"),
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "has_key": bool(key),
        "key_tail": key[-4:] if key else "",
    }


def update_user_llm(uid: int, provider: str | None, kind: str | None, base_url: str | None,
                    model: str | None, api_key: str | None) -> dict:
    cfg = user_llm_config(uid)
    if provider:
        preset = PROVIDER_PRESETS.get(provider)
        cfg["provider"] = provider
        if preset and not base_url:
            cfg["kind"] = preset["kind"]
            cfg["base_url"] = preset["base_url"]
            cfg["model"] = preset["model"]
    if kind:
        cfg["kind"] = kind
    if base_url is not None:
        cfg["base_url"] = base_url.strip().rstrip("/")
    if model is not None:
        cfg["model"] = model.strip()
    if api_key is not None and api_key.strip():
        cfg["api_key"] = api_key.strip()
    from . import db
    db.save_user_llm(uid, cfg)
    return user_llm_settings(uid)


def migrate_global_llm_to_admin() -> None:
    """旧版全局 AI 配置只迁给管理员本人一次，之后每个账号各用各的 Key。"""
    try:
        from . import db
        if db.has_user_llm():
            return
        stored = load_config()["llm"]
        if not stored or not stored.get("api_key"):
            return
        admin = db.first_admin()
        if not admin:
            return
        cfg = dict(DEFAULT_LLM)
        cfg.update({k: v for k, v in stored.items() if k in cfg})
        db.save_user_llm(admin["id"], cfg)
    except Exception:
        pass
