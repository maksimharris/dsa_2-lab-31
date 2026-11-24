"""Передача событий внутри одного процесса приложения."""

import asyncio
from dataclasses import dataclass

from app.db import OrderStatus


@dataclass(frozen=True)
class OrderStatusChanged:
    order_id: int
    status: OrderStatus


_queues: dict[int, set[asyncio.Queue[OrderStatusChanged]]] = {}


def subscribe(order_id: int) -> asyncio.Queue[OrderStatusChanged]:
    queue = asyncio.Queue()
    _queues.setdefault(order_id, set()).add(queue)
    return queue


def unsubscribe(order_id: int, queue: asyncio.Queue[OrderStatusChanged]) -> None:
    queues = _queues.get(order_id)
    if queues is not None:
        queues.discard(queue)
        if not queues:
            del _queues[order_id]


def publish(event: OrderStatusChanged) -> None:
    for queue in _queues.get(event.order_id, ()):
        queue.put_nowait(event)
