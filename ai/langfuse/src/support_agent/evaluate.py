"""Run Langfuse Dataset Experiments with programmatic + LLM-as-a-Judge evaluators."""

import argparse
import json
import uuid
from typing import Any

from langfuse import get_client
from langfuse.experiment import Evaluation
from rich.console import Console
from rich.table import Table

from support_agent.agent import SupportAgent
from support_agent.config import ensure_langfuse_env, get_default_model, get_judge_model, get_openai_client
from support_agent.seed_langfuse import DATASET_NAME

console = Console()


def tool_usage_evaluator(
    *,
    input: Any,
    output: Any,
    expected_output: Any,
    metadata: dict[str, Any] | None,
    **kwargs: Any,
) -> Evaluation:
    """Programmatically score whether the agent called all expected tools."""
    expected_tools = set((metadata or {}).get("expected_tools", []))
    actual_tools = set((output or {}).get("tools_used", []))
    if not expected_tools:
        return Evaluation(name="tool_usage_accuracy", value=1.0, comment="No tools required.")

    matched = expected_tools & actual_tools
    score = len(matched) / len(expected_tools)
    return Evaluation(
        name="tool_usage_accuracy",
        value=round(score, 2),
        comment=f"Expected {sorted(expected_tools)}, called {sorted(actual_tools)}",
    )


def build_llm_judge_evaluator(judge_model: str):
    """Create an LLM-as-a-Judge evaluator using OpenRouter."""
    judge_client = get_openai_client()

    def llm_judge_quality(
        *,
        input: Any,
        output: Any,
        expected_output: Any,
        metadata: dict[str, Any] | None,
        **kwargs: Any,
    ) -> Evaluation:
        user_msg = (input or {}).get("message", "")
        agent_reply = (output or {}).get("response", "")
        judge_prompt = (
            "You are grading a customer support AI response.\n"
            f"Customer message: {user_msg}\n"
            f"Expected policy/facts: {expected_output}\n"
            f"Actual agent reply: {agent_reply}\n\n"
            "Score from 0.0 to 1.0 on accuracy, policy adherence, and helpfulness.\n"
            'Respond ONLY with valid JSON: {"score": <float 0.0-1.0>, "reason": "<short explanation>"}'
        )
        resp = judge_client.chat.completions.create(
            model=judge_model,
            messages=[{"role": "user", "content": judge_prompt}],
            temperature=0.0,
        )
        raw = (resp.choices[0].message.content or "").strip()
        try:
            parsed = json.loads(raw)
            score = float(parsed.get("score", 0.0))
            reason = str(parsed.get("reason", ""))
        except Exception:
            score = 0.0
            reason = f"Failed to parse judge JSON: {raw[:120]}"

        return Evaluation(
            name="llm_judge_quality",
            value=max(0.0, min(1.0, score)),
            comment=reason,
        )

    return llm_judge_quality


def run_single_experiment(prompt_label: str, model: str, run_name: str | None = None) -> None:
    """Run one dataset experiment for a given prompt label and model."""
    langfuse = get_client()
    dataset = langfuse.get_dataset(DATASET_NAME)
    judge_model = get_judge_model()
    effective_run_name = run_name or f"prompt-{prompt_label}-{model.split('/')[-1]}-{uuid.uuid4().hex[:4]}"

    console.print(
        f"\n[bold cyan]Running experiment '{effective_run_name}' "
        f"(prompt={prompt_label}, model={model})...[/bold cyan]"
    )

    records: list[dict[str, Any]] = []

    def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
        agent = SupportAgent(
            session_id=f"eval-{effective_run_name}-{item.id}",
            user_id="eval-runner",
            model=model,
            prompt_label=prompt_label,
        )
        result = agent.chat(item.input["message"])
        records.append(
            {
                "id": item.id,
                "tools": ", ".join(result["tools_used"]) or "none",
                "reply": result["response"][:80].replace("\n", " "),
            }
        )
        return result

    result = dataset.run_experiment(
        name=f"support-agent-{prompt_label}",
        run_name=effective_run_name,
        description=f"Evaluate prompt label '{prompt_label}' with model '{model}'",
        task=task,
        evaluators=[tool_usage_evaluator, build_llm_judge_evaluator(judge_model)],
        max_concurrency=2,
        metadata={"prompt_label": prompt_label, "model": model, "judge_model": judge_model},
    )

    table = Table(title=f"Experiment Summary: {effective_run_name}")
    table.add_column("Dataset Item", style="cyan")
    table.add_column("Tools Called", style="magenta")
    table.add_column("Reply Preview", style="white")
    for rec in records:
        table.add_row(rec["id"], rec["tools"], rec["reply"] + "...")
    console.print(table)
    console.print(result.format())


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the Support Agent on Langfuse Datasets")
    parser.add_argument("--prompt-label", default="production", help="Prompt label (default: production)")
    parser.add_argument("--model", default=None, help="OpenRouter model override")
    parser.add_argument("--run-name", default=None, help="Custom Langfuse experiment run name")
    parser.add_argument(
        "--compare-prompts",
        action="store_true",
        help="Run both 'v1' and 'production' prompts back-to-back for side-by-side comparison",
    )
    args = parser.parse_args()

    ensure_langfuse_env()
    model = args.model or get_default_model()

    if args.compare_prompts:
        run_single_experiment("v1", model)
        run_single_experiment("production", model)
    else:
        run_single_experiment(args.prompt_label, model, run_name=args.run_name)

    get_client().flush()
    console.print(
        "\n[bold green]Evaluation complete![/bold green] "
        "Open http://localhost:3000 -> Datasets -> support-agent-golden-set to compare runs."
    )


if __name__ == "__main__":
    main()
