"""Interactive CLI chat for testing the Customer Support Agent live."""

import argparse
import uuid

from langfuse import get_client
from rich.console import Console
from rich.panel import Panel

from support_agent.agent import SupportAgent
from support_agent.config import ensure_langfuse_env

console = Console()


def main() -> None:
    parser = argparse.ArgumentParser(description="Interactive Customer Support Agent CLI")
    parser.add_argument("--model", default=None, help="OpenRouter model override")
    parser.add_argument(
        "--prompt-label",
        default="production",
        help="Langfuse prompt label to load (default: production)",
    )
    parser.add_argument("--user-id", default="cli-user", help="User ID for Langfuse traces")
    args = parser.parse_args()

    ensure_langfuse_env()
    langfuse = get_client()
    session_id = f"cli-{uuid.uuid4().hex[:8]}"

    agent = SupportAgent(
        session_id=session_id,
        user_id=args.user_id,
        model=args.model,
        prompt_label=args.prompt_label,
    )

    console.print(
        Panel(
            f"Customer Support Agent Ready\n"
            f"Session: [bold]{session_id}[/bold] | Model: [bold]{agent.model}[/bold] | "
            f"Prompt label: [bold]{args.prompt_label}[/bold]\n"
            f"Try order IDs: ORD-1001, ORD-1002, ORD-1003, ORD-1004, ORD-1005\n"
            f"Type 'exit' or 'quit' to end.",
            title="Langfuse Sandbox",
            style="cyan",
        )
    )

    while True:
        try:
            user_input = console.input("\n[bold yellow]You:[/bold yellow] ").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit"}:
            break

        result = agent.chat(user_input)
        tools_str = ", ".join(result["tools_used"]) or "none"
        console.print(f"\n[bold green]Agent:[/bold green] {result['response']}")
        console.print(f"[dim]Tools: {tools_str} | Trace: {result['trace_id']}[/dim]")

        feedback = console.input(
            "[dim]Rate response (+ for good, - for bad, Enter to skip):[/dim] "
        ).strip()
        if feedback in {"+", "-"} and result["trace_id"]:
            score_val = 1.0 if feedback == "+" else 0.0
            langfuse.create_score(
                trace_id=result["trace_id"],
                name="user_feedback",
                value=score_val,
                data_type="NUMERIC",
                comment="Interactive CLI rating",
            )
            console.print("[dim]Feedback logged to Langfuse.[/dim]")

    langfuse.flush()
    console.print("\n[bold cyan]Session ended and traces flushed to Langfuse.[/bold cyan]")


if __name__ == "__main__":
    main()
