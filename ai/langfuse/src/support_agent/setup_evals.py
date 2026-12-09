"""Configure an OpenRouter LLM connection, managed Evaluator, and Evaluation Rule in Langfuse."""

from langfuse import get_client
from langfuse.api.evaluation_commons.types.evaluation_rule_filter import (
    EvaluationRuleFilter_StringOptions,
)
from langfuse.api.evaluation_commons.types.evaluation_rule_options_filter_operator import (
    EvaluationRuleOptionsFilterOperator,
)
from langfuse.api.evaluation_commons.types.evaluator_output_definition import (
    EvaluatorOutputDefinition_Numeric,
)
from langfuse.api.evaluation_commons.types.prompt_variable_mapping_input import (
    PromptVariableMappingInput,
)
from langfuse.api.evaluation_commons.types.prompt_variable_mapping_source import (
    PromptVariableMappingSource,
)
from langfuse.api.evaluation_rules.types.evaluation_rule_evaluator_assignment_input import (
    EvaluationRuleEvaluatorAssignmentInput,
)
from langfuse.api.evaluators.types.create_evaluator_request import CreateEvaluatorRequest_LlmAsJudge
from langfuse.api.evaluators.types.evaluator_model_config import EvaluatorModelConfig
from langfuse.api.llm_connections.types.llm_adapter import LlmAdapter
from rich.console import Console

from support_agent.config import (
    OPENROUTER_BASE_URL,
    ensure_langfuse_env,
    get_judge_model,
    get_openrouter_api_key,
)

console = Console()

PROVIDER_NAME = "openrouter"
EVALUATOR_NAME = "support-agent-helpfulness"
RULE_NAME = "support-agent-live-eval"


def main() -> None:
    ensure_langfuse_env()
    judge_model = get_judge_model()
    api_key = get_openrouter_api_key()
    langfuse = get_client()

    conn = langfuse.api.llm_connections.upsert(
        provider=PROVIDER_NAME,
        adapter=LlmAdapter.OPEN_AI,
        secret_key=api_key,
        base_url=OPENROUTER_BASE_URL,
        custom_models=[judge_model],
        with_default_models=False,
    )
    console.print(f"[green]LLM connection ready:[/green] {conn.provider} ({judge_model})")

    existing_evals = langfuse.api.evaluators.list().data
    evaluator = next((ev for ev in existing_evals if ev.name == EVALUATOR_NAME), None)
    if evaluator is None:
        evaluator = langfuse.api.evaluators.create(
            request=CreateEvaluatorRequest_LlmAsJudge(
                name=EVALUATOR_NAME,
                description="Grades customer support replies for accuracy, policy adherence, and helpfulness.",
                prompt=(
                    "You are grading a customer support AI response.\n"
                    "Customer input: {{input}}\n"
                    "Agent output: {{output}}\n\n"
                    "Score from 0.0 (incorrect or unhelpful) to 1.0 (accurate, policy-compliant, and helpful)."
                ),
                model_config_=EvaluatorModelConfig(provider=PROVIDER_NAME, model=judge_model),
                variable_mapping=[
                    PromptVariableMappingInput(
                        variable="input", source=PromptVariableMappingSource.INPUT
                    ),
                    PromptVariableMappingInput(
                        variable="output", source=PromptVariableMappingSource.OUTPUT
                    ),
                ],
                output_definition=EvaluatorOutputDefinition_Numeric(
                    min_value=0.0,
                    max_value=1.0,
                    score_reasoning_instructions="One-sentence justification for the score.",
                    score_value_instructions="Float between 0.0 and 1.0.",
                ),
            )
        )
        console.print(f"[green]Evaluator created:[/green] {evaluator.name} (id={evaluator.id})")
    else:
        console.print(f"[yellow]Evaluator already exists:[/yellow] {evaluator.name} (id={evaluator.id})")

    existing_rules = langfuse.api.evaluation_rules.list().data
    rule = next((r for r in existing_rules if r.name == RULE_NAME), None)
    if rule is None:
        rule = langfuse.api.evaluation_rules.create(
            name=RULE_NAME,
            enabled=True,
            sampling=1.0,
            filter=[
                EvaluationRuleFilter_StringOptions(
                    column="name",
                    operator=EvaluationRuleOptionsFilterOperator.ANY_OF,
                    value=["support_agent_turn"],
                )
            ],
            evaluator_assignments=[
                EvaluationRuleEvaluatorAssignmentInput(evaluator_id=evaluator.id)
            ],
        )
        console.print(f"[green]Evaluation rule created:[/green] {rule.name} (id={rule.id})")
    else:
        console.print(f"[yellow]Evaluation rule already exists:[/yellow] {rule.name} (id={rule.id})")


if __name__ == "__main__":
    main()
