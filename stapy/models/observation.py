from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ObservationCreate(BaseModel):
    """Payload for creating an Observation entity."""

    model_config = {"populate_by_name": True}

    phenomenon_time: str | None = Field(None, alias="phenomenonTime")
    result: Any
    result_time: str | None = Field(None, alias="resultTime")
    result_quality: Any | None = Field(None, alias="resultQuality")
    valid_time: str | None = Field(None, alias="validTime")
    parameters: dict[str, Any] | None = None

    # Links to related entities
    datastream: dict[str, Any] | None = Field(None, alias="Datastream")
    feature_of_interest: dict[str, Any] | None = Field(None, alias="FeatureOfInterest")


class ObservationResponse(BaseModel):
    """Represents an Observation entity returned by the API."""

    model_config = {"populate_by_name": True, "extra": "allow"}

    iot_id: int | str | None = Field(None, alias="@iot.id")
    iot_self_link: str | None = Field(None, alias="@iot.selfLink")
    phenomenon_time: str | None = Field(None, alias="phenomenonTime")
    result: Any | None = None
    result_time: str | None = Field(None, alias="resultTime")
    result_quality: Any | None = Field(None, alias="resultQuality")
    valid_time: str | None = Field(None, alias="validTime")
    parameters: dict[str, Any] | None = None
