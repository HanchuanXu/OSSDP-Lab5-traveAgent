"""环境变量配置。所有密钥只从环境变量 / .env 读取。"""
from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDERS = {"", "your_amap_key_here", "your_llm_key_here", "changeme"}


def _is_placeholder(value: str | None) -> bool:
    return value is None or value.strip() in _PLACEHOLDERS or value.strip().startswith("your_")


class Settings(BaseSettings):
    amap_api_key: str | None = None
    amap_mcp_url: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str = "deepseek-chat"
    mcp_timeout: float = Field(default=15.0, gt=0)
    mcp_min_interval: float = Field(default=0.35, ge=0)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @property
    def has_amap(self) -> bool:
        return not _is_placeholder(self.amap_mcp_url) or not _is_placeholder(self.amap_api_key)

    @property
    def has_llm(self) -> bool:
        return all(
            not _is_placeholder(v)
            for v in (self.llm_base_url, self.llm_api_key, self.llm_model)
        )

    @property
    def mcp_url(self) -> str:
        """构造高德 MCP URL。完整 URL 优先，否则用 API key 拼接。"""
        if not _is_placeholder(self.amap_mcp_url):
            return str(self.amap_mcp_url)
        if _is_placeholder(self.amap_api_key):
            raise ValueError("缺少 AMAP_API_KEY：请在 .env 中填入高德 Web 服务 Key")
        return f"https://mcp.amap.com/mcp?key={quote(str(self.amap_api_key), safe='')}"

    def require_llm(self) -> tuple[str, str, str]:
        if not self.has_llm:
            raise ValueError("缺少 LLM 配置：请设置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")
        return str(self.llm_base_url), str(self.llm_api_key), self.llm_model


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
