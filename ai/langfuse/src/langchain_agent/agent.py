"""LangChain Customer Support Agent instrumented with Langfuse CallbackHandler."""

import os
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langfuse import propagate_attributes
from langfuse.langchain import CallbackHandler

from support_agent.config import (
    DEFAULT_SYSTEM_PROMPT,
    OPENROUTER_BASE_URL,
    ensure_langfuse_env,
    get_default_model,
    get_openrouter_api_key,
)
from support_agent.tools import (
    check_refund_eligibility as _check_refund_eligibility,
    create_support_ticket as _create_support_ticket,
    lookup_order as _lookup_order,
    search_faq as _search_faq,
)


@tool
def search_faq(query: str, top_k: int = 2) -> list[dict[str, Any]]:
    """Search store FAQ and policy documents (shipping, refunds, warranty, damaged items)."""
    return _search_faq(query, top_k=top_k)


@tool
def lookup_order(order_id: str) -> dict[str, Any]:
    """Fetch order details and status by order ID (e.g., ORD-1001)."""
    return _lookup_order(order_id)


@tool
def check_refund_eligibility(order_id: str) -> dict[str, Any]:
    """Check if an order qualifies for a refund under the 30-day policy."""
    return _check_refund_eligibility(order_id)


@tool
def create_support_ticket(order_id: str, reason: str, priority: str = "normal") -> dict[str, Any]:
    """Create a support ticket for damaged items or issues requiring human escalation."""
    return _create_support_ticket(order_id, reason, priority=priority)


LANGCHAIN_TOOLS = [search_faq, lookup_order, check_refund_eligibility, create_support_ticket]

SYSTEM_PROMPT = os.getenv("SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT)


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        ]
        return "".join(parts)
    return str(content)


class LangChainSupportAgent:
    """Multi-turn customer support agent built with LangChain and traced by Langfuse."""

    def __init__(
        self,
        session_id: str,
        user_id: str = "customer-local",
        model: str | None = None,
        system_prompt: str | None = None,
    ) -> None:
        ensure_langfuse_env()
        self.session_id = session_id
        self.user_id = user_id
        self.model = model or get_default_model()
        self.system_prompt = system_prompt or SYSTEM_PROMPT

        llm = ChatOpenAI(
            model=self.model,
            base_url=OPENROUTER_BASE_URL,
            api_key=get_openrouter_api_key(),
            temperature=0.2,
        )
        self.executor = create_agent(
            model=llm,
            tools=LANGCHAIN_TOOLS,
            system_prompt=self.system_prompt,
        )
        self.messages: list[BaseMessage] = []
        self.last_trace_id: str | None = None

    def chat(self, user_message: str) -> dict[str, Any]:
        """Run one user turn with Langfuse CallbackHandler and propagated attributes."""
        prev_len = len(self.messages)
        input_messages = [*self.messages, HumanMessage(content=user_message)]
        handler = CallbackHandler()

        with propagate_attributes(
            session_id=self.session_id,
            user_id=self.user_id,
            tags=["support-agent", "langchain"],
            metadata={
                "model": self.model,
                "framework": "langchain",
            },
        ):
            result = self.executor.invoke(
                {"messages": input_messages},
                config={"callbacks": [handler], "run_name": "support_agent_turn"},
            )

        self.messages = result["messages"]
        self.last_trace_id = handler.last_trace_id

        new_messages = self.messages[prev_len:]
        tools_used = [
            tc["name"]
            for msg in new_messages
            if isinstance(msg, AIMessage) and msg.tool_calls
            for tc in msg.tool_calls
        ]

        reply = ""
        for msg in reversed(new_messages):
            if isinstance(msg, AIMessage) and msg.content:
                reply = _extract_text(msg.content)
                break

        return {
            "response": reply,
            "tools_used": tools_used,
            "trace_id": self.last_trace_id,
        }
