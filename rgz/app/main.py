from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app.db import Delivery, History, session_scope
from app.schemas import (
    ActionData, ActionsView, CreateDelivery, ErrorView, HealthView, HistoryView,
    DeliveriesPage, DeliveryView, Role, Status,
)
from app.states import STATES, DeliveryError, apply_action

app = FastAPI(title="Warehouse Deliveries", version="1.0", responses={
    code: {"model": ErrorView} for code in (403, 404, 409, 422, 503)
})
items = "/api/v1/deliveries"

Db = Annotated[Session, Depends(session_scope)]
RoleHeader = Annotated[Role, Header(alias="X-Role")]
ActorHeader = Annotated[
    str, Header(alias="X-Actor", min_length=1, max_length=120, pattern=r"\S")
]


def error_response(status: int, code: str, detail: str):
    return JSONResponse(status_code=status, content={"error": code, "detail": detail})


@app.exception_handler(DeliveryError)
async def delivery_error(request: Request, exc: DeliveryError):
    return error_response(exc.status, exc.code, exc.detail)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    details = []
    for item in exc.errors():
        location = ".".join(map(str, item["loc"]))
        details.append(f"{location}: {item['msg']}")
    return error_response(422, "validation_error", "; ".join(details))


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    response = error_response(exc.status_code, f"http_{exc.status_code}", str(exc.detail))
    response.headers.update(exc.headers or {})
    return response


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, exc: SQLAlchemyError):
    return error_response(503, "database_unavailable", "Database operation failed.")


def find_delivery(session: Session, delivery_id: UUID, *, lock: bool = False) -> Delivery:
    query = select(Delivery).where(Delivery.id == delivery_id)
    if lock:
        query = query.with_for_update()
    delivery = session.scalar(query)
    if delivery is None:
        raise DeliveryError(404, "not_found", "Delivery does not exist.")
    return delivery


@app.post(items, response_model=DeliveryView, status_code=201)
def create_delivery(data: CreateDelivery, session: Db, role: RoleHeader, actor: ActorHeader):
    if role != "supplier":
        raise DeliveryError(403, "forbidden", "Only the supplier can create an delivery.")
    delivery_id = uuid4()
    with session.begin():
        delivery = Delivery(id=delivery_id, number=f"IN-{delivery_id.hex.upper()}", **data.model_dump())
        session.add(delivery)
        session.flush()
        session.add(History(
            delivery_id=delivery.id, action="create", from_status=None, to_status=delivery.status,
            actor_role=role, actor=actor,
        ))
    return delivery


@app.get(items, response_model=DeliveriesPage)
def list_deliveries(
    session: Db, status: Annotated[list[Status] | None, Query()] = None,
    created_from: datetime | None = None, created_to: datetime | None = None,
    sku: str | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    if created_from is not None and created_from.tzinfo is None:
        raise DeliveryError(422, "invalid_dates", "created_from must include a timezone.")
    if created_to is not None and created_to.tzinfo is None:
        raise DeliveryError(422, "invalid_dates", "created_to must include a timezone.")
    if created_from is not None and created_to is not None and created_from > created_to:
        raise DeliveryError(422, "invalid_dates", "created_from must precede created_to.")
    filters = []
    if status:
        filters.append(Delivery.status.in_(status))
    if created_from is not None:
        filters.append(Delivery.created_at >= created_from)
    if created_to is not None:
        filters.append(Delivery.created_at <= created_to)
    if sku is not None:
        filters.append(Delivery.sku == sku)
    total = session.scalar(select(func.count()).select_from(Delivery).where(*filters))
    query = select(Delivery).where(*filters).order_by(Delivery.created_at.desc(), Delivery.id.desc())
    return {"items": session.scalars(query.offset(offset).limit(limit)).all(), "total": total}


@app.get(items + "/{delivery_id}", response_model=DeliveryView)
def get_delivery(delivery_id: UUID, session: Db):
    return find_delivery(session, delivery_id)


@app.get(items + "/{delivery_id}/actions", response_model=ActionsView)
def available_actions(delivery_id: UUID, session: Db, role: RoleHeader):
    delivery = find_delivery(session, delivery_id)
    actions = STATES[delivery.status]().actions
    return {"actions": [name for name, transition in actions.items() if transition.role == role]}


@app.post(items + "/{delivery_id}/actions/{action}", response_model=DeliveryView)
def perform_action(
    delivery_id: UUID, action: str, session: Db, role: RoleHeader, actor: ActorHeader,
    data: ActionData | None = None,
):
    data = data or ActionData()
    with session.begin():
        delivery = find_delivery(session, delivery_id, lock=True)
        previous = delivery.status
        apply_action(delivery, action, role, data.model_dump(exclude_unset=True, exclude={"comment"}))
        delivery.updated_at = datetime.now(timezone.utc)
        session.add(History(
            delivery_id=delivery.id, action=action, from_status=previous, to_status=delivery.status,
            actor_role=role, actor=actor, comment=data.comment,
        ))
    return delivery


@app.get(items + "/{delivery_id}/history", response_model=list[HistoryView])
def delivery_history(delivery_id: UUID, session: Db):
    find_delivery(session, delivery_id)
    query = select(History).where(History.delivery_id == delivery_id).order_by(History.id)
    return session.scalars(query).all()


@app.get("/health", response_model=HealthView)
def health(session: Db):
    session.execute(text("SELECT 1"))
    return {"status": "ok", "db": "ok"}

