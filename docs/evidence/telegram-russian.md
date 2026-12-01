# Evidence — русские сообщения Telegram

Дата: **2026-12-01**. Назначение: доказать, что уведомления `leadguard-alerts`
и внешнего watchdog приходят в Telegram на русском языке, а не только их
подписи в документации.

Связанные документы: [`docs/watchdog.md`](../watchdog.md),
[`docs/operations.md`](../operations.md),
[`docs/evidence/external-watchdog.md`](external-watchdog.md).

## 1. Что переведено

| Место | Было | Стало |
|---|---|---|
| Заголовок срабатывания | `🔥 LeadGuard: FIRING` | `🔥 LeadGuard: АЛЕРТ СРАБОТАЛ` |
| Поля алерта | `Alert / Severity / Since` | `Алерт / Важность / Активен с` |
| Аннотации | `Summary / Description` | `Кратко / Описание` |
| Заголовок восстановления | `✅ LeadGuard: RECOVERED` | `✅ LeadGuard: ВОССТАНОВЛЕНО` |
| Поле восстановления | `Was firing since` | `Был активен с` |
| Важность | `critical / warning` | `критично / предупреждение` |
| Watchdog, отказ | `health check FAILED`, `Reason`, `Time`, `Mode` | `проверка доступности НЕ ПРОЙДЕНА`, `Причина`, `Время`, `Режим` |
| Watchdog, причина | `HTTP 404 from …`, `non-JSON body` | `HTTP 404 от …`, `ответ не в формате JSON` |

Идентификаторы алертов (`LeadGuardApiDown`, `LeadGuardOpenSev1Incident` и
другие) и имена метрик **не переводятся**: это стабильные технические ключи,
по которым ищут в правилах, логах и runbook. Переведены только заголовки,
подписи полей и все `summary`/`description` в
[`monitoring/alerts/leadguard.rules.yml`](../../monitoring/alerts/leadguard.rules.yml).

Коммиты: `ce39a6c` (форматирование и правила), `325d993` (сетевые причины
watchdog). Тесты: `tests/unit/test_telegram_alerts.py` — 15 passed; `ruff` и
`mypy backend` — без замечаний.

## 2. Правила загружены в Prometheus

```text
$ sudo promtool check rules /tmp/leadguard.rules.yml
SUCCESS: 12 rules found

$ curl -fsS http://127.0.0.1:9090/api/v1/rules
[('LeadGuardApiDown', 'API LeadGuard недоступен для сбора метрик'),
 ('LeadGuardReadinessFailing', 'Проверка готовности LeadGuard не проходит'),
 ('LeadGuardDatabaseMetricFailed', 'Мониторинг не может опросить PostgreSQL')]
```

## 3. Watchdog: реальный отказ и доставка

Версия функции после перевода: `d4ejmjmgos2do9gohijq` (function
`d4ehdvhoeocul0keham9`, триггер `a1s2pj29fsv2h41p6qbg` — `ACTIVE`).

```text
$ yc serverless function invoke --name leadguard-watchdog \
    --data '{"test": true, "target_url": "https://example.invalid/health"}'
{"ok": false,
 "target": "https://example.invalid/health",
 "reason": "не удалось разрешить имя хоста ([Errno -2] Name or service not known)",
 "checked_at": "2026-12-01T20:24:47+00:00",
 "telegram_ok": true}
```

`telegram_ok: true` — Telegram Bot API подтвердил `sendMessage`; сообщение
пришло в чат. Технический текст в скобках оставлен для диагностики, но
пользовательская формулировка причины — русская.

## 4. Нотификатор: фактическая отправка нового формата

Сообщение собрано теми же функциями, которые использует
`leadguard-alerts.service`, и отправлено через боевой бот с боевыми
credentials (значения не печатались):

```text
sent 414 chars
```

Сервис после релиза активен и продолжает опрос Prometheus:

```text
$ systemctl is-active leadguard-alerts
active
$ journalctl -u leadguard-alerts -n 2 --no-pager
... checked 1 alerts, sent 0 messages
```

Сообщение содержало русские заголовки срабатывания и восстановления, поля
`Алерт`, `Важность`, `Активен с`, `Кратко`, `Описание` и русские аннотации
правил. Дополнительно в чат пришло реальное recovery-уведомление после
перезапуска нотификатора.

## 5. Ограничения

- Сообщения отправлены в тот же чат, что и раньше; новых получателей и
  секретов не добавлялось.
- Watchdog по-прежнему может показать английский текст исключения в скобках
  (`[Errno -2] Name or service not known`): это системная строка Python.
  Постоянная часть сообщения и причина переведены.
- Скриншот чата в репозиторий не добавляется, чтобы не публиковать личные
  данные; доказательство — ответы API, журнал сервиса и код форматтеров.