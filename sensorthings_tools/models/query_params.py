from __future__ import annotations

from pydantic import BaseModel


class QueryParams(BaseModel):
    """OData system query options for SensorThings API requests."""

    filter: str | None = None
    select: str | None = None
    expand: str | None = None
    top: int | None = None
    skip: int | None = None
    count: bool | None = None
    orderby: str | None = None
    result_format: str | None = None

    def to_dict(self) -> dict[str, str]:
        """Return a dict of non-None OData query parameters (prefixed with $)."""
        params: dict[str, str] = {}
        if self.filter is not None:
            params["$filter"] = self.filter
        if self.select is not None:
            params["$select"] = self.select
        if self.expand is not None:
            params["$expand"] = self.expand
        if self.top is not None:
            params["$top"] = str(self.top)
        if self.skip is not None:
            params["$skip"] = str(self.skip)
        if self.count is not None:
            params["$count"] = "true" if self.count else "false"
        if self.orderby is not None:
            params["$orderby"] = self.orderby
        if self.result_format is not None:
            params["$resultFormat"] = self.result_format
        return params
