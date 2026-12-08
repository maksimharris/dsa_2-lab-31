"""Проверки разделов III-V в уже собранном Docker-стенде lab7.

Запуск: python tests/docker_check.py
Скрипт пересоздаёт только контейнеры этого проекта, обнуляет его учебный
счётчик и очищает job_runs. Требует запущенный Docker Desktop.
"""

import json
from pathlib import Path
import subprocess
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://localhost:8000"
results = {}


def compose(*args):
    return subprocess.check_output(
        ["docker", "compose", "-f", "docker-compose.yml", *args],
        cwd=ROOT, text=True, encoding="utf-8",
    ).strip()


def sql(query):
    return compose("exec", "-T", "db", "psql", "-U", "lab7", "-d", "lab7",
                   "-At", "-v", "ON_ERROR_STOP=1", "-c", query)


def call(path, method="GET", **kwargs):
    response = requests.request(method, BASE + path, timeout=5, **kwargs)
    response.raise_for_status()
    return response.json()


def wait_pool(count):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        try:
            pool = call("/instances")
            if sum(i["available"] for i in pool) == count:
                return pool
        except requests.RequestException:
            pass
        time.sleep(0.5)
    raise AssertionError(f"Не дождались {count} доступных экземпляров")


def check_visits(expected):
    for _ in range(30):
        call("/visits", "POST")
    values = [call("/visits") for _ in range(3)]
    assert len({v["instance_id"] for v in values}) == 3
    assert all(v["visits"] == expected for v in values), values
    return values


# Режим памяти: каждый процесс должен начинать с нуля.
subprocess.run(
    ["docker", "compose", "-f", "docker-compose.yml", "-f", "compose.memory.yml",
     "up", "-d", "--force-recreate", "service1", "service2", "service3", "balancer"],
    cwd=ROOT, check=True,
)
wait_pool(3)
sequence = [call("/process")["instance_id"] for _ in range(9)]
assert sequence == ["service1", "service2", "service3"] * 3, sequence
results["round_robin"] = sequence
results["memory_counter"] = check_visits(10)
print("Docker: память и очередь OK", flush=True)

compose("stop", "service2")
results["pool_after_stop"] = wait_pool(2)
sequence = [call("/process")["instance_id"] for _ in range(6)]
assert set(sequence) == {"service1", "service3"}
assert all(sequence[i] != sequence[i+1] for i in range(5))
results["after_stop"] = sequence
compose("start", "service2")
results["pool_after_recovery"] = wait_pool(3)

call("/instances/service3:5003", "DELETE")
assert len(call("/instances")) == 2
call("/instances", "POST", json={"host": "service3", "port": 5003})
wait_pool(3)
results["pool_management"] = "delete/add: OK"

# Итоговый режим: общая БД, фоновые задачи включены.
compose("up", "-d", "--force-recreate", "service1", "service2", "service3", "balancer")
wait_pool(3)
sql("UPDATE counters SET value = 0 WHERE name = 'visits'")
results["postgres_counter"] = check_visits(30)
compose("restart", "service1", "service2", "service3")
time.sleep(4)
wait_pool(3)
values = [call("/visits") for _ in range(3)]
assert all(v["visits"] == 30 for v in values)
results["after_restart"] = values
results["database_version"] = sql("SELECT version()")

sql("TRUNCATE job_runs")
start_slot = int(sql("SELECT floor(extract(epoch FROM clock_timestamp()) / 10)::bigint * 10"))
print("Docker: счётчик и перезапуск OK. Наблюдение фоновой задачи 120 секунд...", flush=True)
deadline = time.monotonic() + 120
while time.monotonic() < deadline:
    time.sleep(min(5, max(0, deadline - time.monotonic())))
end_slot = int(sql("SELECT floor(extract(epoch FROM clock_timestamp()) / 10)::bigint * 10"))
# Текущий на старте неполный интервал мог уже быть обработан до TRUNCATE.
# Проверяем полностью наблюдавшиеся интервалы, исключая оба граничных.
rows = sql(f"SELECT slot, instance_id, started_at FROM job_runs WHERE slot > {start_slot} AND slot < {end_slot} ORDER BY slot")
slots = [int(line.split("|")[0]) for line in rows.splitlines()]
assert slots == list(range(start_slot + 10, end_slot, 10)), rows
assert sql("SELECT count(*) FROM (SELECT slot FROM job_runs GROUP BY slot HAVING count(*) > 1) s") == "0"
results["job_observation_seconds"] = 120
results["job_completed_slots"] = rows.splitlines()
last = sql("SELECT slot, instance_id FROM job_runs ORDER BY slot DESC LIMIT 1").split("|")
last_slot, winner = int(last[0]), last[1]
compose("stop", winner)
# Docker останавливает контейнер не мгновенно: во время ожидания он ещё
# может успеть выполнить задачу. Проверяем интервалы ПОСЛЕ завершения stop.
stopped_after_slot = int(sql("SELECT floor(extract(epoch FROM clock_timestamp()) / 10)::bigint * 10"))
time.sleep(21)
following = sql(f"SELECT slot, instance_id FROM job_runs WHERE slot > {stopped_after_slot} ORDER BY slot")
lines = [line.split("|") for line in following.splitlines()]
assert lines and all(line[1] != winner for line in lines)
assert [int(line[0]) for line in lines] == list(range(stopped_after_slot+10, int(lines[-1][0])+1, 10))
results["stopped_job_winner"] = winner
results["stop_completed_slot"] = stopped_after_slot
results["jobs_after_winner_stop"] = following.splitlines()
compose("start", winner)
wait_pool(3)

config = json.loads(compose("config", "--format", "json"))
published = {name: service.get("ports") for name, service in config["services"].items() if service.get("ports")}
assert set(published) == {"balancer"}, published
results["published_ports"] = published
results["status"] = "passed"
target = ROOT / "verification" / "docker-results.json"
target.parent.mkdir(exist_ok=True)
target.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(results, ensure_ascii=False, indent=2), flush=True)
