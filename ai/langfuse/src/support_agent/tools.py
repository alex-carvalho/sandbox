"""Traced tools for the Customer Support Agent."""

import json
import re
from datetime import date
from typing import Any

from langfuse import observe

from support_agent.data import FAQ_DOCS, ORDERS, TICKETS


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


@observe(as_type="retriever")
def search_faq(query: str, top_k: int = 2) -> list[dict[str, Any]]:
    """Search the store FAQ knowledge base using simple token overlap."""
    query_tokens = _tokenize(query)
    scored: list[tuple[int, dict[str, str]]] = []
    for doc in FAQ_DOCS:
        doc_tokens = _tokenize(f"{doc['title']} {doc['content']}")
        overlap = len(query_tokens & doc_tokens)
        if overlap > 0:
            scored.append((overlap, doc))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        {"id": doc["id"], "title": doc["title"], "content": doc["content"], "score": score}
        for score, doc in scored[:top_k]
    ]


@observe(as_type="tool")
def lookup_order(order_id: str) -> dict[str, Any]:
    """Look up an order by its ID (e.g. ORD-1001)."""
    normalized = order_id.strip().upper()
    order = ORDERS.get(normalized)
    if not order:
        return {"found": False, "order_id": normalized, "error": f"Order {normalized} not found."}
    return {"found": True, **order}


@observe(as_type="tool")
def check_refund_eligibility(order_id: str) -> dict[str, Any]:
    """Check whether an order is eligible for a refund under store policy."""
    normalized = order_id.strip().upper()
    order = ORDERS.get(normalized)
    if not order:
        return {
            "found": False,
            "order_id": normalized,
            "eligible": False,
            "reason": f"Order {normalized} was not found.",
        }

    status = order["status"]
    if status == "cancelled":
        return {
            "found": True,
            "order_id": normalized,
            "eligible": False,
            "reason": "Order was already cancelled before shipment.",
        }
    if status == "in_transit":
        return {
            "found": True,
            "order_id": normalized,
            "eligible": False,
            "reason": "Order is still in transit. Refunds can be requested after delivery.",
        }

    delivered_str = order.get("delivered_date")
    if not delivered_str:
        return {
            "found": True,
            "order_id": normalized,
            "eligible": False,
            "reason": "Delivery date is unavailable.",
        }

    days_since_delivery = (date.today() - date.fromisoformat(delivered_str)).days
    damaged = "damaged" in order.get("notes", "").lower()

    if damaged:
        return {
            "found": True,
            "order_id": normalized,
            "eligible": True,
            "days_since_delivery": days_since_delivery,
            "requires_ticket": True,
            "reason": "Item was reported damaged on arrival; eligible for immediate replacement or refund via support ticket.",
        }

    if days_since_delivery <= 30:
        return {
            "found": True,
            "order_id": normalized,
            "eligible": True,
            "days_since_delivery": days_since_delivery,
            "requires_ticket": False,
            "reason": f"Delivered {days_since_delivery} days ago, within the 30-day refund window.",
        }

    return {
        "found": True,
        "order_id": normalized,
        "eligible": False,
        "days_since_delivery": days_since_delivery,
        "requires_ticket": False,
        "reason": f"Delivered {days_since_delivery} days ago, which is outside the 30-day refund window.",
    }


@observe(as_type="tool")
def create_support_ticket(order_id: str, reason: str, priority: str = "normal") -> dict[str, Any]:
    """Create a support ticket for escalations such as damaged items or special reviews."""
    normalized = order_id.strip().upper()
    ticket = {
        "ticket_id": f"TKT-{len(TICKETS) + 101}",
        "order_id": normalized,
        "reason": reason,
        "priority": priority,
        "status": "open",
    }
    TICKETS.append(ticket)
    return ticket


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_faq",
            "description": "Search store FAQ and policy documents (shipping, refunds, warranty, damaged items).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keywords or question."},
                    "top_k": {"type": "integer", "description": "Max documents to return.", "default": 2},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_order",
            "description": "Fetch order details and status by order ID (e.g., ORD-1001).",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string", "description": "The order identifier."},
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_refund_eligibility",
            "description": "Check if an order qualifies for a refund under the 30-day policy.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string", "description": "The order identifier."},
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_support_ticket",
            "description": "Create a support ticket for damaged items or issues requiring human escalation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string", "description": "The related order identifier."},
                    "reason": {"type": "string", "description": "Summary of the issue."},
                    "priority": {
                        "type": "string",
                        "enum": ["normal", "high"],
                        "description": "Ticket priority.",
                        "default": "normal",
                    },
                },
                "required": ["order_id", "reason"],
            },
        },
    },
]

_TOOL_REGISTRY = {
    "search_faq": search_faq,
    "lookup_order": lookup_order,
    "check_refund_eligibility": check_refund_eligibility,
    "create_support_ticket": create_support_ticket,
}


def execute_tool(name: str, arguments: dict[str, Any]) -> str:
    """Execute a registered tool by name and return JSON output."""
    func = _TOOL_REGISTRY.get(name)
    if func is None:
        return json.dumps({"error": f"Unknown tool: {name}"})
    result = func(**arguments)
    return json.dumps(result)
