"""Простой балансировщик Round Robin с фоновыми health check."""

import os
import threading
import time

import requests
from flask import Flask, Response, jsonify, request

app = Flask(__name__)
pool_lock = threading.Lock()
pool = []
next_index = 0

for address in os.getenv(
    "BACKENDS", "localhost:5001,localhost:5002,localhost:5003"
).split(","):
    host, port = address.strip().rsplit(":", 1)
    pool.append({"host": host, "port": int(port), "available": False})


def check_instances():
    with pool_lock:
        instances = list(pool)
    for instance in instances:
        try:
            reply = requests.get(
                f"http://{instance['host']}:{instance['port']}/health", timeout=1
            )
            available = reply.status_code == 200
        except requests.RequestException:
            available = False
        with pool_lock:
            instance["available"] = available


def health_loop():
    while True:
        check_instances()
        time.sleep(5)


@app.get("/instances")
def list_instances():
    with pool_lock:
        return jsonify([dict(instance) for instance in pool])


@app.post("/instances")
def add_instance():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Передайте JSON с полями host и port"), 400
    host, port = data.get("host"), data.get("port")
    if (not isinstance(host, str) or not host.strip()
            or any(c in host for c in "/:?#@ ")
            or isinstance(port, bool) or not isinstance(port, int)
            or not 1 <= port <= 65535):
        return jsonify(error="Нужны имя хоста и целый порт от 1 до 65535"), 400
    with pool_lock:
        if any(i["host"] == host and i["port"] == port for i in pool):
            return jsonify(error="Экземпляр уже добавлен"), 409
        instance = {"host": host, "port": port, "available": False}
        pool.append(instance)
    # Фоновая проверка включит новый экземпляр, когда он ответит на /health.
    return jsonify(dict(instance)), 201


@app.delete("/instances/<host>:<int:port>")
def delete_instance(host, port):
    global next_index
    with pool_lock:
        for instance in pool:
            if instance["host"] == host and instance["port"] == port:
                pool.remove(instance)
                next_index = 0
                return jsonify(status="deleted")
    return jsonify(error="Экземпляр не найден"), 404


# Эти заголовки относятся к отдельному соединению и не передаются прокси.
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade",
}


@app.route("/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
@app.route("/<path:path>", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
def proxy(path):
    global next_index
    with pool_lock:
        active = [instance for instance in pool if instance["available"]]
        if not active:
            return jsonify(error="Нет доступных экземпляров"), 503
        instance = active[next_index % len(active)]
        next_index += 1

    url = f"http://{instance['host']}:{instance['port']}/{path}"
    if request.query_string:
        url += "?" + request.query_string.decode("latin-1")
    request_excluded = HOP_HEADERS | {"host", "content-length"}
    request_excluded |= {h.strip().lower() for h in request.headers.get("Connection", "").split(",")}
    headers = {k: v for k, v in request.headers if k.lower() not in request_excluded}
    try:
        reply = requests.request(
            method=request.method, url=url, data=request.get_data(), headers=headers,
            timeout=3, allow_redirects=False,
        )
    except requests.RequestException:
        with pool_lock:
            instance["available"] = False
        # Не повторяем POST: сервер мог увеличить счётчик до потери соединения.
        return jsonify(error="Ошибка соединения с экземпляром"), 502

    response_excluded = HOP_HEADERS | {"content-length", "content-encoding"}
    response_excluded |= {h.strip().lower() for h in reply.headers.get("Connection", "").split(",")}
    headers = {k: v for k, v in reply.headers.items() if k.lower() not in response_excluded}
    return Response(reply.content, status=reply.status_code, headers=headers)


if __name__ == "__main__":
    check_instances()
    threading.Thread(target=health_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")),
            debug=False, use_reloader=False)
