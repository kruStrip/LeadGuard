# LeadGuard — эксплуатация

Документ для дежурного/DevOps: как понять, что система работает, что делать при сбое и какие действия запрещены. Все команды предполагают каталог `/opt/leadguard` и venv `.venv`.

## 1. Карта процессов

| Процесс | Команда | Назначение | Остановка |
|---|---|---|---|
| API/UI | `python -m app.cli serve --host 127.0.0.1 --port 8000` | HTTP API, Jinja2 UI, health, metrics | `systemctl stop leadguard-api` |
| Publisher | `python -m app.cli worker publisher` | публикация outbox → задания доставки | `systemctl stop leadguard-publisher` |
| Delivery | `python -m app.cli worker delivery` | вызов CRM, attempts, статусы | `systemctl stop leadguard-delivery` |
| Reconcile | `python -m app.cli worker reconcile` | сверка неопределённых/принятых заявок | `systemctl stop leadguard-reconcile` |
| Checks | `python -m app.cli worker checks` | freshness, независимые проверки, уведомления | `systemctl stop leadguard-checks` |
| CRM-эмулятор | только dev/education | имитация CRM и аварий | не запускать в production |
| Nginx | `nginx` | публичный 80/443 (TLS, redirect), reverse proxy на loopback API | `systemctl reload nginx` |

`python -m app.cli worker all` запускает четыре цикла в одном процессе — удобно для демо, но не для production (падение одного процесса затрагивает все).

## 2. Ежедневная проверка

```bash
systemctl is-active leadguard-api leadguard-publisher leadguard-delivery \
  leadguard-reconcile leadguard-checks prometheus prometheus-node-exporter \
  prometheus-blackbox-exporter
systemctl is-active leadguard-wal-receive.service leadguard-wal-upload.timer \
  leadguard-basebackup.timer
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
systemctl list-timers leadguard-backup.timer leadguard-wal-upload.timer \
  leadguard-basebackup.timer --no-pager
journalctl -u leadguard-api -u leadguard-delivery --since '-30 min' -p warning --no-pager
```

Ожидается: все юниты `active`, live/ready 200, таймеры запланированы, в журнале
нет повторяющихся ошибок подключения к БД/CRM.

## 3. Метрики

`GET /metrics` защищён токеном (`Authorization: Bearer <METRICS_TOKEN>`) и доступен только loopback. Основные серии:

| Метрика | Смысл | Тревога |
|---|---|---|
| `leadguard_http_requests_total{status}` | HTTP-коды | рост 5xx > 5% за 5 мин |
| `leadguard_http_request_duration_seconds` | latency | деградация p95 |
| `leadguard_ingest_events_total{result}` | принято/дубль/отказ | рост `error`/`conflict` |
| `leadguard_delivery_outcomes_total{outcome}` | исходы доставки | любой `unknown` |
| `leadguard_queue_pending` | размер очереди | > 50 (10 мин) |
| `leadguard_queue_oldest_ready_seconds` | возраст старейшего задания | > 300 с |
| `leadguard_reconciliation_last_run_timestamp` | время сверки | старше 15 мин |
| `leadguard_check_freshness_seconds{check_type}` | свежесть проверок | > 900 с |
| `leadguard_worker_last_heartbeat_timestamp{component}` | heartbeat воркера | старше 3 мин |
| `leadguard_open_incidents{severity}` | открытые инциденты | SEV1 > 0 |

Проверка вручную:

```bash
curl -fsS -H "Authorization: Bearer $METRICS_TOKEN" http://127.0.0.1:8000/metrics \
  | grep -E 'leadguard_(queue|worker|open_incidents|check_freshness|reconciliation)'
```

Правило: **отсутствие сигнала — это «неизвестно», а не «здорово»**. Устаревшая проверка не считается успешной.

## 4. Логи

- JSON в stdout/journald; поля включают `timestamp`, `level`, `logger`, `message`, `request_id`, `component`, `path`, `code`.
- Секреты, токены, пароли, сырые персональные данные не логируются; payload маскируется.
- Поиск по request ID:

```bash
journalctl -u leadguard-api --since '-1 h' --no-pager | grep '<request_id>'
```

- Ошибка 500 всегда содержит `request_id`; сопоставить с логом и действием пользователя.

## 5. Очередь и доставка

Симптом: растёт `leadguard_queue_pending` или `leadguard_queue_oldest_ready_seconds`.

1. Проверить publisher/delivery: `systemctl status`, журнал, heartbeat.
2. Проверить CRM: доступность, 401/429/5xx в `delivery_attempts`, инциденты.
3. Не выполнять массовый retry до понимания причины: при `UNKNOWN` сначала сверка.
4. Если воркер завис — `systemctl restart leadguard-publisher` (lease истечёт, задания вернутся).
5. Если очередь не двигается из-за CRM — зафиксировать инцидент, уведомить владельца, не отключать приём заявок: они сохраняются в outbox.

Проверка состояния через API (нужна сессия с правами):

```bash
curl -fsS -b cookies.txt http://127.0.0.1:8000/api/v1/monitoring/status
```

## 6. Инциденты и восстановление

1. Открыть инцидент в UI: факты, гипотезы, затронутые заявки, попытки, trace.
2. Для 401/403 — проверить токен/права CRM; не писать «токен истёк» без доказательства.
3. Для 429 — учесть `Retry-After`, дождаться backoff, не долбить API.
4. Для 5xx — считать эффект неизвестным, запустить сверку.
5. Для timeout-after-create — **сначала сверка**, повтор только если доказано отсутствие записи.
6. Retry выполнять через UI/API с RBAC и аудитом; вручную в SQL — запрещено.
7. После восстановления — повторная сверка и подтверждение `DELIVERED`.

Подробный порядок: [`docs/runbooks/restore.md`](runbooks/restore.md).

## 7. Проверки и БД

- `leadguard_checks` пишутся приложением. Внешний watchdog (`leadguard-watchdog`, Cloud Function + таймер 5 мин) **развёрнут 2026-12-01** и проверяет публичный `/health/ready`, который возвращает `200` только при живой БД. Отдельная функция `database_external` (прямой SQL-доступ к loopback БД) не делалась: БД остаётся loopback-only, публичная проверка покрывает тот же отказ. См. [`docs/watchdog.md`](watchdog.md).
- Prometheus и exporters слушают только loopback; доступ — через SSH-туннель. Alertmanager не установлен, но `leadguard-alerts.service` опрашивает `127.0.0.1:9090/api/v1/alerts` и отправляет firing/recovery в Telegram. Тексты сообщений — на русском (`docs/evidence/telegram-russian.md`), идентификаторы алертов остаются латиницей. Внешний watchdog за полным отказом VM/сети развёрнут (Cloud Function вне ВМ), его вызовы видны в `/var/log/nginx/leadguard-health.log` по `User-Agent: LeadGuardWatchdog/1.0`.
- Проверка Telegram-алертов: `systemctl status leadguard-alerts`, `journalctl -u leadguard-alerts -n 50`, затем `sudo -u leadguard /opt/leadguard/.venv/bin/python -m app.modules.notifications.telegram --test-message`. Если в журнале `Telegram request failed: ConnectError`, проверить `TELEGRAM_API_IP` в `/etc/leadguard/alerting.env`: на этой VM DNS-адрес `api.telegram.org` недоступен, рабочий edge-адрес закреплён явно.
- `health/ready` проверяет БД; при 503 приложение не должно получать трафик.
- При недоступности БД источник не получает ложный ACK; заявка остаётся у источника.
- После восстановления БД проверить: свежесть проверок, очередь, отсутствие «зависших» lease, сверку.

### Внешний watchdog

```bash
# здоровый и отказный ручные прогоны
yc serverless function invoke --name leadguard-watchdog --data '{}'
yc serverless function invoke --name leadguard-watchdog \
  --data '{"test": true, "target_url": "https://leadguard.kotelnikova-ek.ru/health/does-not-exist"}'
# доказательство тиков таймера
sudo grep LeadGuardWatchdog /var/log/nginx/leadguard-health.log | tail
yc serverless trigger get --name leadguard-watchdog-5m --format json | jq '{name,status,cron:.rule.timer.cron_expression}'
```

Ожидается: ручные прогоны `{"ok": true}` и `{"ok": false, "telegram_ok": true}`,
в журнале — тики каждые 5 минут с `200`. Перевыпуск/передеплой —
`infrastructure/watchdog/deploy.sh`. Подробности — [`docs/watchdog.md`](watchdog.md).

### WAL и PITR

```bash
systemctl status leadguard-wal-receive.service --no-pager | head
systemctl list-timers leadguard-wal-upload.timer leadguard-basebackup.timer --no-pager
journalctl -u leadguard-wal-upload.service -n 20 --no-pager
sudo -u postgres psql -Atc "select slot_name,active,pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(),restart_lsn)) from pg_replication_slots;"
ls -1 /var/lib/leadguard/wal | tail          # *.partial = текущий, не выгружается
ls -1 /var/backups/postgres-base             # последний base backup
# учение PITR в throwaway-кластер на 55432 (живой кластер не трогает)
sudo /usr/local/sbin/leadguard-pitr-rehearsal.sh '2026-12-01 19:45:00+00' \
  "select count(*) from some_table where id = 1"
```

Если `leadguard-wal-receive.service` падает с `Permission denied` на
`/var/lib/leadguard/wal`, проверить права родителя: `/var/lib/leadguard` должен
быть `leadguard:leadguard 0755`, а `wal/` — `postgres:postgres 0700`. Подробности
и результаты учения — [`docs/evidence/pitr.md`](evidence/pitr.md).

## 8. Ротация секретов

| Секрет | Порядок |
|---|---|
| `APP_SECRET_KEY` | ротация инвалидирует сессии; предупредить пользователей, заменить в Lockbox/env, перезапустить API |
| `METRICS_TOKEN` | заменить в env и в конфигурации Prometheus, перезапустить API/агент |
| Секрет источника | кнопка ротации в UI/API; старый секрет перестаёт приниматься; обновить источник |
| Пароль БД | сменить в Lockbox, обновить DSN, перезапустить API и воркеры; проверить readiness |
| S3-ключи | ротация service account, обновить секрет `leadguard-backup-s3` или `leadguard-documents-s3`, перезапустить `leadguard-secrets.service`, проверить загрузку/скачивание |
| `GIGACHAT_AUTH_KEY` | перевыпустить в личном кабинете GigaChat, обновить Lockbox `leadguard-gigachat`, перезапустить `leadguard-secrets.service` и API; ключ должен состоять только из `A-Za-z0-9+/=_-` |
| `TELEGRAM_BOT_TOKEN` | перевыпустить в BotFather, затем `sudo /opt/leadguard/scripts/set_telegram_token.sh` (ввод скрыт, файл обновляется атомарно, сервис перезапускается, уходит тестовое сообщение); старый токен отозвать |

Секреты никогда не печатать в терминал на защите и не прикладывать к тикетам.

## 9. Документы

- Загрузка → `QUARANTINED` → проверка → `ACCEPTED`/`REJECTED`.
- Проверяются размер, MIME, структура и hash; антивирус не заявляется.
- При отсутствии/подмене объекта в storage версия отклоняется.
- Скачивание — только с `documents.read` и в границах компании.
- При сбое S3 — проверить credentials/endpoint, не переключать production на local без решения.

## 10. Демо-лаборатория

`DEMO_LAB_ENABLED` разрешён только в `development/testing/education`. В production приложение отказывается стартовать с включённой лабораторией или эмулятором. Демо-действия не должны выполняться на реальных данных.

## 11. Регламент реагирования

| Событие | Первая реакция | Эскалация |
|---|---|---|
| API down | проверить systemd/Nginx, логи, readiness | владелец, DevOps |
| БД down | не рестартовать «наугад»; проверить независимую проверку | DBA/DevOps |
| Рост 5xx | request_id, логи, последние релизы | разработчик |
| Очередь растёт | publisher/delivery/CRM | DevOps + поддержка |
| SEV1 инцидент | остановить небезопасные retry, собрать факты | владелец + ИБ |
| Утечка секрета | ротация, аудит доступа, уведомление | ИБ |

## 12. Запрещено без согласования

- `terraform apply`, создание платных ресурсов, изменение IAM.
- Массовый retry/UPDATE статусов в БД в обход сервиса.
- Отключение аудита, CSRF, TLS-проверки или включение эмулятора в production.
- Копирование реальных персональных данных в тесты/демо.
- Публикация скриншотов с токенами, cookie, внутренними ID и адресами.
