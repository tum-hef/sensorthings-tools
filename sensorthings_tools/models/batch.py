from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Characters FROST-Server accepts in an id that other requests refer to as "$id".
_ID_PATTERN = r"^[A-Za-z0-9_.:,;-]+$"


class BatchRequest(BaseModel):
    """One request inside a JSON batch.

    Unknown fields are rejected: FROST-Server stops reading a batch at the
    first one, after it has already applied the requests before it.
    """

    model_config = ConfigDict(
        populate_by_name=True, extra="forbid", coerce_numbers_to_str=True)

    id: str = Field(pattern=_ID_PATTERN)
    method: Literal["get", "post", "put", "patch", "delete"]
    url: str = Field(min_length=1)
    group: str | None = Field(None, alias="atomicityGroup", min_length=1)
    if_: str | None = Field(None, alias="if", min_length=1)
    headers: dict[str, Any] | None = None
    body: Any | None = None

    @field_validator("method", mode="before")
    @classmethod
    def lowercase_method(cls, v: Any) -> Any:
        return v.lower() if isinstance(v, str) else v

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON form the server expects, without unset fields."""
        return {
            field.alias or name: value
            for name, field in type(self).model_fields.items()
            if (value := getattr(self, name)) is not None
        }


class BatchResult(BaseModel):
    """Outcome of one request in a batch, paired with the request itself."""

    request: BatchRequest
    # 0 when the server sent no response for this request.
    status: int = 0
    body: Any | None = None
    location: str | None = None
    # True when the request itself succeeded, but the server undid it because
    # another request in the same atomicity group failed.
    rolled_back: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300 and not self.rolled_back

    @property
    def error(self) -> str | None:
        """Why the request was not applied, or None if it was."""
        if self.ok:
            return None
        if self.rolled_back:
            return "Rolled back: another request in the group failed."
        if self.status == 0:
            return "No response from the server."
        if not self.body:
            return f"The server refused the request (HTTP {self.status})."
        if isinstance(self.body, dict) and isinstance(self.body.get("message"), str):
            return self.body["message"]
        return self.body if isinstance(self.body, str) else json.dumps(self.body, ensure_ascii=False)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"id": self.request.id, "status": self.status}
        if self.location and not self.rolled_back:
            result["location"] = self.location
        if self.rolled_back:
            result["rolledBack"] = True
        if self.body is not None:
            result["body"] = self.body
        return result
