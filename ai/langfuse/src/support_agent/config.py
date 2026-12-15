"""Configuration helpers for OpenRouter and Langfuse."""

import os
from dotenv import load_dotenv
from langfuse.openai import OpenAI

load_dotenv()

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
PLACEHOLDER_KEY = "your-openrouter-api-key-here"

DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful, policy-strict customer support agent for an online electronics store.\n"
    "Rules:\n"
    "1. Always call `lookup_order` or `check_refund_eligibility` before making any claim about an order.\n"
    "2. Always call `search_faq` when asked about shipping, warranty, or store policies.\n"
    "3. Never invent order details, dates, or refund approvals. If an order is not found, say so clearly.\n"
    "4. If an item arrived damaged, call `create_support_ticket` with priority='high' and share the ticket ID.\n"
    "5. Politely decline refunds outside the 30-day delivery window."
)


def ensure_langfuse_env() -> None:
    """Ensure local Langfuse environment variables have sensible defaults."""
    os.environ.setdefault("LANGFUSE_PUBLIC_KEY", "pk-lf-local")
    os.environ.setdefault("LANGFUSE_SECRET_KEY", "sk-lf-local")
    os.environ.setdefault("LANGFUSE_BASE_URL", "http://localhost:3000")
    os.environ.setdefault("LANGFUSE_HOST", os.environ["LANGFUSE_BASE_URL"])


def get_openrouter_api_key() -> str:
    """Return the OpenRouter API key or raise a clear error if unconfigured."""
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key or api_key == PLACEHOLDER_KEY:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not configured. "
            "Add your OpenRouter API key to .env before running the agent."
        )
    return api_key


def get_openai_client() -> OpenAI:
    """Return a Langfuse-wrapped OpenAI client pointed at OpenRouter."""
    ensure_langfuse_env()
    return OpenAI(
        base_url=OPENROUTER_BASE_URL,
        api_key=get_openrouter_api_key(),
    )


def get_default_model() -> str:
    """Return the configured OpenRouter model for the support agent."""
    return os.getenv("OPENROUTER_MODEL", "anthropic/claude-haiku-5.5").strip()


def get_judge_model() -> str:
    """Return the configured OpenRouter model for LLM-as-a-Judge evaluation."""
    return os.getenv("OPENROUTER_JUDGE_MODEL", get_default_model()).strip()
