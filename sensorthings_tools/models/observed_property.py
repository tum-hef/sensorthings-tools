from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ObservedPropertyCreate(BaseModel):
    """Payload for creating an ObservedProperty entity."""

    name: str
    definition: str
    description: str
    properties: dict[str, Any] | None = None


class ObservedPropertyResponse(BaseModel):
    """Represents an ObservedProperty entity returned by the API."""

    model_config = {"populate_by_name": True, "extra": "allow"}

    iot_id: int | str | None = Field(None, alias="@iot.id")
    iot_self_link: str | None = Field(None, alias="@iot.selfLink")
    name: str | None = None
    definition: str | None = None
    description: str | None = None
    properties: dict[str, Any] | None = None
