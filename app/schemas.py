from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["supplier", "warehouse", "quality", "accounting", "system"]
Status = Literal["draft", "review", "inspection", "accepted", "received", "rejected", "cancelled"]
QualityResult = Literal["pass", "fail"]
Name = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]
Quantity = Annotated[int, Field(gt=0, le=1_000_000)]
ActualQuantity = Annotated[int, Field(ge=0, le=1_000_000)]


class CreateDelivery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier: Name
    sku: Name
    warehouse: Name
    waybill: Name
    expected_date: date
    expected_quantity: Quantity


class ActionData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: Annotated[str, Field(max_length=1000)] | None = None
    sku: Name | None = None
    warehouse: Name | None = None
    waybill: Name | None = None
    expected_date: date | None = None
    expected_quantity: Quantity | None = None
    actual_quantity: ActualQuantity | None = None
    quality_result: QualityResult | None = None
    accounting_reference: Name | None = None


class DeliveryView(CreateDelivery):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    number: str
    status: Status
    created_at: datetime
    updated_at: datetime
    actual_quantity: int | None
    quality_result: QualityResult | None
    accounting_reference: str | None


class DeliveriesPage(BaseModel):
    items: list[DeliveryView]
    total: int


class ActionsView(BaseModel):
    actions: list[str]


class HistoryView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    delivery_id: UUID
    action: str
    from_status: Status | None
    to_status: Status
    actor_role: Role
    actor: str
    comment: str | None
    occurred_at: datetime


class HealthView(BaseModel):
    status: Literal["ok"]
    db: Literal["ok"]


class ErrorView(BaseModel):
    error: str
    detail: str
