"""Заполнение пустой базы: python -m app.seed."""

import asyncio
from decimal import Decimal

from sqlalchemy import select

from app import db, services


async def seed() -> None:
    await db.create_tables()
    menus = []
    async with db.Session() as session:
        async with session.begin():
            if await session.scalar(select(db.RestaurantRow.id).limit(1)) is not None:
                raise ValueError("База уже заполнена. Используйте пустую базу; данные не удалены.")
            for number in range(1, 6):
                restaurant = db.RestaurantRow(
                    name=f"Ресторан {number}", address=f"ул. Советская, {number}",
                )
                session.add(restaurant)
                await session.flush()
                dishes = []
                for dish_number in range(1, 11):
                    dish = db.DishRow(
                        restaurant_id=restaurant.id, name=f"Блюдо {dish_number}",
                        price=Decimal("100.00") + Decimal(dish_number * 25 + number),
                    )
                    session.add(dish)
                    dishes.append(dish)
                await session.flush()
                menus.append((restaurant.id, [dish.id for dish in dishes]))

    # Чередуем состояния и рестораны, чтобы получить по 20 заказов каждого вида.
    for number in range(100):
        restaurant_id, dish_ids = menus[number % 5]
        items = [
            services.OrderItemInput(dish_ids[i], (number + i) % 20 + 1)
            for i in range(number % 10 + 1)
        ]
        order = await services.create_order(
            restaurant_id, f"Клиент {number + 1}", f"ул. Ленина, {number + 1}", items,
        )
        state = (number // 5) % 5
        if state in (1, 2, 3):
            await services.accept(order.id)
        if state in (2, 3):
            await services.mark_ready(order.id)
        if state == 3:
            await services.mark_delivered(order.id)
        if state == 4:
            await services.cancel(order.id, "Клиент изменил планы")
    print("Добавлено: 5 ресторанов, 50 блюд, 100 заказов (по 20 каждого состояния).")


async def main() -> None:
    try:
        await seed()
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
