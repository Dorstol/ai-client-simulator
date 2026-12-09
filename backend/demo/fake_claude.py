"""A stand-in for the Anthropic Messages API, so the demo runs without a key.

It answers in the JSON contracts of the client chat and the review, agrees on terms the freelancer
proposes (pulled into the order's budget and timeline) and writes a fixed review.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast

from beartype import beartype

REPLY_DELAY_SECONDS = 3
DEFAULT_PORT = 8090
SCOPE = "Everything in the brief"
AGREED_MARKER = "nothing left to agree on"
TAG = re.compile(r"</?freelancer_message>")

_MONEY = r"\$([\d,]+(?:\.\d{2})?)"
BUDGET = re.compile(
    rf"between {_MONEY} and {_MONEY} in total and expect the work in about (\d+) days"
)
_NUMBER = r"(\d{1,3}(?:[ , ]\d{3})+|\d+)(?:\.(\d{2}))?"
PRICE_BEFORE = re.compile(rf"\$\s?{_NUMBER}")
PRICE_AFTER = re.compile(rf"{_NUMBER}\s?(?:\$|usd\b|dollars?\b|долл)", re.IGNORECASE)
DAYS = re.compile(r"(\d+)\s*(?:days?\b|дн|días?\b|dias?\b)", re.IGNORECASE)


def _cents(dollars: str, cents: str | None = None) -> int:
    return int(re.sub(r"[ , ]", "", dollars)) * 100 + int(cents or 0)


def _money(cents: int) -> str:
    dollars, rest = divmod(cents, 100)
    return f"${dollars:,}" if rest == 0 else f"${dollars:,}.{rest:02d}"


@beartype
def parse_budget(system: str) -> tuple[int, int, int] | None:
    match = BUDGET.search(system)
    if match is None:
        return None
    low, high, days = match.groups()
    return _cents(*low.split(".")), _cents(*high.split(".")), int(days)


@beartype
def parse_offer(text: str) -> tuple[int | None, int | None]:
    text = TAG.sub(" ", text)
    price_match = PRICE_BEFORE.search(text) or PRICE_AFTER.search(text)
    days_match = DAYS.search(text)
    price = _cents(price_match.group(1), price_match.group(2)) if price_match else None
    days = int(days_match.group(1)) if days_match else None
    return price, days


@beartype
def chat_reply(system: str, last_user_text: str) -> dict[str, object]:
    def reply(text: str, terms: dict[str, object] | None = None) -> dict[str, object]:
        return {"text": text, "delay_seconds": REPLY_DELAY_SECONDS, "agreed_terms": terms}

    if AGREED_MARKER in system:
        return reply("Great, thanks! I'm waiting for the link when it's ready.")
    budget = parse_budget(system)
    price, days = parse_offer(last_user_text)
    if budget is None or price is None or days is None:
        return reply(
            "Thanks for getting in touch! What would you charge for the whole brief, "
            "and how many days do you need?"
        )
    low, high, deadline = budget
    notes: list[str] = []
    if price > high:
        notes.append(f"I can't go above {_money(high)}.")
    if days > deadline:
        notes.append(f"I need it within {deadline} days.")
    # Production accepts prices down to half the budget's lower bound; below that, counter at it.
    agreed_price = min(price, high) if 2 * price >= low else low
    agreed_days = min(max(days, 1), deadline)
    notes.append(
        f"Deal: {_money(agreed_price)} for everything in the brief, "
        f"ready in {agreed_days} days. Let's start!"
    )
    return reply(
        " ".join(notes),
        {"price_cents": agreed_price, "deadline_days": agreed_days, "scope": SCOPE},
    )


@beartype
def review_reply() -> dict[str, object]:
    return {
        "communication_score": 80,
        "strengths": ["Agreed on price and timeline quickly", "Delivered a working link"],
        "gaps": ["Ask about the details the brief leaves open before starting"],
        "review_text": (
            "Thanks for the work! The site is up and we got what we agreed on. "
            "(Stand-in review: run make demo-claude for a real one.)"
        ),
    }


def _as_dict(value: object) -> dict[str, object] | None:
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _as_list(value: object) -> list[object] | None:
    return cast(list[object], value) if isinstance(value, list) else None


def _text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    blocks = [_as_dict(block) for block in _as_list(content) or []]
    return "\n".join(str(block.get("text", "")) for block in blocks if block is not None)


@beartype
def reply_text(body: dict[str, object]) -> str:
    messages = _as_list(body.get("messages"))
    if messages is None:
        raise ValueError("messages must be a list")
    user_texts = [
        _text_of(message.get("content"))
        for message in (_as_dict(item) for item in messages)
        if message is not None and message.get("role") == "user"
    ]
    last = user_texts[-1] if user_texts else ""
    if last.lstrip().startswith("<order>"):
        return json.dumps(review_reply())
    return json.dumps(chat_reply(_text_of(body.get("system")), last))


class _Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, payload: dict[str, object]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, kind: str, message: str) -> None:
        self._send(status, {"type": "error", "error": {"type": kind, "message": message}})

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send(200, {"ok": True})
        else:
            self._error(404, "not_found_error", "Not found")

    def do_POST(self) -> None:
        if self.path.split("?", 1)[0] != "/v1/messages":
            self._error(404, "not_found_error", "Not found")
            return
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        try:
            body = _as_dict(json.loads(raw))
            if body is None:
                raise ValueError("body must be an object")
            text = reply_text(body)
        except ValueError as exc:
            self._error(400, "invalid_request_error", str(exc))
            return
        self._send(
            200,
            {
                "id": f"msg_fake_{uuid.uuid4().hex}",
                "type": "message",
                "role": "assistant",
                "model": str(body.get("model", "claude-haiku-5-5")),
                "content": [{"type": "text", "text": text}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {
                    "input_tokens": len(raw) // 4,
                    "output_tokens": max(1, len(text) // 4),
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 0,
                },
            },
        )

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@beartype
def make_server(port: int, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), _Handler)


def main() -> None:
    port = int(os.environ.get("FAKE_CLAUDE_PORT", DEFAULT_PORT))
    server = make_server(port, os.environ.get("FAKE_CLAUDE_HOST", "0.0.0.0"))
    print(f"Stand-in Claude listening on port {port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
