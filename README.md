# РГЗ, вариант 30 — приёмка товара на склад

[![RGR CI/CD](https://github.com/maksimharris/dsa_2-lab-31/actions/workflows/pipeline.yml/badge.svg?branch=main)](https://github.com/maksimharris/dsa_2-lab-31/actions/workflows/pipeline.yml)

Сервис ведёт поставку от регистрации до оприходования, отказа или закрытия. Роли: поставщик (`supplier`), кладовщик (`warehouse`), контроль качества (`quality`), бухгалтерия (`accounting`), система (`system`). Роль и исполнитель передаются как `X-Role` и `X-Actor`. Это учебная модель без аутентификации. Действие `expire` вызывается явно от `system`, как предусмотрено заданием.

## Запуск

Установите `POSTGRES_PASSWORD` в окружении или в локальном игнорируемом файле `.env`. В Actions пароль поступает из одноимённого секрета репозитория.

```sh
docker compose up -d --build
docker compose ps -a
python -m scripts.smoke
docker compose down
```

OpenAPI доступен в [Swagger UI](http://127.0.0.1:8000/docs). Базовый путь сущности — `/api/v1/deliveries`. Пример создания:

```sh
curl -X POST http://127.0.0.1:8000/api/v1/deliveries \
  -H 'Content-Type: application/json' -H 'X-Role: supplier' -H 'X-Actor: Supplier' \
  -d '{"supplier":"Vendor Ltd","sku":"BOX-12","warehouse":"Central","waybill":"WB-01","expected_date":"2027-01-15","expected_quantity":20}'
```

Подставьте полученный UUID в `GET /api/v1/deliveries/{id}/actions` с заголовком `X-Role`, чтобы увидеть доступные роли действия. Передайте пустой объект или требуемые поля в `POST /api/v1/deliveries/{id}/actions/{action}`. История доступна по `GET /api/v1/deliveries/{id}/history`. В списке поддерживаются повторяемый `status`, `sku`, `created_from` и `created_to` (ISO 8601 с часовым поясом), `limit` и `offset`.

## Проверки

Для локальных интеграционных тестов используйте отдельную базу PostgreSQL с установленными `POSTGRES_HOST`, `POSTGRES_PASSWORD` и, при необходимости, `POSTGRES_DB`, `POSTGRES_USER` и `POSTGRES_PORT`. Вместо них можно задать `DATABASE_URL`.

```sh
python -m pip install -r requirements-dev.txt
ruff check app scripts tests
python -m scripts.create_schema
python -m pytest -q
```

## Модели процесса

- BPMN [исходник](docs/receiving.bpmn) · [изображение](docs/receiving.png)
- UML [исходник](docs/states.puml) · [изображение](docs/states.png)
- [Состояния и таблица переходов](docs/transitions.md)

Замер CI: в этом PR используются параллельные jobs и pip-кэш, сохранённый в main.
