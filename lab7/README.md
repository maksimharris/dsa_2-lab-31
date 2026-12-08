# Лабораторная работа 7. Масштабирование ПО

Простой учебный проект на Flask и PostgreSQL. Три одинаковых сервиса работают
за балансировщиком Round Robin. Счётчик хранится в общей БД, периодическую
задачу в каждом интервале выполняет один экземпляр.

**Начать с [ЛР7_объяснения.md](ЛР7_объяснения.md):** там разбор по разделам I-VII,
команды для демонстрации, SQL и ответы на вопросы защиты.

## Быстрый запуск итогового варианта

Открыть Docker Desktop, дождаться запуска движка. В PowerShell из папки `lab7`:

```powershell
docker compose up -d --build
Start-Sleep -Seconds 10
Invoke-RestMethod http://localhost:8000/instances
Invoke-RestMethod http://localhost:8000/process
Invoke-RestMethod -Method Post http://localhost:8000/visits
Invoke-RestMethod http://localhost:8000/visits
```

Должны быть доступны три экземпляра. При первой сборке нужно дождаться
окончания загрузки образов. На хост опубликован только порт `8000`.

```powershell
docker compose logs --tail 30 service1 service2 service3
docker compose down
```

`down` останавливает стенд. Данные PostgreSQL сохраняются в именованном томе.

## Файлы

| Файл | Назначение |
| --- | --- |
| `service/app.py` | Четыре эндпоинта сервиса, оба режима счётчика, фоновая задача |
| `balancer/app.py` | Пул, Round Robin, проверка доступности и перенаправление |
| `database/init.sql` | Таблицы `counters` и `job_runs` |
| `docker-compose.yml` | Итоговый стенд из пяти контейнеров |
| `compose.memory.yml` | Режим счётчика в памяти для учебного сравнения |
| `compose.local-db.yml` | Публикация порта БД для этапа с локальными Python-процессами |
| `scripts/start-local.ps1` | Запуск трёх локальных сервисов и балансировщика |
| `scripts/check_http.py` | Девять GET /process, 30 POST /visits и три GET /visits |
| `tests/integration.py` | Проверка локальных процессов с настоящей тестовой PostgreSQL |
| `tests/docker_check.py` | Повторение проверок III-V в Docker, включая две минуты задач |
| `verification/` | Сохранённые результаты фактических проверок |

## Установка Python-зависимостей

Нужна только для запуска вне Docker и для Python-скриптов проверки:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r service/requirements.txt -r balancer/requirements.txt
```

Скрипт локального запуска сам использует `.venv`, если она существует.
Активация окружения не обязательна.

## Автоматическое повторение проверки Docker

```powershell
.\.venv\Scripts\python.exe tests/docker_check.py
```

Сначала собрать образы командой быстрого запуска. Проверка занимает несколько
минут: переключает режимы, обнуляет учебный счётчик и очищает `job_runs` только
этого проекта. По завершении оставляет все три экземпляра работающими,
счётчик равным 30 и обновляет `verification/docker-results.json`.

## Если запуск не удался

- Ошибка подключения к Docker: дождаться запуска движка в Docker Desktop.
- Занят порт `8000`: остановить прежний экземпляр балансировщика. Его адрес
  одинаков для локального и контейнерного вариантов, одновременно они не нужны.
- В `/instances` пока `available: false`: подождать очередной проверки, посмотреть
  `docker compose logs --tail 30`.
- Изменения `init.sql` не применились: скрипты `/docker-entrypoint-initdb.d` работают
  только при первом создании БД. Повторно применить схему без удаления данных:

  ```powershell
  Get-Content -Raw database/init.sql | docker compose exec -T db psql -U lab7 -d lab7 -v ON_ERROR_STOP=1
  ```

Это учебный сервер Flask с выключенным перезагрузчиком кода. Для выполнения
лабораторной не нужны Nginx, Redis, Celery, Kubernetes или асинхронный код.
