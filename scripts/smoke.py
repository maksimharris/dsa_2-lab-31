import json
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
ITEMS = "/api/v1/deliveries"


def request(path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = Request(BASE + path, data=body, headers={
        "Content-Type": "application/json", "X-Role": "supplier", "X-Actor": "Smoke Test",
    })
    with urlopen(req, timeout=4) as response:
        return response.status, json.load(response)


def main():
    deadline = time.monotonic() + 90
    while True:
        try:
            status, health = request("/health")
            if status == 200 and health == {"status": "ok", "db": "ok"}:
                break
        except (URLError, TimeoutError, ConnectionError):
            if time.monotonic() >= deadline:
                raise
        if time.monotonic() >= deadline:
            raise RuntimeError("The service did not become healthy.")
        time.sleep(2)

    status, delivery = request(ITEMS, {
        "supplier": "Smoke Test", "sku": "BOX-12", "warehouse": "Central",
        "waybill": "WB-CI", "expected_date": "2027-01-15", "expected_quantity": 20,
    })
    if status != 201 or delivery["status"] != "draft":
        raise RuntimeError(f"Delivery creation failed: {status} {delivery}")
    status, updated = request(f"{ITEMS}/{delivery['id']}/actions/submit", {})
    if status != 200 or updated["status"] != "review":
        raise RuntimeError(f"Submit failed: {status} {updated}")
    print(f"GET /health: 200. POST delivery: 201. POST submit: 200. {delivery['number']}: review")


if __name__ == "__main__":
    main()
