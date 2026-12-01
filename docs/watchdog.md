# LeadGuard — внешний watchdog (Yandex Cloud Functions)

Внешний наблюдатель проверяет публичный контур **независимо от ВМ**: он живёт в
Yandex Cloud Functions и запускается таймером каждые 5 минут. Если ВМ, сеть,
API или PostgreSQL недоступны целиком, локальный `leadguard-alerts` на самой ВМ
уже не может отправить уведомление — эту дыру закрывает watchdog.

Реализация: [`infrastructure/watchdog/handler.py`](../infrastructure/watchdog/handler.py),
развёртывание — [`infrastructure/watchdog/deploy.sh`](../infrastructure/watchdog/deploy.sh).

## 1. Что и как проверяется

- Цель: `https://leadguard.kotelnikova-ek.ru/health/ready` — endpoint отдаёт
  `200` только если приложение готово **и** достучалось до PostgreSQL.
- Проверка считается успешной, только если `HTTP 200`, тело — JSON,
  `ok == true`, `status == "ready"` и `database.ok == true`. Иначе — инцидент.
- При сбое watchdog отправляет сообщение в Telegram (тот же канал, что и
  `leadguard-alerts`), с URL, причиной и временем. Текст сообщения русский
  (см. [`docs/evidence/telegram-russian.md`](evidence/telegram-russian.md));
  идентификаторы и технические детали ошибок остаются латиницей. Если отправка
  не удалась, функция завершается ошибкой, чтобы сбой доставки был виден в
  метриках вызовов.
- Только стандартная библиотека Python: пакет — один файл, зависимостей нет.

## 2. Секреты и права

| Объект | Назначение | Значение |
|---|---|---|
| Lockbox-секрет `leadguard-watchdog` | токен бота и чат | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_API_IP` |
| Service account `leadguard-watchdog` | чтение секрета + вызов функции | `lockbox.payloadViewer` на секрете, `functions.functionInvoker` на функции |

Значения секрета **никогда** не печатаются: они заводятся из
`/etc/leadguard/alerting.env` на ВМ через stdin и живут только в Lockbox.
Функция получает их как переменные окружения из Lockbox при каждом вызове.

Публичный HTTP-вызов функции (`https://functions.yandexcloud.net/<id>`)
без IAM-токена возвращает `403 Forbidden: Not authorized` — это ожидаемо и
проверяется в evidence.

## 3. Развёртывание

### 3.1. Предпосылки (один раз)

```bash
# service account
yc iam service-account create --name leadguard-watchdog

# секрет: значения берутся из /etc/leadguard/alerting.env и не печатаются
sudo bash -c 'set -a; . /etc/leadguard/alerting.env; set +a
  jq -n --arg t "$TELEGRAM_BOT_TOKEN" --arg c "$TELEGRAM_CHAT_ID" --arg ip "$TELEGRAM_API_IP" \
    "{entries:[{key:\"TELEGRAM_BOT_TOKEN\",text_value:\$t},
               {key:\"TELEGRAM_CHAT_ID\",text_value:\$c},
               {key:\"TELEGRAM_API_IP\",text_value:\$ip}]}" \
  | yc lockbox secret create --name leadguard-watchdog --payload @-'

SA_ID="$(yc iam service-account get --name leadguard-watchdog --format json | jq -r .id)"
yc lockbox secret add-access-binding --name leadguard-watchdog \
  --role lockbox.payloadViewer --subject "serviceAccount:$SA_ID"
```

Право `functions.functionInvoker` на функцию выдаёт сам `deploy.sh` (шаг 3).

### 3.2. Развёртывание и обновление

Дальше развёртывание идемпотентно:

```bash
cd infrastructure/watchdog
./deploy.sh
```

Скрипт:

1. создаёт функцию `leadguard-watchdog`, если её нет;
2. публикует новую версию из `handler.py` (runtime `python312`, 128 МБ, 30 с);
3. выдаёт SA право `functions.functionInvoker`, если его нет;
4. создаёт таймер-триггер `leadguard-watchdog-5m` (`0/5 * * * ? *`), если его нет;
5. печатает id версии и статус триггера.

Переменные окружения скрипта: `TARGET_URL`, `WATCHDOG_ENVIRONMENT`,
`FUNCTION_NAME`, `TRIGGER_NAME`, `SERVICE_ACCOUNT_NAME`, `SECRET_NAME`.

## 4. Ручная проверка

```bash
# здоровый контур (ожидается {"ok": true, ...})
yc serverless function invoke --name leadguard-watchdog --data '{}'

# проверка пути отказа: заведомо битый URL, ожидается {"ok": false, ..., "telegram_ok": true}
yc serverless function invoke --name leadguard-watchdog \
  --data '{"test": true, "target_url": "https://leadguard.kotelnikova-ek.ru/health/does-not-exist"}'
```

`{"test": true, "target_url": ...}` подменяет цель только для ручного прогона;
таймер всегда проверяет `TARGET_URL`.

## 5. Доказательство работы таймера

`/health/` в Nginx пишет отдельный журнал `/var/log/nginx/leadguard-health.log`.
Watchdog ходит с User-Agent `LeadGuardWatchdog/1.0`, поэтому его вызовы видны
по расписанию:

```bash
sudo grep LeadGuardWatchdog /var/log/nginx/leadguard-health.log
```

Фактические тики (2026-12-01): `19:40:33` и `19:45:20` UTC, оба `200` — значит
таймер реально срабатывает каждые 5 минут, а не только ручной вызов.

## 6. Ограничения

- Watchdog проверяет **публичный** контур. Пока публичный TLS/домен работает,
  это доказывает доступность API и БД. Если домен/сертификат сломается,
  сработает та же тревога (это корректно: для пользователя стенд недоступен).
- Секрет и функция находятся в том же облаке и платёжном аккаунте, что и ВМ:
  полная потеря аккаунта не покрывается (второй провайдер не настраивался —
  бюджет).
- Логи функции в `yc serverless function logs` недоступны: в folder нет
  Logging-группы по умолчанию. Доказательство строится на ответах `invoke` и
  журнале Nginx `/health/`, а не на логах функции.