from __future__ import annotations

import re


def clean_name(raw: str | None) -> str | None:
    if not raw:
        return None
    name = " ".join(raw.split())
    if not (2 <= len(name) <= 50):
        return None
    return name


def normalize_phone(raw: str | None) -> str | None:
    """Приводит номер к виду '+79001234567', иначе None."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    if not (10 <= len(digits) <= 15):
        return None
    return "+" + digits
