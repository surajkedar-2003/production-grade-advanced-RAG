import logfire
from openai import OpenAI
from langchain_openai import ChatOpenAI

from app.config import settings

LITELLM_GATEWAY_URL = "http://localhost:4000/v1"

# Native OpenAI-compatible client pointing to our local LiteLLM Gateway.
# Routing, fallback across the rag-chat pool, retries, and Redis caching
# are handled centrally by the LiteLLM container.
litellm_client = OpenAI(
    api_key=settings.LITELLM_API_KEY,
    base_url=LITELLM_GATEWAY_URL,
)
logfire.instrument_openai(litellm_client)


def get_langchain_llm(feature: str = "rag") -> ChatOpenAI:
    """
    Returns a LiteLLM-backed ChatOpenAI — a drop-in for ChatGroq in LangChain nodes.

    Why ChatOpenAI and not ChatGroq:
      LiteLLM exposes an OpenAI-compatible endpoint at LITELLM_GATEWAY_URL.
      ChatOpenAI supports base_url (points at local LiteLLM) and extra_body (passes
      metadata for tracking in the LiteLLM UI). Fallback and Redis caching are
      configured in the LiteLLM Admin UI under the 'rag-chat' model alias.
    """
    return ChatOpenAI(
        api_key=settings.LITELLM_API_KEY,
        base_url=LITELLM_GATEWAY_URL,
        model="rag-chat",
        temperature=0,
        max_retries=2,
        extra_body={
            "metadata": {
                "feature": feature,
                "user": "rag-system",
                "environment": "production",
            }
        },
    )

def extract_cache_status(raw_response) -> str:
    """
    Detect whether LiteLLM served the response from Redis cache.
    LiteLLM includes 'x-litellm-cache-key' when a response is retrieved from cache.
    """
    headers = {k.lower(): v for k, v in getattr(raw_response, "headers", {}).items()}

    # LiteLLM returns x-litellm-cache-key when serving a cached response
    if headers.get("x-litellm-cache-key"):
        return "HIT"

    # Fallback check if a custom/reverse proxy sets x-cache
    if headers.get("x-cache", "").upper() == "HIT":
        return "HIT"

    return "MISS"
