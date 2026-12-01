# Публичный TLS и production-режим — протокол

**Дата:** 2026-12-01 (Europe/Moscow)
**Домен:** `leadguard.kotelnikova-ek.ru`
**Публичный IP:** `84.201.175.109`
**ВМ:** `leadguard-app-a` (Yandex Cloud, Ubuntu 24.04, локальный PostgreSQL 16)

## 1. DNS

A-запись добавлена владельцем в Beget. Авторитативные NS Beget и публичные
резолверы возвращают `84.201.175.109` (rcode `NOERROR`).

```text
$ getent hosts leadguard.kotelnikova-ek.ru
84.201.175.109  leadguard.kotelnikova-ek.ru
```

## 2. Сертификат

Certbot 2.9.0, HTTP-01 через webroot `/var/www/certbot`, без email
(`--register-unsafely-without-email`).

```text
$ echo | openssl s_client -connect leadguard.kotelnikova-ek.ru:443 \
    -servername leadguard.kotelnikova-ek.ru 2>/dev/null \
  | openssl x509 -noout -issuer -subject -dates -serial
issuer=C = US, O = Let's Encrypt, CN = YE1
subject=CN = leadguard.kotelnikova-ek.ru
notBefore=Dec  1 18:07:29 2026 GMT
notAfter=Mar  1 18:07:28 2027 GMT
serial=05940126F232E48C7FED4FFB131C93E8BE4C
```

Продление — `certbot.timer`; проверка — `certbot renew --dry-run`.

```text
$ systemctl is-enabled certbot.timer
enabled
$ systemctl list-timers certbot.timer --all
NEXT                        LEFT LAST PASSED UNIT          ACTIVATES
Wed 2026-12-02 03:47:25 UTC   8h -         - certbot.timer certbot.service

$ sudo certbot renew --dry-run
Certificate not due for renewal, but simulating renewal for dry run
Congratulations, all simulated renewals succeeded:
  /etc/letsencrypt/live/leadguard.kotelnikova-ek.ru/fullchain.pem (success)
no renewal failures
```

Dry-run прошёл 2026-12-01 19:19:38 UTC; фактического продления не
потребовалось (сертификат действует до 2027-03-01).

## 3. Nginx

Финальный конфиг `infrastructure/nginx/leadguard.conf`:

- `0.0.0.0:80` / `[::]:80` — только ACME challenge и redirect `301` на HTTPS;
- `0.0.0.0:443` / `[::]:443` — TLS 1.2/1.3, HSTS и security headers;
- `/metrics` публично возвращает `404`;
- приложение по-прежнему слушает `127.0.0.1:8000`, PostgreSQL — `127.0.0.1:5432`.

```text
$ sudo ss -ltnp | grep -E ':(80|443) '
LISTEN 0 511 0.0.0.0:80   0.0.0.0:* users:(("nginx",...))
LISTEN 0 511 0.0.0.0:443  0.0.0.0:* users:(("nginx",...))
LISTEN 0 511 [::]:80      [::]:*    users:(("nginx",...))
LISTEN 0 511 [::]:443     [::]:*    users:(("nginx",...))
```

## 4. Public smoke

```text
$ scripts/public_smoke.sh
public smoke test for leadguard.kotelnikova-ek.ru
PASS  https health/live (200)
PASS  http redirects to https (https://leadguard.kotelnikova-ek.ru/health/live)
PASS  header strict-transport-security
PASS  header x-content-type-options
PASS  header x-frame-options
PASS  header content-security-policy
PASS  https /metrics is hidden (404)
PASS  certificate CN matches leadguard.kotelnikova-ek.ru
PASS  certificate chain verifies
PASS  TLS tls1_2 accepted
PASS  TLS tls1_3 accepted
PASS  TLS 1.1 refused

PUBLIC SMOKE TEST PASSED
```

## 5. Приложение и production-режим

`/etc/leadguard/leadguard.env` переключён на:

```text
APP_ENV=production
APP_COOKIE_SECURE=true
APP_BASE_URL=https://leadguard.kotelnikova-ek.ru
```

`Settings.validate_runtime()` не нашёл небезопасных значений: секрет приложения
длиной 64 символа, `APP_ENABLE_DOCS=false`, демо-лаборатория и CRM-эмулятор
выключены, `METRICS_TOKEN` не dev-значение.

Проверка входа демо-пользователем `owner` через публичный HTTPS:

```text
GET  /app/login  -> 200
POST /app/login  -> 303 (Secure-cookie выставлена)
GET  /app        -> 200, title «Обзор · LeadGuard»
```

Health-эндпоинты: `/health/live` и `/health/ready` — `200`.

## 6. Ограничения

- Публичный веб — осознанное отклонение от буквального N01; данные и
  операционный контур остаются на loopback.
- TLS БД не настраивался: PostgreSQL не покидает хост.
- Cloud Function / Monium и DataLens по-прежнему не развёрнуты.