from dataclasses import dataclass
from typing import Callable

from app.db import Delivery


class DeliveryError(Exception):
    def __init__(self, status: int, code: str, detail: str):
        self.status = status
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Transition:
    role: str
    target: str
    fields: tuple[str, ...] = ()
    required: bool = True
    condition: Callable[[Delivery], bool] | None = None
    condition_detail: str = ""


def checks_complete(delivery: Delivery) -> bool:
    return delivery.actual_quantity is not None and delivery.quality_result is not None


def checks_passed(delivery: Delivery) -> bool:
    return (
        delivery.actual_quantity == delivery.expected_quantity
        and delivery.quality_result == "pass"
    )


cancel = Transition("supplier", "cancelled")


class Draft:
    actions = {
        "submit": Transition(
            "supplier", "review", ("sku", "warehouse", "waybill", "expected_date",
                                   "expected_quantity"), required=False,
        ),
        "cancel": cancel,
        "expire": Transition("system", "cancelled"),
    }


class Review:
    actions = {
        "request_changes": Transition("warehouse", "draft"),
        "start_inspection": Transition("warehouse", "inspection"),
        "cancel": cancel,
    }


class Inspection:
    actions = {
        "record_quantity": Transition(
            "warehouse", "inspection", ("actual_quantity",),
            condition=lambda delivery: delivery.actual_quantity is None,
            condition_detail="Quantity has already been recorded.",
        ),
        "record_quality": Transition(
            "quality", "inspection", ("quality_result",),
            condition=lambda delivery: delivery.quality_result is None,
            condition_detail="Quality has already been recorded.",
        ),
        "accept": Transition(
            "system", "accepted",
            condition=lambda delivery: checks_complete(delivery) and checks_passed(delivery),
            condition_detail="Both checks must pass before acceptance.",
        ),
        "reject": Transition(
            "system", "rejected",
            condition=lambda delivery: checks_complete(delivery) and not checks_passed(delivery),
            condition_detail="Both checks must be complete and at least one must fail.",
        ),
    }


class Accepted:
    actions = {"post_receipt": Transition("accounting", "received", ("accounting_reference",))}


class Received:
    actions = {}


class Rejected:
    actions = {}


class Cancelled:
    actions = {}


STATES = {
    "draft": Draft, "review": Review, "inspection": Inspection, "accepted": Accepted,
    "received": Received, "rejected": Rejected, "cancelled": Cancelled,
}


def apply_action(delivery: Delivery, action: str, role: str, values: dict) -> None:
    transition = STATES[delivery.status]().actions.get(action)
    if transition is None:
        raise DeliveryError(409, "invalid_action", "Action is unavailable in this state.")
    if role != transition.role:
        raise DeliveryError(403, "forbidden", "The role cannot perform this action.")
    if transition.condition and not transition.condition(delivery):
        raise DeliveryError(422, "condition_failed", transition.condition_detail)
    if values.keys() - set(transition.fields) or any(value is None for value in values.values()):
        raise DeliveryError(422, "invalid_fields", "Unexpected or null fields for this action.")
    if transition.required and set(transition.fields) - values.keys():
        raise DeliveryError(422, "missing_fields", "Supply all fields required for this action.")
    for field, value in values.items():
        setattr(delivery, field, value)
    delivery.status = transition.target
