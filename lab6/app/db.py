"""Таблицы и функции чтения. Здесь нет зависимости от GraphQL."""

import os
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Numeric,
    String, UniqueConstraint, select,
)
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://lab6:lab6@localhost:5432/lab6",
)
engine = create_async_engine(DATABASE_URL, echo=True)
Session = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class OrderStatus(Enum):
    CREATED = "CREATED"
    ACCEPTED = "ACCEPTED"
    READY = "READY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class RestaurantRow(Base):
    __tablename__ = "restaurants"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    address: Mapped[str] = mapped_column(String)


class DishRow(Base):
    __tablename__ = "dishes"
    __table_args__ = (CheckConstraint("price >= 0"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"))
    name: Mapped[str] = mapped_column(String)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))


class OrderRow(Base):
    __tablename__ = "orders"
    __table_args__ = (CheckConstraint("total >= 0"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"))
    customer_name: Mapped[str] = mapped_column(String)
    delivery_address: Mapped[str] = mapped_column(String)
    status: Mapped[OrderStatus] = mapped_column(
        SAEnum(OrderStatus, name="order_status"), default=OrderStatus.CREATED,
    )
    cancel_reason: Mapped[str | None] = mapped_column(String(200))
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
    )


class OrderItemRow(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "dish_id"),
        CheckConstraint("quantity BETWEEN 1 AND 20"),
        CheckConstraint("price >= 0"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    dish_id: Mapped[int] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    @property
    def amount(self) -> Decimal:
        return self.price * self.quantity


async def create_tables() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def get_restaurant(id: int) -> RestaurantRow | None:
    async with Session() as session:
        return await session.get(RestaurantRow, id)


async def get_dish(id: int) -> DishRow | None:
    async with Session() as session:
        return await session.get(DishRow, id)


async def get_order(id: int) -> OrderRow | None:
    async with Session() as session:
        return await session.get(OrderRow, id)


async def get_items(order_id: int) -> list[OrderItemRow]:
    async with Session() as session:
        rows = await session.scalars(
            select(OrderItemRow).where(OrderItemRow.order_id == order_id)
            .order_by(OrderItemRow.id)
        )
        return list(rows)


async def list_dishes(restaurant_id: int) -> list[DishRow]:
    async with Session() as session:
        rows = await session.scalars(
            select(DishRow).where(DishRow.restaurant_id == restaurant_id)
            .order_by(DishRow.id)
        )
        return list(rows)


async def list_restaurants() -> list[RestaurantRow]:
    async with Session() as session:
        return list(await session.scalars(select(RestaurantRow).order_by(RestaurantRow.id)))


async def get_restaurants(ids: list[int]) -> dict[int, RestaurantRow]:
    async with Session() as session:
        rows = await session.scalars(
            select(RestaurantRow).where(RestaurantRow.id.in_(ids))
        )
        return {row.id: row for row in rows}


async def get_dishes(ids: list[int]) -> dict[int, DishRow]:
    async with Session() as session:
        rows = await session.scalars(select(DishRow).where(DishRow.id.in_(ids)))
        return {row.id: row for row in rows}


async def get_items_by_orders(order_ids: list[int]) -> dict[int, list[OrderItemRow]]:
    result = {order_id: [] for order_id in order_ids}
    async with Session() as session:
        rows = await session.scalars(
            select(OrderItemRow).where(OrderItemRow.order_id.in_(order_ids))
            .order_by(OrderItemRow.id)
        )
        for row in rows:
            result[row.order_id].append(row)
    return result


async def list_orders(status: OrderStatus | None = None) -> list[OrderRow]:
    query = select(OrderRow).order_by(OrderRow.created_at.desc(), OrderRow.id.desc())
    if status is not None:
        query = query.where(OrderRow.status == status)
    async with Session() as session:
        return list(await session.scalars(query))
