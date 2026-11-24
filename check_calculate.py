from decimal import Decimal

from worker.domain import calculate


# 2490 × 5 % = 124.5. Начислиться должно 124 балла.
purchase = {
    "type": "purchase",
    "amount": Decimal("2490.00"),
}

result = calculate(purchase, 0, None, False)

print("Покупка:", result)
assert result == (124, None)
assert isinstance(result[0], int)


# 999 × 30 % = 299.7. Оплатить можно максимум 299 баллами.
redeem = {
    "type": "redeem",
    "amount": Decimal("999.00"),
    "points": 299,
}

result = calculate(redeem, 500, None, False)

print("Оплата 299 баллами:", result)
assert result == (-299, None)
assert isinstance(result[0], int)


# 300 баллов превышают допустимый лимит.
redeem["points"] = 300

result = calculate(redeem, 500, None, False)

print("Оплата 300 баллами:", result)
assert result == (0, "limit_exceeded")

print("Все проверки пройдены")