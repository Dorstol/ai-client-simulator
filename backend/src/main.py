from __future__ import annotations

from beartype import beartype
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from src.core.exceptions import AppException


async def app_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppException)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": {"code": exc.code, "message": exc.message}},
    )


@beartype
def register_exception_handlers(application: FastAPI) -> None:
    application.add_exception_handler(AppException, app_exception_handler)


@beartype
def render_llms_txt(application: FastAPI) -> str:
    schema = application.openapi()
    lines = [f"# {schema['info']['title']}", "", "API documentation for LLM clients.", ""]
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            summary = operation.get("summary", "")
            description = operation.get("description", "")
            lines.append(f"## {method.upper()} {path}")
            if summary:
                lines.append(summary)
            if description and description != summary:
                lines.append(description)
            lines.append("")
    return "\n".join(lines)


app = FastAPI(title="Freelance Simulator")
register_exception_handlers(app)


@app.get("/llms.txt", response_class=PlainTextResponse, include_in_schema=True)
async def llms_txt() -> PlainTextResponse:
    return PlainTextResponse(render_llms_txt(app), media_type="text/markdown")
