"""
Twilio utilities shared across main.py and whatsapp_workflow_routes.py.

Extracted here to avoid circular imports (main.py cannot be imported by route
files, but both main.py and route files need _normalize_wa).
"""


def _normalize_wa(number: str) -> str:
    """Ensure number has whatsapp: prefix and leading +."""
    n = number.strip().replace(" ", "")
    if not n.startswith("whatsapp:"):
        n = "whatsapp:" + (n if n.startswith("+") else "+" + n)
    return n
