from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class UnitOfMeasurement(BaseModel):
    name: str
    symbol: str
    definition: str


class DatastreamCreate(BaseModel):
    """Payload for creating a Datastream entity."""

    model_config = {"populate_by_name": True}

    name: str
    description: str
    unit_of_measurement: UnitOfMeasurement = Field(alias="unitOfMeasurement")
    observation_type: str = Field(alias="observationType")
    properties: dict[str, Any] | None = None

    # Links to existing related entities
    thing: dict[str, Any] | None = Field(None, alias="Thing")
    sensor: dict[str, Any] | None = Field(None, alias="Sensor")
    observed_property: dict[str, Any] | None = Field(None, alias="ObservedProperty")


class DatastreamResponse(BaseModel):
    """Represents a Datastream entity returned by the API."""

    model_config = {"populate_by_name": True, "extra": "allow"}

    iot_id: int | str | None = Field(None, alias="@iot.id")
    iot_self_link: str | None = Field(None, alias="@iot.selfLink")
    name: str | None = None
    description: str | None = None
    unit_of_measurement: dict[str, Any] | None = Field(None, alias="unitOfMeasurement")
    observation_type: str | None = Field(None, alias="observationType")
    observed_area: dict[str, Any] | None = Field(None, alias="observedArea")
    phenomenon_time: str | None = Field(None, alias="phenomenonTime")
    result_time: str | None = Field(None, alias="resultTime")
    properties: dict[str, Any] | None = None
