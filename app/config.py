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
    },
    "qwen": {
        "label": "通义千问",
        "kind": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "hint": "阿里云百炼控制台创建 API Key。",
    },
    "openai": {
        "label": "OpenAI",
        "kind": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "hint": "需要海外网络环境。",
    },
    "anthropic": {
        "label": "Claude",
        "kind": "anthropic",
        "base_url": "https://api.anthropic.com",
        "model": "claude-sonnet-5-5",
        "hint": "Anthropic 官方 API。",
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


def _chmod_private(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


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


def save_config(cfg: dict) -> None:
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
    _chmod_private(tmp)
    tmp.replace(CONFIG_FILE)
    _chmod_private(CONFIG_FILE)
    try:
        from . import db
        db.set_meta("llm", json.dumps(cfg.get("llm") or {}, ensure_ascii=False))
    except Exception:
        pass


def llm_settings() -> dict:
    cfg = load_config()["llm"]
    return {
        "provider": cfg.get("provider", "deepseek"),
        "kind": cfg.get("kind", "openai"),
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "has_key": bool(cfg.get("api_key")),
        "key_tail": (cfg.get("api_key") or "")[-4:] if cfg.get("api_key") else "",
    }


def update_llm(provider: str | None, kind: str | None, base_url: str | None,
              model: str | None, api_key: str | None) -> dict:
    cfg = load_config()
    llm = cfg["llm"]
    if provider:
        preset = PROVIDER_PRESETS.get(provider)
        llm["provider"] = provider
        if preset and not base_url:
            llm["kind"] = preset["kind"]
            llm["base_url"] = preset["base_url"]
            llm["model"] = preset["model"]
    if kind:
        llm["kind"] = kind
    if base_url is not None:
        llm["base_url"] = base_url.strip().rstrip("/")
    if model is not None:
        llm["model"] = model.strip()
    if api_key is not None and api_key.strip():
        llm["api_key"] = api_key.strip()
    save_config(cfg)
    return llm_settings()
