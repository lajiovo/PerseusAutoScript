"""Gemini 基础客户端启动模块（仅保留代理与密钥配置、Client 构建）"""

from google import genai
from google.genai import types
from core.xConfig import get_config

PROXY_URL = get_config("proxy.http")
API_KEY = get_config("ai.gemini.api_key")
MODEL = get_config("ai.gemini.model")
DEFAULT_MODEL = (MODEL or "").strip() or "gemini-2.5-flash"


def build_client(api_key: str = API_KEY, proxy_url: str = PROXY_URL) -> genai.Client:
    """构建 genai.Client（支持可选局部代理，不污染全局环境变量）"""
    if proxy_url:
        http_options = types.HttpOptions(
            client_args={"proxy": proxy_url},
            async_client_args={"proxy": proxy_url},
        )
        return genai.Client(api_key=api_key, http_options=http_options)
    return genai.Client(api_key=api_key)


# 兼容旧内部命名
_build_client = build_client
