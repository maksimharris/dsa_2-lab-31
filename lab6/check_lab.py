"""Проверки раздела II. Нужна отдельная пустая PostgreSQL-база.

Адрес задаётся переменной TEST_DATABASE_URL. Данные тестов остаются в ней.
"""

import asyncio
import os
from collections import Counter
from decimal import Decimal
from itertools import product

test_url = os.getenv("TEST_DATABASE_URL")
if not test_url:
    raise SystemExit("Задайте TEST_DATABASE_URL для отдельной пустой PostgreSQL-базы")
os.environ["DATABASE_URL"] = test_url

from sqlalchemy import event, select

from app import db, events, services
from app.seed import seed


async def expect_error(error_type, operation):
    try:
        await operation
    except error_type:
        return
    raise AssertionError(f"Ожидалось исключение {error_type.__name__}")


async def main():
    try:
        await seed()
        async with db.Session() as session:
            restaurants = list(await session.scalars(select(db.RestaurantRow)))
            dishes = list(await session.scalars(select(db.DishRow)))
        orders = await db.list_orders()
        assert len(restaurants) == 5 and len(dishes) == 50 and len(orders) == 100
        assert Counter(order.status for order in orders) == {status: 20 for status in db.OrderStatus}
        assert Counter(dish.restaurant_id for dish in dishes) == {r.id: 10 for r in restaurants}
        all_items = await db.get_items_by_orders([o.id for o in orders])
        for order in orders:
            items = all_items[order.id]
            assert 1 <= len(items) <= 10
            assert len({item.dish_id for item in items}) == len(items)
            assert all(1 <= item.quantity <= 20 for item in items)
            assert order.total == sum((item.amount for item in items), Decimal("0.00"))
            if order.status == db.OrderStatus.CANCELLED:
                assert 3 <= len(order.cancel_reason) <= 200
        assert orders == sorted(orders, key=lambda o: (o.created_at, o.id), reverse=True)
        for status in db.OrderStatus:
            found = await db.list_orders(status)
            assert len(found) == 20 and all(o.status == status for o in found)
        print("OK: заполнение, суммы, ограничения, фильтрация и сортировка")

        restaurant = restaurants[0]
        menu = await db.list_dishes(restaurant.id)
        dish = menu[0]
        foreign_dish = next(d for d in dishes if d.restaurant_id != restaurant.id)
        missing = max(d.id for d in dishes) + 1000

        assert (await db.get_restaurant(restaurant.id)).name == restaurant.name
        assert (await db.get_dish(dish.id)).price == dish.price
        assert await db.get_restaurant(-1) is None
        assert await db.get_dish(-1) is None
        assert await db.get_order(-1) is None
        assert await db.get_items(-1) == []

        # Проверяем реальное число SQL-запросов пакетных функций.
        statements = []

        def count_sql(connection, cursor, statement, parameters, context, many):
            statements.append(statement)

        event.listen(db.engine.sync_engine, "before_cursor_execute", count_sql)
        try:
            for ids in ([restaurant.id, -1], []):
                statements.clear()
                found = await db.get_restaurants(ids)
                assert len(statements) == 1
                assert set(found) == ({restaurant.id} if ids else set())
            for ids in ([dish.id, missing], []):
                statements.clear()
                found = await db.get_dishes(ids)
                assert len(statements) == 1
                assert set(found) == ({dish.id} if ids else set())
            for ids in ([orders[0].id, -1], []):
                statements.clear()
                found = await db.get_items_by_orders(ids)
                assert len(statements) == 1
                assert set(found) == set(ids)
                if ids:
                    assert found[-1] == [] and found[orders[0].id]
            statements.clear()
            assert len(await db.list_dishes(restaurant.id)) == 10
            assert len(statements) == 1
        finally:
            event.remove(db.engine.sync_engine, "before_cursor_execute", count_sql)
        print("OK: одиночное чтение и один SQL-запрос в каждой пакетной функции")

        async def create(items=None, restaurant_id=restaurant.id, name="Иван", address="ул. Ленина, 1"):
            if items is None:
                items = [services.OrderItemInput(dish.id, 2)]
            return await services.create_order(restaurant_id, name, address, items)

        invalid_items = [
            [], [services.OrderItemInput(dish.id, 1)] * 11,
            [services.OrderItemInput(dish.id, 1)] * 2,
            [services.OrderItemInput(foreign_dish.id, 1)],
        ]
        invalid_items += [[services.OrderItemInput(dish.id, q)] for q in [0, 21, 1.5, True]]
        before = len(await db.list_orders())
        for items in invalid_items:
            await expect_error(services.OrderValidationError, create(items))
        await expect_error(services.OrderValidationError, create(name="  "))
        await expect_error(services.OrderValidationError, create(address="  "))
        await expect_error(services.NotFound, create(restaurant_id=-1))
        await expect_error(services.NotFound, create([services.OrderItemInput(missing, 1)]))
        assert len(await db.list_orders()) == before
        maximum = await create([services.OrderItemInput(d.id, 20) for d in menu])
        assert len(await db.get_items(maximum.id)) == 10

        order = await create()
        original_total = order.total
        assert original_total == dish.price * 2
        async with db.Session.begin() as session:
            stored_dish = await session.get(db.DishRow, dish.id)
            stored_dish.price += Decimal("50.00")
        assert (await db.get_items(order.id))[0].price == dish.price
        assert (await db.get_order(order.id)).total == original_total
        print("OK: оформление, ошибки без частичного сохранения и фиксация цены")

        # Все 5 состояний x все 4 события, включая запрет выхода из конечных состояний.
        allowed = {
            (db.OrderStatus.CREATED, "accept"): db.OrderStatus.ACCEPTED,
            (db.OrderStatus.ACCEPTED, "mark_ready"): db.OrderStatus.READY,
            (db.OrderStatus.READY, "mark_delivered"): db.OrderStatus.DELIVERED,
            (db.OrderStatus.CREATED, "cancel"): db.OrderStatus.CANCELLED,
            (db.OrderStatus.ACCEPTED, "cancel"): db.OrderStatus.CANCELLED,
        }
        for state, action in product(db.OrderStatus, ["accept", "mark_ready", "mark_delivered", "cancel"]):
            order = await create()
            if state in (db.OrderStatus.ACCEPTED, db.OrderStatus.READY, db.OrderStatus.DELIVERED):
                await services.accept(order.id)
            if state in (db.OrderStatus.READY, db.OrderStatus.DELIVERED):
                await services.mark_ready(order.id)
            if state == db.OrderStatus.DELIVERED:
                await services.mark_delivered(order.id)
            if state == db.OrderStatus.CANCELLED:
                await services.cancel(order.id, "Передумал")
            queue = events.subscribe(order.id)
            second_queue = events.subscribe(order.id)
            try:
                operation = getattr(services, action)
                args = (order.id, "Передумал") if action == "cancel" else (order.id,)
                target = allowed.get((state, action))
                if target is None:
                    await expect_error(services.TransitionNotAllowed, operation(*args))
                    assert (await db.get_order(order.id)).status == state
                    assert queue.empty() and second_queue.empty()
                else:
                    result = await operation(*args)
                    assert result.status == target
                    assert (await db.get_order(order.id)).status == target
                    expected = events.OrderStatusChanged(order.id, target)
                    assert queue.get_nowait() == second_queue.get_nowait() == expected
            finally:
                events.unsubscribe(order.id, queue)
                events.unsubscribe(order.id, second_queue)

        for action in [services.accept, services.mark_ready, services.mark_delivered]:
            await expect_error(services.NotFound, action(-1))
        await expect_error(services.NotFound, services.cancel(-1, "Передумал"))
        order = await create()
        queue = events.subscribe(order.id)
        try:
            for reason in ["", "  ", "аб", "а" * 201]:
                await expect_error(services.OrderValidationError, services.cancel(order.id, reason))
                assert (await db.get_order(order.id)).status == db.OrderStatus.CREATED
                assert queue.empty()
            await services.cancel(order.id, "абв")
        finally:
            events.unsubscribe(order.id, queue)
        order = await create()
        await services.cancel(order.id, "а" * 200)
        print("OK: все 20 сочетаний состояния и события, причины отмены, доставка событий")

        order = await create()
        results = await asyncio.gather(services.accept(order.id), services.accept(order.id), return_exceptions=True)
        assert sum(isinstance(r, db.OrderRow) for r in results) == 1
        assert sum(isinstance(r, services.TransitionNotAllowed) for r in results) == 1
        assert not events._queues
        await expect_error(ValueError, seed())
        print("OK: одновременное принятие заказа и защита от повторного заполнения")
        print("Все проверки разделов I и II пройдены.")
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
