# ЛР № 9. Телеметрия кофейни

Запуск из каталога lab9 (Docker Compose и Python 3 на хосте):

```sh
docker compose up -d --build
python check.py
# Дождитесь двух опросов Prometheus
sleep 12
python check.py
docker compose logs app
```

- http://localhost:8000/docs — API. Заказы хранятся в памяти одного процесса.
- http://localhost:8000/metrics — метрики. После двух проверок в работе 4 заказа.
- http://localhost:9090/targets — цель app должна быть UP.
- http://localhost:3000/d/coffee — панель «Кофейня» (при первом входе admin/admin). Источник и панель подключаются автоматически. Для наблюдения за изменениями повторяйте проверку с паузами по 10–15 секунд. При отсутствии запросов доля ошибок и p95 не определены.
- http://localhost:9090/alerts — для проверки ServiceDown выполните `docker compose stop app`, подождите 45 секунд и проверьте Firing. Выполните `docker compose start app` и дождитесь Inactive. Повторите цикл. При перезапуске заказы сбрасываются.

Остановка: `docker compose down`.
