from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class QualityResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: int
    node_id: str
    rule: Literal["not_null", "unique", "row_count", "freshness"]
    dataset_asset_id: int
    status: Literal["passed", "failed"]
    violation_count: int | None
    observed_value: str | None
    error_summary: str
    created_at: datetime
    updated_at: datetime
