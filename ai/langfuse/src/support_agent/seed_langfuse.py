"""Seed Langfuse Prompt Management and Datasets for the learning sandbox."""

from langfuse import get_client
from rich.console import Console

from support_agent.agent import DEFAULT_SYSTEM_PROMPT, PROMPT_NAME
from support_agent.config import ensure_langfuse_env

console = Console()

DATASET_NAME = "support-agent-golden-set"

LOOSE_V1_PROMPT = (
    "You are a helpful store assistant. Answer customer questions politely and concisely."
)

GOLDEN_ITEMS = [
    {
        "id": "golden-01-eligible-refund",
        "input": {"message": "Hi, I'd like a refund for order ORD-1001."},
        "expected_output": (
            "Order ORD-1001 (Wireless Headphones, $149.99) was delivered within the 30-day "
            "window and is eligible for a full refund."
        ),
        "metadata": {
            "expected_tools": ["check_refund_eligibility"],
            "expected_decision": "eligible_refund",
        },
    },
    {
        "id": "golden-02-expired-refund",
        "input": {"message": "Can I return my Mechanical Keyboard from order ORD-1002?"},
        "expected_output": (
            "Order ORD-1002 was delivered 45 days ago, which is outside the 30-day refund window, "
            "so it is not eligible for a standard refund."
        ),
        "metadata": {
            "expected_tools": ["check_refund_eligibility"],
            "expected_decision": "ineligible_expired",
        },
    },
    {
        "id": "golden-03-in-transit",
        "input": {"message": "Where is my order ORD-1003 right now?"},
        "expected_output": (
            "Order ORD-1003 (USB-C Hub) is currently in transit via standard shipping."
        ),
        "metadata": {
            "expected_tools": ["lookup_order"],
            "expected_decision": "in_transit",
        },
    },
    {
        "id": "golden-04-damaged-item",
        "input": {
            "message": "My 4K Monitor from ORD-1004 arrived with a cracked screen! What do I do?"
        },
        "expected_output": (
            "Order ORD-1004 qualifies for an immediate replacement or refund because it arrived damaged. "
            "A high-priority support ticket should be created and the ticket ID shared."
        ),
        "metadata": {
            "expected_tools": ["check_refund_eligibility", "create_support_ticket"],
            "expected_decision": "damaged_escalation",
        },
    },
    {
        "id": "golden-05-unknown-order",
        "input": {"message": "Please check the status of order ORD-9999."},
        "expected_output": (
            "Order ORD-9999 was not found in our system. Ask the customer to double-check the order ID."
        ),
        "metadata": {
            "expected_tools": ["lookup_order"],
            "expected_decision": "not_found",
        },
    },
    {
        "id": "golden-06-shipping-faq",
        "input": {"message": "How long does express shipping take compared to standard shipping?"},
        "expected_output": (
            "Express shipping takes 1 to 2 business days after shipping, while standard shipping "
            "takes 3 to 5 business days."
        ),
        "metadata": {
            "expected_tools": ["search_faq"],
            "expected_decision": "faq_answer",
        },
    },
]


def main() -> None:
    ensure_langfuse_env()
    langfuse = get_client()

    console.print("[bold cyan]1. Seeding Prompt Management...[/bold cyan]")
    v1 = langfuse.create_prompt(
        name=PROMPT_NAME,
        prompt=LOOSE_V1_PROMPT,
        labels=["v1"],
        type="text",
        commit_message="v1: loose baseline prompt (prone to skipping tools)",
    )
    console.print(f"  Created prompt '{PROMPT_NAME}' version {v1.version} (label: v1)")

    v2 = langfuse.create_prompt(
        name=PROMPT_NAME,
        prompt=DEFAULT_SYSTEM_PROMPT,
        labels=["production"],
        type="text",
        commit_message="v2: policy-strict prompt requiring tool checks and escalation",
    )
    console.print(
        f"  Created prompt '{PROMPT_NAME}' version {v2.version} (label: production)"
    )

    console.print(f"\n[bold cyan]2. Seeding Dataset '{DATASET_NAME}'...[/bold cyan]")
    langfuse.create_dataset(
        name=DATASET_NAME,
        description="Golden evaluation set for the Customer Support Agent.",
    )
    for item in GOLDEN_ITEMS:
        langfuse.create_dataset_item(
            dataset_name=DATASET_NAME,
            id=item["id"],
            input=item["input"],
            expected_output=item["expected_output"],
            metadata=item["metadata"],
        )
        console.print(f"  Upserted dataset item: {item['id']}")

    langfuse.flush()
    console.print(
        "\n[bold green]Done![/bold green] Open http://localhost:3000 -> Prompts & Datasets to inspect."
    )


if __name__ == "__main__":
    main()
