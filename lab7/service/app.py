"""Экземпляр сервиса: счётчик посещений и периодическая задача."""

import logging
import os
import threading
import time

import psycopg
from flask import Flask, jsonify, request

app = Flask(__name__)
INSTANCE_ID = os.getenv("INSTANCE_ID", "service1")
PORT = int(os.getenv("PORT", "5001"))
COUNTER_MODE = os.getenv("COUNTER_MODE", "postgres")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://lab7:lab7@localhost:5432/lab7"
)
JOB_KEY = 7001  # Один и тот же ключ у всех экземпляров.
visits = 0
visits_lock = threading.Lock()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")


def connect():
    return psycopg.connect(DATABASE_URL, connect_timeout=3)


@app.get("/health")
def health():
    # В итоговом режиме проверяем и зависимость от общей БД.
    if COUNTER_MODE == "postgres":
        try:
            with connect() as conn:
                conn.execute("SELECT 1")
        except psycopg.Error:
            return jsonify(status="unavailable", instance_id=INSTANCE_ID), 503
    return jsonify(status="ok", instance_id=INSTANCE_ID)


@app.get("/process")
def process():
    return jsonify(instance_id=INSTANCE_ID)


@app.route("/visits", methods=["GET", "POST"])
def count_visits():
    global visits
    if COUNTER_MODE == "memory":
        # Эта блокировка защищает потоки только внутри одного процесса.
        with visits_lock:
            if request.method == "POST":
                visits += 1
            value = visits
    else:
        try:
            with connect() as conn:
                if request.method == "POST":
                    row = conn.execute(
                        "UPDATE counters SET value = value + 1 "
                        "WHERE name = 'visits' RETURNING value"
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT value FROM counters WHERE name = 'visits'"
                    ).fetchone()
                value = row[0]
        except psycopg.Error:
            app.logger.exception("Ошибка доступа к счётчику")
            return jsonify(error="База данных недоступна"), 503
    return jsonify(instance_id=INSTANCE_ID, visits=value)


def run_job():
    """Проверка, полезная работа и запись выполняются в одной транзакции."""
    with connect() as conn:
        locked = conn.execute(
            "SELECT pg_try_advisory_xact_lock(%s)", (JOB_KEY,)
        ).fetchone()[0]
        if not locked:
            app.logger.info("%s: пропуск, блокировка занята", INSTANCE_ID)
            return

        # Часы БД общие для всех экземпляров. slot - Unix-время начала интервала.
        slot = conn.execute(
            "SELECT floor(extract(epoch FROM clock_timestamp()) / 10)::bigint * 10"
        ).fetchone()[0]
        exists = conn.execute(
            "SELECT 1 FROM job_runs WHERE slot = %s", (slot,)
        ).fetchone()
        if exists:
            app.logger.info("%s: пропуск, интервал %s уже выполнен", INSTANCE_ID, slot)
            return

        # Простая учебная задача: сохранить факт обработки текущего интервала.
        conn.execute(
            "INSERT INTO job_runs (slot, instance_id) VALUES (%s, %s)",
            (slot, INSTANCE_ID),
        )
    # Соединение вышло из with: COMMIT выполнен, блокировка снята.
    app.logger.info("%s: задача выполнена, slot=%s", INSTANCE_ID, slot)


def job_loop():
    while True:
        try:
            run_job()
        except psycopg.Error:
            app.logger.exception("Ошибка фоновой задачи")
        # Просыпаемся у начала следующего общего 10-секундного интервала.
        time.sleep(10 - time.time() % 10)


if __name__ == "__main__":
    if COUNTER_MODE not in ("memory", "postgres"):
        raise ValueError("COUNTER_MODE должен быть memory или postgres")
    if os.getenv("ENABLE_JOB", "1") == "1":
        threading.Thread(target=job_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT, debug=False, use_reloader=False)
