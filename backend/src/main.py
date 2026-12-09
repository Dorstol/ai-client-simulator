from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from beartype import beartype
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse

from src.core.config import settings
from src.core.exceptions import AppException
from src.modules.chat.router import router as chat_router
from src.modules.delivery.router import router as delivery_router
from src.modules.feed.router import router as feed_router
from src.modules.orders.router import router as orders_router
from src.modules.portfolio.router import router as portfolio_router
from src.modules.profiles.router import router as profiles_router
from src.modules.review.router import router as review_router
from src.modules.subscriptions.router import dev_billing_router
from src.modules.subscriptions.router import router as subscriptions_router
from src.modules.users.router import demo_router
from src.modules.users.router import router as users_router

VALIDATION_MESSAGE = "The request is invalid"
INTERNAL_MESSAGE = "Something went wrong on our side"


def _error(status_code: int, code: str, message: str, **extra: object) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"detail": {"code": code, "message": message, **extra}},
    )


async def app_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppException)
    return _error(exc.status_code, exc.code, exc.message)


async def validation_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Location and reason only: FastAPI's default body echoes the rejected input.
    errors = [
        {"loc": [str(part) for part in error.get("loc", ())], "msg": str(error.get("msg", ""))}
        for error in exc.errors()
    ]
    return _error(422, "VALIDATION_ERROR", VALIDATION_MESSAGE, errors=errors)


async def internal_error_handler(_: Request, exc: Exception) -> JSONResponse:
    # Starlette re-raises after this response, so the server still logs the traceback.
    return _error(500, "INTERNAL_ERROR", INTERNAL_MESSAGE)


@beartype
def register_exception_handlers(application: FastAPI) -> None:
    application.add_exception_handler(AppException, app_exception_handler)
    application.add_exception_handler(RequestValidationError, validation_exception_handler)
    application.add_exception_handler(Exception, internal_error_handler)


# OpenAPI documents are arbitrary JSON; their shape is only known at runtime.
JsonDict = dict[str, Any]


def _resolve(schema: JsonDict, components: JsonDict) -> JsonDict:
    ref: str | None = schema.get("$ref")
    if ref:
        resolved: JsonDict | None = components.get(ref.rsplit("/", 1)[-1])
        if resolved:
            return resolved
    return schema


def _describe_schema(schema: JsonDict, components: JsonDict, depth: int = 0) -> str:
    schema = _resolve(schema, components)
    variants: list[JsonDict] | None = schema.get("anyOf") or schema.get("oneOf")
    if variants:
        return " | ".join(_describe_schema(v, components, depth) for v in variants)
    kind: str | None = schema.get("type")
    items: JsonDict | None = schema.get("items")
    if kind == "array":
        inner = _describe_schema(items, components, depth) if items else "any"
        return f"array[{inner}]"
    properties: JsonDict | None = schema.get("properties")
    if kind == "object" and properties and depth < 3:
        required_names: list[str] = schema.get("required", [])
        fields = ", ".join(
            f"{name}{'' if name in required_names else '?'}: "
            f"{_describe_schema(prop, components, depth + 1)}"
            for name, prop in properties.items()
        )
        return "{" + fields + "}"
    enum: list[Any] | None = schema.get("enum")
    if enum:
        return "enum(" + ", ".join(str(v) for v in enum) + ")"
    return kind or "any"


def _content_lines(content: JsonDict, components: JsonDict, indent: str) -> list[str]:
    lines: list[str] = []
    for media_type, media in content.items():
        schema: JsonDict | None = media.get("schema")
        described = _describe_schema(schema, components) if schema else "any"
        lines.append(f"{indent}`{media_type}`: `{described}`")
    return lines


GUIDE = """\
## Authentication
Sign in with Google: GET /api/v1/auth/google/login returns the Google URL; Google redirects to \
GET /api/v1/auth/google/callback, which forwards `code` (or `error`) and `state` to the frontend; \
POST /api/v1/auth/google/callback with `{"code": ...}` returns `{access_token, refresh_token}`. \
Operations marked "Auth: `Authorization: Bearer <access_token>` required" need that header. \
Access tokens are short-lived: on 401 TOKEN_INVALID call POST /api/v1/auth/refresh with \
`{"refresh_token": ...}` once; it returns a new pair and the old refresh token stops working.

## Errors
Every error has the same JSON body: `{"detail": {"code": "<CODE>", "message": "<text>"}}`.
- Codes are UPPER_SNAKE_CASE and prefixed by their domain (ORDER_, CHAT_, DELIVERY_, REVIEW_, \
PORTFOLIO_, PROFILE_, FEED_, GOOGLE_, ...); branch on `code`, show `message` only as a fallback.
- 422 VALIDATION_ERROR: the request does not match the schema; `detail.errors` lists \
`{"loc": [...], "msg": "..."}` per problem.
- 401 TOKEN_INVALID: missing, expired or revoked access token; call POST /api/v1/auth/refresh \
once. 401 REFRESH_INVALID: sign in again.
- 500 INTERNAL_ERROR: a server fault; retry later.
"""


def _auth_line(operation: JsonDict) -> str:
    if operation.get("security"):
        return "Auth: `Authorization: Bearer <access_token>` required"
    return "Auth: none"


@beartype
def render_llms_txt(application: FastAPI) -> str:
    schema: JsonDict = application.openapi()
    components: JsonDict = schema.get("components", {}).get("schemas", {})
    lines = [f"# {schema['info']['title']}", "", "API documentation for LLM clients.", ""]
    lines += [GUIDE, "# Operations", ""]
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            lines.append(f"## {method.upper()} {path}")
            for text in (operation.get("summary"), operation.get("description")):
                if text:
                    lines.append(text)
            lines.append(_auth_line(operation))
            parameters = operation.get("parameters", [])
            if parameters:
                lines += ["", "Parameters:"]
                for param in parameters:
                    param_schema = _describe_schema(param.get("schema", {}), components)
                    required = "required" if param.get("required") else "optional"
                    lines.append(
                        f"- `{param['name']}` ({param['in']}, {required}): `{param_schema}`"
                    )
            body = operation.get("requestBody")
            if body:
                required = "required" if body.get("required") else "optional"
                lines += ["", f"Request body ({required}):"]
                lines += _content_lines(body.get("content", {}), components, "- ")
            responses = operation.get("responses", {})
            if responses:
                lines += ["", "Responses:"]
                for status, response in responses.items():
                    if status == "422":
                        # OpenAPI shows FastAPI's default list; the handler sends the envelope.
                        lines.append("- `422`: VALIDATION_ERROR envelope (see Errors)")
                        continue
                    lines.append(f"- `{status}`: {response.get('description', '')}")
                    lines += _content_lines(response.get("content", {}), components, "  - ")
            lines.append("")
    return "\n".join(lines)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    settings.ensure_safe_to_run()
    yield


@beartype
def create_app(env: str) -> FastAPI:
    application = FastAPI(title="Freelance Simulator", lifespan=lifespan)
    register_exception_handlers(application)
    for router in (
        users_router,
        profiles_router,
        orders_router,
        feed_router,
        chat_router,
        delivery_router,
        review_router,
        portfolio_router,
        subscriptions_router,
    ):
        application.include_router(router, prefix="/api/v1")
    if env == "dev":
        application.include_router(dev_billing_router, prefix="/api/v1")
        application.include_router(demo_router, prefix="/api/v1")

    @application.get("/llms.txt", response_class=PlainTextResponse, include_in_schema=False)
    async def llms_txt() -> PlainTextResponse:
        return PlainTextResponse(render_llms_txt(application), media_type="text/markdown")

    return application


app = create_app(settings.env)
