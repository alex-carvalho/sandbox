"""Simulate realistic multi-turn customer sessions to populate Langfuse traces."""

from langfuse import get_client
from rich.console import Console
from rich.panel import Panel

from support_agent.agent import SupportAgent
from support_agent.config import ensure_langfuse_env

console = Console()

SCENARIOS = [
    {
        "session_id": "sim-session-01",
        "user_id": "alice.chen",
        "feedback": 1.0,
        "feedback_comment": "Quick and clear refund check",
        "turns": [
            "Hi! Can I check the status of order ORD-1001?",
            "Great, I want to return the headphones for a refund. Is it eligible?",
        ],
    },
    {
        "session_id": "sim-session-02",
        "user_id": "marcus.vance",
        "feedback": 1.0,
        "feedback_comment": "Polite policy explanation",
        "turns": [
            "I bought a keyboard in order ORD-1002 and want a refund.",
            "Is there any warranty on electronics if a key stops working?",
        ],
    },
    {
        "session_id": "sim-session-03",
        "user_id": "priya.nair",
        "feedback": 1.0,
        "feedback_comment": "Accurate shipping info",
        "turns": [
            "Where is my order ORD-1003?",
            "How many business days does standard shipping usually take?",
        ],
    },
    {
        "session_id": "sim-session-04",
        "user_id": "diego.morales",
        "feedback": 1.0,
        "feedback_comment": "Escalated damaged monitor with ticket",
        "turns": [
            "My 4K Monitor from ORD-1004 arrived damaged! Please help.",
        ],
    },
    {
        "session_id": "sim-session-05",
        "user_id": "unknown.customer",
        "feedback": 0.0,
        "feedback_comment": "Order did not exist in system",
        "turns": [
            "Check order ORD-9999 please.",
            "Oh, what about express shipping times for a new order?",
        ],
    },
]


def main() -> None:
    ensure_langfuse_env()
    langfuse = get_client()

    console.print("[bold cyan]Running simulated customer support sessions...[/bold cyan]\n")

    for scenario in SCENARIOS:
        agent = SupportAgent(
            session_id=scenario["session_id"],
            user_id=scenario["user_id"],
        )
        console.print(
            Panel(
                f"Session: [bold]{scenario['session_id']}[/bold] | User: {scenario['user_id']}",
                style="blue",
            )
        )
        last_trace_id = None
        for turn in scenario["turns"]:
            console.print(f"[bold yellow]User:[/bold yellow] {turn}")
            result = agent.chat(turn)
            last_trace_id = result["trace_id"]
            tools_str = ", ".join(result["tools_used"]) or "none"
            console.print(f"[bold green]Agent:[/bold green] {result['response']}")
            console.print(f"[dim]Tools used: {tools_str} | Trace: {last_trace_id}[/dim]\n")

        if last_trace_id:
            langfuse.create_score(
                trace_id=last_trace_id,
                name="user_feedback",
                value=scenario["feedback"],
                data_type="NUMERIC",
                comment=scenario["feedback_comment"],
            )

    langfuse.flush()
    console.print(
        "[bold green]Simulation complete![/bold green] "
        "Open http://localhost:3000 -> Traces & Sessions to inspect."
    )


if __name__ == "__main__":
    main()
