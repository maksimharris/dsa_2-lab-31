import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import UUID


def post(path, code, data=None):
    request = Request("http://localhost:8000/orders" + path, method="POST",
                      data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    try:
        response = urlopen(request)
    except HTTPError as error:
        response = error
    assert response.code == code, response.code
    return json.load(response)


if __name__ == "__main__":
    assert json.load(urlopen("http://localhost:8000/health")) == {"status": "ok"}
    ids = []
    for drink, price, count in [("espresso", 150, 2), ("cappuccino", 220, 1),
                                ("tea", 120, 10), ("tea", 120, 1), ("espresso", 150, 3)]:
        order = post("", 201, {"drink": drink, "quantity": count})
        assert UUID(order["id"]) and order["id"] not in ids
        assert order["total"] == price * count and order["status"] == "in_progress"
        ids.append(order["id"])
        print(201, order)
    for key in ids[:3]:
        assert post(f"/{key}/complete", 200)["status"] == "completed"
        print(200, key)
    post(f"/{ids[0]}/complete", 409)
    post("/missing/complete", 404)
    for drink, count in [("tea", 0), ("tea", 11), ("milk", 1)]:
        post("", 422, {"drink": drink, "quantity": count})
    print("409, 404, 422 OK")
