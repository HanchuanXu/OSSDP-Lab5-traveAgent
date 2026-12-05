from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.config import Settings

ROOT = Path(__file__).resolve().parent.parent


def test_missing_llm_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "your_llm_key_here")
    monkeypatch.setenv("LLM_API_KEY", "")
    settings = Settings(_env_file=None)
    assert settings.has_llm is False
    with pytest.raises(ValueError, match="缺少 LLM 配置"):
        settings.require_llm()


def test_mcp_url_uses_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AMAP_MCP_URL", raising=False)
    settings = Settings(_env_file=None, amap_api_key="test_key")
    assert settings.mcp_url == "https://mcp.amap.com/mcp?key=test_key"


def test_no_real_key_in_project() -> None:
    pattern = re.compile(r"(?i)key=([0-9a-f]{32})\b")
    files = [
        p
        for p in ROOT.rglob("*")
        if p.is_file() and ".venv" not in p.parts and "__pycache__" not in p.parts
    ]
    for path in files:
        if path.suffix not in {".py", ".md", ".toml", ".example", ".txt", ".json", ""}:
            continue
        # .env 是用户本地私有密钥文件（已 gitignore），不属于要提交的代码/文档
        if path.name in {".env", ".env.example"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        assert not pattern.search(text), f"疑似真实 key 出现在 {path}"
