from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

from src.core.text import without_nul

# A request string with NUL characters removed (PostgreSQL cannot store them).
CleanStr = Annotated[str, AfterValidator(without_nul)]


class BaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
