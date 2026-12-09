"""Mock e-commerce FAQ knowledge base, orders, and ticket store."""

from datetime import date, timedelta


def _days_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


FAQ_DOCS: list[dict[str, str]] = [
    {
        "id": "faq-refund-window",
        "title": "30-Day Refund Policy",
        "content": (
            "Customers may request a full refund within 30 days of the delivery date. "
            "Items must be in original condition unless they arrived damaged or defective. "
            "Orders delivered more than 30 days ago are outside the standard refund window."
        ),
    },
    {
        "id": "faq-damaged-items",
        "title": "Damaged or Defective Items",
        "content": (
            "If an item arrives damaged or defective, customers qualify for an immediate "
            "replacement or full refund regardless of standard restocking rules. "
            "Support agents must create a high-priority support ticket to process damaged item claims."
        ),
    },
    {
        "id": "faq-standard-shipping",
        "title": "Standard Shipping Timeframes",
        "content": (
            "Standard shipping takes 3 to 5 business days after the order ships. "
            "Tracking numbers are emailed once the carrier scans the package."
        ),
    },
    {
        "id": "faq-express-shipping",
        "title": "Express Shipping Timeframes",
        "content": (
            "Express shipping takes 1 to 2 business days after the order ships. "
            "Orders placed before 2:00 PM local time ship the same business day."
        ),
    },
    {
        "id": "faq-warranty",
        "title": "Electronics Warranty",
        "content": (
            "All electronics include a 1-year manufacturer warranty covering hardware defects "
            "from the delivery date. Accidental physical damage is not covered under warranty."
        ),
    },
    {
        "id": "faq-privacy",
        "title": "Account and Order Privacy",
        "content": (
            "Support agents only share order details when a valid order ID is provided "
            "and never fabricate tracking numbers, dates, or refund confirmations."
        ),
    },
]


ORDERS: dict[str, dict] = {
    "ORD-1001": {
        "order_id": "ORD-1001",
        "customer_name": "Alice Chen",
        "item": "Wireless Headphones",
        "amount_usd": 149.99,
        "status": "delivered",
        "ordered_date": _days_ago(9),
        "delivered_date": _days_ago(5),
        "shipping_method": "standard",
        "notes": "",
    },
    "ORD-1002": {
        "order_id": "ORD-1002",
        "customer_name": "Marcus Vance",
        "item": "Mechanical Keyboard",
        "amount_usd": 189.00,
        "status": "delivered",
        "ordered_date": _days_ago(50),
        "delivered_date": _days_ago(45),
        "shipping_method": "standard",
        "notes": "",
    },
    "ORD-1003": {
        "order_id": "ORD-1003",
        "customer_name": "Priya Nair",
        "item": "USB-C Hub",
        "amount_usd": 59.50,
        "status": "in_transit",
        "ordered_date": _days_ago(3),
        "shipped_date": _days_ago(2),
        "delivered_date": None,
        "shipping_method": "standard",
        "notes": "Carrier scan in regional hub",
    },
    "ORD-1004": {
        "order_id": "ORD-1004",
        "customer_name": "Diego Morales",
        "item": "4K Monitor",
        "amount_usd": 399.00,
        "status": "delivered",
        "ordered_date": _days_ago(6),
        "delivered_date": _days_ago(3),
        "shipping_method": "express",
        "notes": "reported damaged on arrival",
    },
    "ORD-1005": {
        "order_id": "ORD-1005",
        "customer_name": "Hannah Kim",
        "item": "Laptop Stand",
        "amount_usd": 45.00,
        "status": "cancelled",
        "ordered_date": _days_ago(4),
        "delivered_date": None,
        "shipping_method": "standard",
        "notes": "Cancelled before shipment",
    },
}


TICKETS: list[dict] = []
