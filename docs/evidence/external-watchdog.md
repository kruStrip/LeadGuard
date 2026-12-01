# Evidence — внешний watchdog (Cloud Function)

Дата: **2026-12-01**. Назначение: доказать, что внешний наблюдатель за полным
отказом ВМ развёрнут, реально запускается по таймеру и доставляет тревогу.

Связанные документы: [`docs/watchdog.md`](../watchdog.md),
[`docs/operations.md`](../operations.md).

## 1. Созданные ресурсы

| Ресурс | ID | Параметр |
|---|---|---|
| Folders | `b1g1dkpiqk5a1e82n84t` | `leadguard` |
| Service account | `ajellufr8v3jk5kehquv` | `leadguard-watchdog` |
| Lockbox-секрет | `e6qaejjsukq3ref8pruk` | `leadguard-watchdog`, версия `e6qvch5ajvfmej1v66ht` |
| Cloud Function | `d4ehdvhoeocul0keham9` | `leadguard-watchdog` |
| Версия функции | `d4ejmjmgos2do9gohijq` | `python312`, 128 МБ, 30 с (русские сообщения; предыдущая — `d4ee4odgs3s7pqhebqag`) |
| Timer-триггер | `a1s2pj29fsv2h41p6qbg` | `leadguard-watchdog-5m`, cron `0/5 * * * ? *`, `ACTIVE` |

Права SA: `lockbox.payloadViewer` на секрете и `functions.functionInvoker` на
функции. Значения секрета не печатались.

```text
function  leadguard-watchdog  ACTIVE
trigger   leadguard-watchdog-5m  ACTIVE  cron=0/5 * * * ? *
SA        leadguard-watchdog  ajellufr8v3jk5kehquv
```

## 2. Публичный HTTP-вызов закрыт

Неподписанный вызов функции (без IAM-токена) отклоняется:

```text
POST https://functions.yandexcloud.net/d4ehdvhoeocul0keham9
http=403 time=0.369797
{"errorCode":403,"errorMessage":"Forbidden: Not authorized","errorType":"ClientError"}
```

## 3. Здоровый ручной прогон

```text
yc serverless function invoke --name leadguard-watchdog --data '{}'
{"ok": true, "target": "https://leadguard.kotelnikova-ek.ru/health/ready",
 "checked_at": "2026-12-01T19:35:01+00:00"}
```

Повторено на текущей версии `d4ee4odgs3s7pqhebqag` после чистки линтерами:

```text
{"ok": true, "target": "https://leadguard.kotelnikova-ek.ru/health/ready",
 "checked_at": "2026-12-01T19:52:06+00:00"}
```

## 4. Проверка пути отказа + доставка в Telegram

```text
yc serverless function invoke --name leadguard-watchdog \
  --data '{"test": true, "target_url": "https://leadguard.kotelnikova-ek.ru/health/does-not-exist"}'
{"ok": false,
 "target": "https://leadguard.kotelnikova-ek.ru/health/does-not-exist",
 "reason": "HTTP 404 from https://leadguard.kotelnikova-ek.ru/health/does-not-exist",
 "checked_at": "2026-12-01T19:35:14+00:00",
 "telegram_ok": true}
```

Telegram API подтвердил доставку (`ok: true` от `sendMessage`); сообщение
пришло в чат. Повтор на текущей версии `d4ee4odgs3s7pqhebqag`:
`{"ok": false, ..., "checked_at": "2026-12-01T19:52:09+00:00", "telegram_ok": true}`.

## 5. Таймер реально срабатывает (главное доказательство)

`/health/` проксируется Nginx с журналом `/var/log/nginx/leadguard-health.log`.
Watchdog ходит с `User-Agent: LeadGuardWatchdog/1.0`. Тики по расписанию
`0/5 * * * ? *`:

```text
185.206.167.212 - - [01/Dec/2026:19:40:33 +0000] "GET /health/ready HTTP/1.1" 200 145 "-" "LeadGuardWatchdog/1.0"
185.206.167.207 - - [01/Dec/2026:19:45:20 +0000] "GET /health/ready HTTP/1.1" 200 145 "-" "LeadGuardWatchdog/1.0"
```

Два тика подряд (19:40 и 19:45) с `200` — это таймер, а не ручной вызов
(ручные прогоны были в 19:35, до появления журнала). Интервал 5 минут
соответствует cron.

## 6. Ограничения, зафиксированные честно

- `yc serverless function logs` не работает: в folder нет Logging-группы
  `default` (`failed to find LogGroup`). Поэтому доказательство — ответы
  `invoke` и журнал Nginx, а не логи функции.
- Watchdog и ВМ в одном облаке/аккаунте; потеря аккаунта не покрыта.
- Watchdog проверяет публичный контур, а не loopback БД напрямую: при живом
  домене это эквивалентно проверке API+PostgreSQL, т.к. `/health/ready`
  возвращает `200` только при рабочей БД.

## 7. Русский текст сообщений

С версии `d4ejmjmgos2do9gohijq` сообщение об отказе формируется по-русски:
`проверка доступности НЕ ПРОЙДЕНА`, `Причина`, `Время`, `Режим`; причины
`HTTP … от …` и `ответ не в формате JSON` также переведены.

```text
$ yc serverless function invoke --name leadguard-watchdog \
    --data '{"test": true, "target_url": "https://example.invalid/health"}'
{"ok": false,
 "reason": "не удалось разрешить имя хоста ([Errno -2] Name or service not known)",
 "checked_at": "2026-12-01T20:24:47+00:00",
 "telegram_ok": true}
```

Полное доказательство, включая формат `leadguard-alerts`:
[`docs/evidence/telegram-russian.md`](telegram-russian.md).