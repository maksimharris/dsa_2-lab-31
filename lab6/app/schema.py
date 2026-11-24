"""GraphQL-типы, запросы, мутации и подписка на состояние заказа."""

import logging
import os
from collections.abc import AsyncGenerator, Awaitable
from datetime import datetime
from decimal import Decimal

import strawberry
from graphql import GraphQLError
from strawberry.dataloader import DataLoader
from strawberry.types import Info

from app import db, events, services


log = logging.getLogger(__name__)
OrderStatus = strawberry.enum(db.OrderStatus)
ERROR_CODES = {
    services.NotFound: "NOT_FOUND",
    services.TransitionNotAllowed: "TRANSITION_NOT_ALLOWED",
    services.OrderValidationError: "VALIDATION_ERROR",
}


async def call[T](operation: Awaitable[T]) -> T:
    try:
        return await operation
    except tuple(ERROR_CODES) as exc:
        raise GraphQLError(str(exc), extensions={"code": ERROR_CODES[type(exc)]}) from exc
    except Exception:
        log.exception("Ошибка выполнения операции")
        raise GraphQLError("Internal error", extensions={"code": "INTERNAL_ERROR"}) from None


def parse_id(value: strawberry.ID) -> int:
    try:
        number = int(value)
        if -(2**31) <= number < 2**31:
            return number
    except ValueError:
        pass
    raise GraphQLError("Некорректный идентификатор", extensions={"code": "VALIDATION_ERROR"})


async def load_restaurants(ids: list[int]) -> list[db.RestaurantRow | None]:
    found = await db.get_restaurants(ids)
    return [found.get(i) for i in ids]


async def load_dishes(ids: list[int]) -> list[db.DishRow | None]:
    found = await db.get_dishes(ids)
    return [found.get(i) for i in ids]


async def load_items(ids: list[int]) -> list[list[db.OrderItemRow]]:
    found = await db.get_items_by_orders(ids)
    return [found.get(i, []) for i in ids]


async def get_context() -> dict:
    return {
        "use_loaders": os.getenv("USE_DATALOADERS", "1") != "0",
        "restaurants": DataLoader(load_fn=load_restaurants),
        "dishes": DataLoader(load_fn=load_dishes),
        "items": DataLoader(load_fn=load_items),
    }


@strawberry.type
class Restaurant:
    id: strawberry.ID
    name: str
    address: str

    @strawberry.field
    async def dishes(self) -> list["Dish"]:
        return [to_dish(row) for row in await call(db.list_dishes(int(self.id)))]


@strawberry.type
class Dish:
    id: strawberry.ID
    name: str
    price: Decimal
    restaurant_id: strawberry.Private[int]

    @strawberry.field
    async def restaurant(self, info: Info) -> Restaurant:
        return await get_related_restaurant(info, self.restaurant_id)


@strawberry.type
class OrderItem:
    quantity: int
    price: Decimal
    amount: Decimal
    dish_id: strawberry.Private[int]

    @strawberry.field
    async def dish(self, info: Info) -> Dish:
        if info.context["use_loaders"]:
            row = await call(info.context["dishes"].load(self.dish_id))
        else:
            row = await call(db.get_dish(self.dish_id))
        if row is None:
            raise GraphQLError("Internal error", extensions={"code": "INTERNAL_ERROR"})
        return to_dish(row)


@strawberry.type
class Order:
    id: strawberry.ID
    status: OrderStatus
    total: Decimal
    created_at: datetime
    customer_name: str
    delivery_address: str
    cancel_reason: str | None
    restaurant_id: strawberry.Private[int]

    @strawberry.field
    async def restaurant(self, info: Info) -> Restaurant:
        return await get_related_restaurant(info, self.restaurant_id)

    @strawberry.field
    async def items(self, info: Info) -> list[OrderItem]:
        order_id = int(self.id)
        if info.context["use_loaders"]:
            rows = await call(info.context["items"].load(order_id))
        else:
            rows = await call(db.get_items(order_id))
        return [
            OrderItem(dish_id=r.dish_id, quantity=r.quantity, price=r.price, amount=r.amount)
            for r in rows
        ]


def to_restaurant(row: db.RestaurantRow) -> Restaurant:
    return Restaurant(id=strawberry.ID(str(row.id)), name=row.name, address=row.address)


async def get_related_restaurant(info: Info, restaurant_id: int) -> Restaurant:
    if info.context["use_loaders"]:
        row = await call(info.context["restaurants"].load(restaurant_id))
    else:
        row = await call(db.get_restaurant(restaurant_id))
    if row is None:
        raise GraphQLError("Internal error", extensions={"code": "INTERNAL_ERROR"})
    return to_restaurant(row)


def to_dish(row: db.DishRow) -> Dish:
    return Dish(
        id=strawberry.ID(str(row.id)), name=row.name, price=row.price,
        restaurant_id=row.restaurant_id,
    )


def to_order(row: db.OrderRow) -> Order:
    return Order(
        id=strawberry.ID(str(row.id)), status=row.status, total=row.total,
        created_at=row.created_at, customer_name=row.customer_name,
        delivery_address=row.delivery_address, cancel_reason=row.cancel_reason,
        restaurant_id=row.restaurant_id,
    )


@strawberry.type
class Query:
    @strawberry.field
    async def order(self, id: strawberry.ID) -> Order | None:
        row = await call(db.get_order(parse_id(id)))
        return to_order(row) if row else None

    @strawberry.field
    async def orders(self, status: OrderStatus | None = None) -> list[Order]:
        return [to_order(row) for row in await call(db.list_orders(status))]

    @strawberry.field
    async def restaurants(self) -> list[Restaurant]:
        return [to_restaurant(row) for row in await call(db.list_restaurants())]


@strawberry.input
class CreateOrderItemInput:
    dish_id: strawberry.ID
    quantity: int


@strawberry.input
class CreateOrderInput:
    restaurant_id: strawberry.ID
    customer_name: str
    delivery_address: str
    items: list[CreateOrderItemInput]


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def create_order(self, input: CreateOrderInput) -> Order | None:
        items = [services.OrderItemInput(parse_id(i.dish_id), i.quantity) for i in input.items]
        row = await call(services.create_order(
            parse_id(input.restaurant_id), input.customer_name, input.delivery_address, items,
        ))
        return to_order(row)

    @strawberry.mutation
    async def accept_order(self, id: strawberry.ID) -> Order | None:
        return to_order(await call(services.accept(parse_id(id))))

    @strawberry.mutation
    async def mark_order_ready(self, id: strawberry.ID) -> Order | None:
        return to_order(await call(services.mark_ready(parse_id(id))))

    @strawberry.mutation
    async def mark_order_delivered(self, id: strawberry.ID) -> Order | None:
        return to_order(await call(services.mark_delivered(parse_id(id))))

    @strawberry.mutation
    async def cancel_order(self, id: strawberry.ID, reason: str) -> Order | None:
        return to_order(await call(services.cancel(parse_id(id), reason)))


FINAL_STATES = {db.OrderStatus.DELIVERED, db.OrderStatus.CANCELLED}
STATUS_ORDER = list(db.OrderStatus)


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def order_status_changed(self, order_id: strawberry.ID) -> AsyncGenerator[Order | None, None]:
        number = parse_id(order_id)
        queue = events.subscribe(number)
        try:
            row = await call(db.get_order(number))
            if row is None:
                raise GraphQLError(f"Заказ {number} не найден", extensions={"code": "NOT_FOUND"})
            status = row.status
            yield to_order(row)
            while status not in FINAL_STATES:
                event = await queue.get()
                # Снимок мог уже включить событие, пришедшее во время первого чтения.
                if STATUS_ORDER.index(event.status) <= STATUS_ORDER.index(status):
                    continue
                status = event.status
                order = to_order(await call(db.get_order(number)))
                order.status = status
                if status != db.OrderStatus.CANCELLED:
                    order.cancel_reason = None
                yield order
        finally:
            events.unsubscribe(number, queue)


schema = strawberry.Schema(query=Query, mutation=Mutation, subscription=Subscription)
