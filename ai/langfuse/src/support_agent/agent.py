"""Multi-turn Customer Support Agent instrumented with Langfuse."""

import json
from typing import Any

from langfuse import get_client, observe, propagate_attributes

from support_agent.config import ensure_langfuse_env, get_default_model, get_openai_client
from support_agent.tools import TOOL_SCHEMAS, execute_tool

PROMPT_NAME = "support-agent-system"

DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful, policy-strict customer support agent for an online electronics store.\n"
    "Rules:\n"
    "1. Always call `lookup_order` or `check_refund_eligibility` before making any claim about an order.\n"
    "2. Always call `search_faq` when asked about shipping, warranty, or store policies.\n"
    "3. Never invent order details, dates, or refund approvals. If an order is not found, say so clearly.\n"
    "4. If an item arrived damaged, call `create_support_ticket` with priority='high' and share the ticket ID.\n"
    "5. Politely decline refunds outside the 30-day delivery window."
)


def load_system_prompt(prompt_label: str = "production") -> tuple[str, Any | None]:
    """Fetch the system prompt from Langfuse Prompt Management, falling back locally."""
    ensure_langfuse_env()
    langfuse = get_client()
    try:
        prompt_obj = langfuse.get_prompt(PROMPT_NAME, label=prompt_label, type="text")
        return prompt_obj.compile(), prompt_obj
    except Exception:
        return DEFAULT_SYSTEM_PROMPT, None


class SupportAgent:
    """Stateful multi-turn customer support agent with Langfuse tracing."""

    def __init__(
        self,
        session_id: str,
        user_id: str = "customer-local",
        model: str | None = None,
        prompt_label: str = "production",
    ) -> None:
        self.session_id = session_id
        self.user_id = user_id
        self.model = model or get_default_model()
        self.prompt_label = prompt_label
        self.client = get_openai_client()
        self.system_prompt, self.prompt_obj = load_system_prompt(prompt_label)
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt}
        ]
        self.last_trace_id: str | None = None

    def chat(self, user_message: str) -> dict[str, Any]:
        """Run one user turn with propagated session/user/tag attributes."""
        with propagate_attributes(
            session_id=self.session_id,
            user_id=self.user_id,
            tags=["support-agent", f"prompt:{self.prompt_label}"],
            metadata={"model": self.model, "prompt_label": self.prompt_label},
        ):
            return self._run_turn(user_message)

    @observe(name="support_agent_turn")
    def _run_turn(self, user_message: str) -> dict[str, Any]:
        langfuse = get_client()
        self.last_trace_id = langfuse.get_current_trace_id()
        self.messages.append({"role": "user", "content": user_message})
        tools_used: list[str] = []

        for _ in range(5):
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": self.messages,
                "tools": TOOL_SCHEMAS,
                "temperature": 0.2,
            }
            if self.prompt_obj is not None:
                kwargs["langfuse_prompt"] = self.prompt_obj

            response = self.client.chat.completions.create(**kwargs)
            message = response.choices[0].message

            if not message.tool_calls:
                reply = message.content or ""
                self.messages.append({"role": "assistant", "content": reply})
                return {
                    "response": reply,
                    "tools_used": tools_used,
                    "trace_id": self.last_trace_id,
                }

            self.messages.append(
                {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in message.tool_calls
                    ],
                }
            )

            for tc in message.tool_calls:
                tool_name = tc.function.name
                tools_used.append(tool_name)
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                tool_output = execute_tool(tool_name, args)
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": tool_output,
                    }
                )

        fallback = "I'm sorry, I wasn't able to complete that request within the tool step limit."
        self.messages.append({"role": "assistant", "content": fallback})
        return {
            "response": fallback,
            "tools_used": tools_used,
            "trace_id": self.last_trace_id,
        }
