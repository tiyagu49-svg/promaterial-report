"""LLM integration package (DeepSeek / HKGAI backends)."""
from .client import LLMClient, LLMError, LLMResponse, MockLLMClient, ToolCall, make_llm_client, parse_json_loose

__all__ = ["LLMClient", "LLMError", "LLMResponse", "MockLLMClient", "ToolCall", "make_llm_client", "parse_json_loose"]
