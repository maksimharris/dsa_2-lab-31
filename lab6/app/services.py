"""Правила оформления заказа и изменения его состояния."""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select

from app import db, events


class NotFound(Exception):
    pass


class TransitionNotAllowed(Exception):
    pass


class OrderValidationError(Exception):
    pass


@dataclass
class OrderItemInput:
    dish_id: int
    quantity: int


async def create_order(
    restaurant_id: int,
    customer_name: str,
    delivery_address: str,
    items: list[OrderItemInput],
) -> db.OrderRow:
    customer_name = customer_name.strip()
    delivery_address = delivery_address.strip()
    if not customer_name or not delivery_address:
        raise OrderValidationError("Укажите имя клиента и адрес доставки")
    if not 1 <= len(items) <= 10:
        raise OrderValidationError("В заказе должно быть от 1 до 10 позиций")
    dish_ids = [item.dish_id for item in items]
    if len(set(dish_ids)) != len(dish_ids):
        raise OrderValidationError("Блюдо может входить в заказ только один раз")
    for item in items:
        if type(item.quantity) is not int or not 1 <= item.quantity <= 20:
            raise OrderValidationError("Количество порций должно быть целым от 1 до 20")

    # Заказ и его позиции сохраняются одной транзакцией: либо всё, либо ничего.
    async with db.Session() as session:
        async with session.begin():
            if await session.get(db.RestaurantRow, restaurant_id) is None:
                raise NotFound(f"Ресторан {restaurant_id} не найден")
            rows = await session.scalars(
                select(db.DishRow).where(db.DishRow.id.in_(dish_ids))
            )
            dishes = {dish.id: dish for dish in rows}
            for item in items:
                dish = dishes.get(item.dish_id)
                if dish is None:
                    raise NotFound(f"Блюдо {item.dish_id} не найдено")
                if dish.restaurant_id != restaurant_id:
                    raise OrderValidationError("Все блюда должны быть из выбранного ресторана")

            total = sum(
                (dishes[item.dish_id].price * item.quantity for item in items),
                Decimal("0.00"),
            )
            if total > Decimal("99999999.99"):
                raise OrderValidationError("Сумма заказа превышает размер NUMERIC(10, 2)")
            order = db.OrderRow(
                restaurant_id=restaurant_id, customer_name=customer_name,
                delivery_address=delivery_address, status=db.OrderStatus.CREATED,
                total=total,
            )
            session.add(order)
            await session.flush()  # Получаем id заказа для его позиций.
            for item in items:
                session.add(db.OrderItemRow(
                    order_id=order.id, dish_id=item.dish_id, quantity=item.quantity,
                    price=dishes[item.dish_id].price,
                ))

    events.publish(events.OrderStatusChanged(order.id, order.status))
    return order


async def _change_status(
    order_id: int, event: str, allowed: tuple[db.OrderStatus, ...],
    target: db.OrderStatus, reason: str | None = None,
) -> db.OrderRow:
    async with db.Session() as session:
        async with session.begin():
            # Два одновременных действия над одним заказом выполняются по очереди.
            order = await session.scalar(
                select(db.OrderRow).where(db.OrderRow.id == order_id).with_for_update()
            )
            if order is None:
                raise NotFound(f"Заказ {order_id} не найден")
            if order.status not in allowed:
                raise TransitionNotAllowed(
                    f"Событие {event} недопустимо в состоянии {order.status.value}"
                )
            if target == db.OrderStatus.CANCELLED:
                reason = reason.strip() if reason is not None else ""
                if not 3 <= len(reason) <= 200:
                    raise OrderValidationError("Причина отмены должна содержать от 3 до 200 символов")
                order.cancel_reason = reason
            order.status = target

    # Событие отправляется только после успешного COMMIT.
    events.publish(events.OrderStatusChanged(order.id, order.status))
    return order


async def accept(order_id: int) -> db.OrderRow:
    return await _change_status(
        order_id, "accept", (db.OrderStatus.CREATED,), db.OrderStatus.ACCEPTED,
    )


async def mark_ready(order_id: int) -> db.OrderRow:
    return await _change_status(
        order_id, "mark_ready", (db.OrderStatus.ACCEPTED,), db.OrderStatus.READY,
    )


async def mark_delivered(order_id: int) -> db.OrderRow:
    return await _change_status(
        order_id, "mark_delivered", (db.OrderStatus.READY,), db.OrderStatus.DELIVERED,
    )


async def cancel(order_id: int, reason: str) -> db.OrderRow:
    return await _change_status(
        order_id, "cancel", (db.OrderStatus.CREATED, db.OrderStatus.ACCEPTED),
        db.OrderStatus.CANCELLED, reason,
    )
