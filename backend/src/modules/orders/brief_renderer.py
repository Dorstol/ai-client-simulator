from __future__ import annotations

import hashlib
import re
import uuid

from beartype import beartype

from src.modules.orders.exceptions import UnfilledPlaceholder

FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Jamie", "Avery", "Quinn", "Reese",
    "Skyler", "Cameron", "Drew", "Robin", "Sam", "Charlie", "Dana", "Evan", "Harper", "Kelly",
]  # fmt: skip
SURNAMES = [
    "Carter", "Bennett", "Hayes", "Brooks", "Foster", "Grant", "Hughes", "Kendall", "Lawson",
    "Mercer", "Nolan", "Parker", "Reynolds", "Sinclair", "Turner", "Vaughn", "Walker", "Whitman",
    "Young", "Ellis",
]  # fmt: skip

TOKEN = re.compile(r"\{\{|\}\}|\{(\w+)\}")


@beartype
def order_seed(user_id: uuid.UUID, library_order_id: uuid.UUID) -> str:
    return f"{user_id}:{library_order_id}"


def _stable_index(seed: str, key: str, size: int) -> int:
    digest = hashlib.sha256(f"{seed}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % size


@beartype
class BriefRenderer:
    def render(self, template: str, placeholders: dict[str, list[str]], seed: str) -> str:
        def replace(match: re.Match[str]) -> str:
            if match.group(0) == "{{":
                return "{"
            if match.group(0) == "}}":
                return "}"
            key = match.group(1)
            choices = placeholders.get(key)
            if not choices:
                raise UnfilledPlaceholder(key)
            return choices[_stable_index(seed, key, len(choices))]

        return TOKEN.sub(replace, template)

    def pick_client_name(self, seed: str) -> str:
        first = FIRST_NAMES[_stable_index(seed, "client_first_name", len(FIRST_NAMES))]
        last = SURNAMES[_stable_index(seed, "client_surname", len(SURNAMES))]
        return f"{first} {last}"
