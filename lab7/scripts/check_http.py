"""Небольшая проверка работающего стенда. Счётчик заранее обнулить."""

import argparse
import json
from urllib.request import Request, urlopen

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--url", default="http://localhost:8000")
parser.add_argument("--mode", choices=["memory", "postgres"], default="postgres")
args = parser.parse_args()


def call(path, method="GET"):
    with urlopen(Request(args.url + path, method=method), timeout=5) as response:
        return json.load(response)


print("Пул:", call("/instances"))
sequence = [call("/process")["instance_id"] for _ in range(9)]
print("9 запросов /process:", sequence)
assert len(set(sequence[:3])) == 3, "Должны работать три разных экземпляра"
assert sequence[:3] == sequence[3:6] == sequence[6:9], "Нарушена очередь"

for _ in range(30):
    call("/visits", "POST")
values = [call("/visits") for _ in range(3)]
print("После 30 POST:", values)
expected = 10 if args.mode == "memory" else 30
assert {row["instance_id"] for row in values} == set(sequence)
assert all(row["visits"] == expected for row in values), "Перед проверкой обнулите счётчик"
print("Проверка пройдена")
