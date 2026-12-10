from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LocationCreate(BaseModel):
    """Payload for creating a Location entity."""

    model_config = {"populate_by_name": True}

    name: str
    description: str
    encoding_type: str = Field("application/geo+json", alias="encodingType")
    location: dict[str, Any]
    properties: dict[str, Any] | None = None


class LocationResponse(BaseModel):
    """Represents a Location entity returned by the API."""

    model_config = {"populate_by_name": True, "extra": "allow"}

    iot_id: int | str | None = Field(None, alias="@iot.id")
    iot_self_link: str | None = Field(None, alias="@iot.selfLink")
    name: str | None = None
    description: str | None = None
    encoding_type: str | None = Field(None, alias="encodingType")
    location: dict[str, Any] | None = None
    properties: dict[str, Any] | None = None
