import asyncio
import json
import logging
import sys
import time
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field


class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
            "order_id": record.order_id,
        }, ensure_ascii=False)


logger = logging.getLogger("coffee")
logger.setLevel(logging.INFO)
handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logger.handlers = [handler]
logger.propagate = False

app = FastAPI()
PRICES = {"espresso": 150, "cappuccino": 220, "tea": 120}
orders = {}

REQUESTS = Counter("http_requests_total", "HTTP-запросы", ["method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Время ответа",
                    ["method", "path"], buckets=(.05, .1, .25, .5, 1, 2.5, 5))
CREATED = Counter("orders_created_total", "Созданные заказы", ["drink"])
IN_PROGRESS = Gauge("orders_in_progress", "Заказы в работе")


class OrderCreate(BaseModel):
    drink: Literal["espresso", "cappuccino", "tea"]
    quantity: int = Field(strict=True, ge=1, le=10)


@app.middleware("http")
async def metrics(request, call_next):
    if request.url.path in ("/metrics", "/health"):
        return await call_next(request)

    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        path = route.path if route else "unknown"
        LATENCY.labels(request.method, path).observe(time.perf_counter() - start)
        REQUESTS.labels(request.method, path, status).inc()


@app.get("/metrics")
async def get_metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/orders", status_code=201)
async def create_order(data: OrderCreate):
    order_id = str(uuid4())
    total = PRICES[data.drink] * data.quantity
    await asyncio.sleep(0.2)  # Имитация успешной оплаты
    order = {"id": order_id, "drink": data.drink, "quantity": data.quantity,
             "total": total, "status": "in_progress"}
    orders[order_id] = order
    CREATED.labels(data.drink).inc()
    IN_PROGRESS.inc()
    logger.info("order_created", extra={"order_id": order_id})
    return order


@app.post("/orders/{order_id}/complete")
async def complete_order(order_id: str):
    order = orders.get(order_id)
    if order is None:
        raise HTTPException(404, "Заказ не найден")
    if order["status"] == "completed":
        raise HTTPException(409, "Заказ уже выполнен")
    order["status"] = "completed"
    IN_PROGRESS.dec()
    logger.info("order_completed", extra={"order_id": order_id})
    return order
