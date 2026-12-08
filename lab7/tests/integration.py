"""Реальные HTTP-процессы и отдельная тестовая БД, без имитации PostgreSQL.

Запуск: python tests/integration.py --database-url postgresql://.../lab7_test
База должна быть выделена для теста: counters и job_runs будут очищены.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psycopg
import requests

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--database-url", required=True)
parser.add_argument("--job-seconds", type=int, default=120)
args = parser.parse_args()
BASE = "http://127.0.0.1:18000"
processes = {}
logs = []
results = {}


def sql(query, params=None):
    with psycopg.connect(args.database_url) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else None


def start(name, mode="postgres", job=False):
    env = dict(os.environ, DATABASE_URL=args.database_url, COUNTER_MODE=mode,
               ENABLE_JOB="1" if job else "0", PYTHONUNBUFFERED="1")
    if name == "balancer":
        env.update(PORT="18000", BACKENDS="127.0.0.1:15001,127.0.0.1:15002,127.0.0.1:15003")
        script = "balancer/app.py"
    else:
        env.update(PORT=str(15000 + int(name[-1])), INSTANCE_ID=name)
        script = "service/app.py"
    log = open(ROOT / "tmp" / f"test-{name}.log", "ab")
    logs.append(log)
    processes[name] = subprocess.Popen(
        [sys.executable, script], cwd=ROOT, env=env, stdout=log, stderr=log,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def stop(name):
    proc = processes.pop(name)
    proc.terminate()
    proc.wait(timeout=10)


def call(path, method="GET", **kwargs):
    response = requests.request(method, BASE + path, timeout=5, **kwargs)
    response.raise_for_status()
    return response.json()


def wait_pool(count):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            pool = call("/instances")
            if sum(i["available"] for i in pool) == count:
                return pool
        except requests.RequestException:
            pass
        time.sleep(0.3)
    raise AssertionError(f"Не дождались {count} активных экземпляров")


def visits_test(expected):
    for _ in range(30):
        call("/visits", "POST")
    rows = [call("/visits") for _ in range(3)]
    assert len({r["instance_id"] for r in rows}) == 3
    assert all(r["visits"] == expected for r in rows), rows
    return rows


def save():
    target = ROOT / "verification" / "local-results.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2, default=str), flush=True)


try:
    (ROOT / "tmp").mkdir(exist_ok=True)
    sql((ROOT / "database/init.sql").read_text(encoding="utf-8"))
    sql("UPDATE counters SET value = 0 WHERE name = 'visits'")
    sql("TRUNCATE job_runs")
    results["database_version"] = sql("SELECT version()")[0][0]
    for n in range(1, 4):
        start(f"service{n}", mode="memory")
    start("balancer")
    wait_pool(3)
    seq = [call("/process")["instance_id"] for _ in range(9)]
    assert seq == ["service1", "service2", "service3"] * 3, seq
    results["round_robin"] = seq
    results["memory_counter"] = visits_test(10)
    print("Память и Round Robin: OK", flush=True)

    stop("service2")
    results["pool_after_stop"] = wait_pool(2)
    seq = [call("/process")["instance_id"] for _ in range(6)]
    assert set(seq) == {"service1", "service3"}
    assert all(seq[i] != seq[i+1] for i in range(5))
    results["after_stop"] = seq
    start("service2", mode="memory")
    results["pool_after_recovery"] = wait_pool(3)

    assert requests.post(BASE + "/instances", json={"host": "x", "port": 0}).status_code == 400
    assert requests.post(BASE + "/instances", json={"host": "127.0.0.1", "port": 15001}).status_code == 409
    call("/instances/127.0.0.1:15003", "DELETE")
    assert len(call("/instances")) == 2
    call("/instances", "POST", json={"host": "127.0.0.1", "port": 15003})
    wait_pool(3)
    results["pool_management"] = "add/delete/duplicate/invalid: OK"

    for n in range(1, 4):
        stop(f"service{n}")
    wait_pool(0)
    assert requests.get(BASE + "/process").status_code == 503
    for n in range(1, 4):
        start(f"service{n}")
    wait_pool(3)
    results["postgres_counter"] = visits_test(30)
    for n in range(1, 4):
        stop(f"service{n}")
    for n in range(1, 4):
        start(f"service{n}")
    # Процессы могут успеть перезапуститься между двумя health check.
    time.sleep(3)
    wait_pool(3)
    rows = [call("/visits") for _ in range(3)]
    assert all(r["visits"] == 30 for r in rows)
    results["after_restart"] = rows

    # Конкурентные запросы проверяют отсутствие потерянных прибавлений.
    sql("UPDATE counters SET value = 0 WHERE name = 'visits'")
    with ThreadPoolExecutor(max_workers=12) as executor:
        list(executor.map(lambda _: call("/visits", "POST"), range(90)))
    assert call("/visits")["visits"] == 90
    results["parallel_increments"] = 90
    sql("UPDATE counters SET value = 30 WHERE name = 'visits'")

    # Две настоящие сессии проверяют блокировку и освобождение при COMMIT.
    with psycopg.connect(args.database_url) as first:
        assert first.execute("SELECT pg_try_advisory_xact_lock(7001)").fetchone()[0]
        with psycopg.connect(args.database_url) as second:
            assert not second.execute("SELECT pg_try_advisory_xact_lock(7001)").fetchone()[0]
            first.commit()
            assert second.execute("SELECT pg_try_advisory_xact_lock(7001)").fetchone()[0]
    results["advisory_lock"] = "contention and release: OK"

    for n in range(1, 4):
        stop(f"service{n}")
    wait_pool(0)
    for n in range(1, 4):
        start(f"service{n}", job=True)
    wait_pool(3)
    print(f"Счётчик и отказоустойчивость: OK. Наблюдение фоновой задачи {args.job_seconds} секунд...", flush=True)
    start_slot = sql("SELECT floor(extract(epoch FROM clock_timestamp()) / 10)::bigint * 10")[0][0]
    deadline = time.monotonic() + args.job_seconds
    while time.monotonic() < deadline:
        time.sleep(min(5, max(0, deadline - time.monotonic())))
    # Берём только завершившиеся интервалы наблюдения.
    end_slot = sql("SELECT floor(extract(epoch FROM clock_timestamp()) / 10)::bigint * 10")[0][0]
    rows = sql("SELECT slot, instance_id, started_at FROM job_runs WHERE slot >= %s AND slot < %s ORDER BY slot", (start_slot, end_slot))
    assert [r[0] for r in rows] == list(range(start_slot, end_slot, 10)), rows
    results["job_observation_seconds"] = args.job_seconds
    results["job_completed_slots"] = rows
    last_slot, winner = sql("SELECT slot, instance_id FROM job_runs ORDER BY slot DESC LIMIT 1")[0]
    stop(winner)
    time.sleep(21)
    following = sql("SELECT slot, instance_id FROM job_runs WHERE slot > %s ORDER BY slot", (last_slot,))
    assert following and all(r[1] != winner for r in following)
    assert [r[0] for r in following] == list(range(last_slot + 10, following[-1][0] + 1, 10))
    results["stopped_job_winner"] = winner
    results["jobs_after_winner_stop"] = following
    results["status"] = "passed"
    save()
finally:
    for name in list(processes):
        stop(name)
    for log in logs:
        log.close()
