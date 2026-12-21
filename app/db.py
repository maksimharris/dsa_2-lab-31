import os
from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy import URL, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','review','inspection','accepted','received','rejected','cancelled')",
            name="valid_delivery_status",
        ),
        CheckConstraint("expected_quantity > 0", name="positive_expected_quantity"),
        CheckConstraint("actual_quantity >= 0", name="nonnegative_actual_quantity"),
        CheckConstraint("quality_result IN ('pass','fail')", name="valid_quality_result"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(36), unique=True)
    status: Mapped[str] = mapped_column(String(20), index=True, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    supplier: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(120))
    warehouse: Mapped[str] = mapped_column(String(120))
    waybill: Mapped[str] = mapped_column(String(120))
    expected_date: Mapped[date]
    expected_quantity: Mapped[int]
    actual_quantity: Mapped[int | None]
    quality_result: Mapped[str | None] = mapped_column(String(4))
    accounting_reference: Mapped[str | None] = mapped_column(String(120))


class History(Base):
    __tablename__ = "delivery_history"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), primary_key=True
    )
    delivery_id: Mapped[UUID] = mapped_column(ForeignKey(Delivery.id), index=True)
    action: Mapped[str] = mapped_column(String(30))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    actor_role: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(120))
    comment: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


url = URL.create(
    "postgresql+psycopg",
    username=os.getenv("POSTGRES_USER", "warehouse"),
    password=os.getenv("POSTGRES_PASSWORD"),
    host=os.getenv("POSTGRES_HOST", "db"),
    port=int(os.getenv("POSTGRES_PORT", "5432")),
    database=os.getenv("POSTGRES_DB", "warehouse"),
)
engine = create_engine(os.getenv("DATABASE_URL") or url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def session_scope():
    with SessionLocal() as session:
        yield session
