# LeadGuard — API

Base URL локально: `http://127.0.0.1:8080`. JSON API версии v1. Интерактивная схема доступна только при `APP_ENABLE_DOCS=true`: `/docs`, `/openapi.json` (в production выключена).

## 1. Аутентификация

### Вход

```http
POST /api/v1/auth/login
Content-Type: application/json

{"login": "admin", "password": "LeadGuard-demo-2026!"}
```

Ответ `200`:

```json
{
  "ok": true,
  "user": {
    "id": "…",
    "login": "admin",
    "full_name": "Администратор платформы",
    "platform_admin": true,
    "company": {"id": "…", "name": "ООО «Северный Ветер»"},
    "role": "owner",
    "permissions": ["leads.read", "…"],
    "can_view_payload": true,
    "csrf_token": "…",
    "accesses": [{"company_id": "…", "company_name": "…", "role": "owner"}],
    "env": "development",
    "demo_enabled": true
  }
}
```

Устанавливается HttpOnly cookie сессии `lg_session`. Для **мутаций** нужен заголовок `X-CSRF-Token` со значением `user.csrf_token`.

Ошибки: `401 authentication_required`, `403 csrf_failed`, `429` при переборе, `400` при неверных данных.

### Прочие auth-методы

| Метод | Путь | Право | Назначение |
|---|---|---|---|
| GET | `/api/v1/auth/me` | — | текущий пользователь или `{"authenticated": false}` |
| POST | `/api/v1/auth/logout` | сессия + CSRF | отзыв сессии |
| POST | `/api/v1/auth/switch-company` | сессия + CSRF | смена компании (проверка членства) |
| GET | `/api/v1/auth/companies` | сессия | доступные компании |
| GET | `/api/v1/auth/memberships` | сессия + CSRF | участники компании |
| GET | `/api/v1/auth/company` | сессия + CSRF | карточка компании |
| POST | `/api/v1/auth/memberships/{user_id}/role` | `members.write` | смена роли; нельзя снять последнего owner |

## 2. Формат ошибок

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Некорректные входные данные",
    "details": {"fields": [{"loc": ["body", "name"], "msg": "Field required"}]}
  },
  "request_id": "…"
}
```

Коды: `authentication_required`, `forbidden`, `csrf_failed`, `not_found`, `validation_failed`, `precondition_failed`, `rate_limited`, `conflict`, `internal_error`. `request_id` помогает найти запись в логах. Секреты и stack trace в ответ не попадают.

## 3. Приём заявок (подпись источника)

```http
POST /api/v1/ingest/{source_id}
X-LeadGuard-Timestamp: 1764590000
X-LeadGuard-Signature: sha256=<hex>
Content-Type: application/json

{
  "source_event_id": "evt-2026-0001",
  "occurred_at": "2026-12-01T12:00:00+03:00",
  "payload": {"name": "Иван", "phone": "+79990000000", "email": "ivan@example.invalid", "comment": "Тест"}
}
```

Подпись:

```text
message   = <timestamp as unix seconds> + "\n" + <raw body bytes>
signature = hex(HMAC-SHA256(source_secret, message))
```

Метка времени обязана быть в окне `INGEST_CLOCK_SKEW_SECONDS` (по умолчанию 300 с). Тело ≤ `INGEST_MAX_BODY_BYTES` (64 KiB). Payload — только скалярные значения, должен содержать `name`, `phone`, `email` или `comment`.

Ответы:

| Код | `outcome` | Значение |
|---|---|---|
| 201 | `accepted` | `leads` + `outbox` зафиксированы; ACK после commit |
| 200 | `duplicate` | тот же `source_event_id` и тот же payload; существующая заявка |
| 409 | `conflict` | тот же `source_event_id`, другой payload; данные не перезаписаны |
| 401 | — | неверная подпись/просроченная метка/источник отключён |
| 422 | — | неверный JSON/поля |
| 429 | — | превышен лимит источника |

Пример ответа:

```json
{"outcome": "accepted", "lead_id": "…", "trace_id": "…", "status": "RECEIVED"}
```

## 4. Заявки

| Метод | Путь | Право | Описание |
|---|---|---|---|
| GET | `/api/v1/leads` | `leads.read` / `leads.metadata` | список, фильтры, поиск, пагинация |
| GET | `/api/v1/leads/export.csv` | `reports.write` | CSV до 2000 строк, аудит |
| GET | `/api/v1/leads/{lead_id}` | чтение | карточка, timeline, attempts, incidents |
| POST | `/api/v1/leads/{lead_id}/verify` | `leads.verify` | сверка с CRM; аудит |
| POST | `/api/v1/leads/{lead_id}/retry` | `leads.retry` | безопасный повтор; по умолчанию `verify_first=true` |
| GET | `/api/v1/leads/{lead_id}/events` | `leads.read` | хронология |

Параметры списка: `status`, `source_id`, `integration_id`, `search`, `date_from`, `date_to` (ISO 8601), `limit` 1–100, `offset` ≥0. Сортировка устойчивая: `received_at DESC, id DESC`.

`POST /retry`:

```json
{"verify_first": true}
```

При неопределённом исходе сначала выполняется сверка; слепой повтор запрещён. Ответ содержит `outcome` и актуальный `lead_status`; блокировка — `422 precondition_failed` с записью `lead.retry_blocked` в аудит.

## 5. Источники и интеграции

| Метод | Путь | Право |
|---|---|---|
| GET | `/api/v1/sources` | `sources.read` |
| POST | `/api/v1/sources` | `sources.write` |
| POST | `/api/v1/sources/{source_id}/rotate-secret` | `sources.write` |
| POST | `/api/v1/sources/{source_id}/test` | `sources.write` |
| GET | `/api/v1/integrations` | `integrations.read` |
| POST | `/api/v1/integrations` | `integrations.write` |
| POST | `/api/v1/integrations/{integration_id}/test` | `integrations.write` |

Секрет источника создаётся/ротируется сервером; API не возвращает его в списках. Для локального симулятора: `python -m app.cli source-secret <source-id>` (dev-only).

Тело создания источника:

```json
{"name": "Сайт: форма", "type": "web_form", "config": {}}
```

Тело интеграции:

```json
{
  "source_id": "…",
  "name": "Сайт → CRM",
  "crm_type": "emulator",
  "mapping": {"name": "name", "phone": "phone"},
  "config": {}
}
```

### amoCRM: внешняя интеграция и долгоживущий токен

`crm_type="amocrm"` реализован и проверен на реальном аккаунте (не эмулятор). Требования к интеграции:

- `config.base_url` — `https://<subdomain>.amocrm.ru` без пути и query; иначе `crm_insecure_url`/`crm_invalid_url`. Если не задан, берётся `CRM_AMOCRM_BASE_URL`.
- Токен — долгоживущий токен внешней интеграции: сначала `integration.secret_ref` через secret store, иначе `CRM_AMOCRM_ACCESS_TOKEN`. API, аудит и логи токен не возвращают.
- `config.pipeline_id` и `config.status_id` — необязательные положительные целые; при отсутствии берутся из `CRM_AMOCRM_PIPELINE_ID`/`CRM_AMOCRM_STATUS_ID`.
- `mapping` — целевое каноническое поле → ключ payload: `{"name": "name", "amount": "amount", "comment": "comment", "phone": "phone", "email": "email"}`. Без `mapping` используются одноимённые поля.

Доставка: `POST /api/v4/leads` с маркером `[LG<trace_id>]` в названии, затем note `POST /api/v4/leads/{id}/notes` (телефон, email, комментарий, источник) и проверка `GET /api/v4/leads/{id}` вместе с notes. Неопределённый исход разрешается поиском `GET /api/v4/leads?query=LG<trace_id>`, а не слепым повтором. `POST /api/v1/integrations/{integration_id}/test` вызывает `GET /api/v4/account` и возвращает `verified`/HTTP-код без секретов.

Проверено 2026-12-01 на аккаунте `meowk` (ID 32177746): синтетическая заявка создана, note и поля сверены, `accepted:verified`, HTTP 200. Детали — `docs/evidence/acceptance-run.md` §10. Ограничение: контракт покрывает только используемые ресурсы API (leads/notes/account), а не весь amoCRM API.

## 6. Инциденты

| Метод | Путь | Право |
|---|---|---|
| GET | `/api/v1/incidents` | `incidents.read` |
| GET | `/api/v1/incidents/{id}` | `incidents.read` |
| GET | `/api/v1/incidents/{id}/diagnostics` | `incidents.read` |
| POST | `/api/v1/incidents/{id}/actions` | `incidents.write` / `incidents.retry` |

Действия:

```json
{"action": "status", "status": "INVESTIGATING", "note": "проверяю токен"}
{"action": "retry_affected", "max_leads": 10, "note": "после сверки"}
```

Статусы: `OPEN`, `INVESTIGATING`, `MITIGATED`, `RESOLVED`, `CLOSED`. `retry_affected` ограничен и выполняется только при праве `incidents.retry`.

## 7. Мониторинг и аналитика

| Метод | Путь | Право |
|---|---|---|
| GET | `/api/v1/monitoring/status` | `monitoring.read` |
| POST | `/api/v1/monitoring/run` | `monitoring.read`/admin |
| GET | `/api/v1/monitoring/history` | `monitoring.read` |
| GET | `/api/v1/analytics/summary` | `analytics.read` / `reports.read` |
| GET | `/api/v1/analytics/series` | `analytics.read` |
| GET | `/api/v1/analytics/quality` | `analytics.read` |
| GET | `/api/v1/analytics/security` | `analytics.read` |

Аналитика tenant-scoped; при нулевом знаменателе возвращается `null`/явное «нет данных», а не выдуманный процент.

## 8. Документы

| Метод | Путь | Право |
|---|---|---|
| GET | `/api/v1/documents` | `documents.read` |
| POST | `/api/v1/documents` | `documents.write` (multipart) |
| POST | `/api/v1/documents/{id}/scan` | `documents.write` |
| POST | `/api/v1/documents/{id}/reject` | `documents.write` |
| GET | `/api/v1/documents/{id}/download` | `documents.read` |
| DELETE | `/api/v1/documents/{id}` | `documents.delete` |

Загрузка: поле `file`, опционально `title`. Файл проходит `QUARANTINED → ACCEPTED/REJECTED`; при скачивании проверяется hash и права. Антивирус не заявляется.

Удаление документа — жёсткое: сначала удаляется объект в хранилище (при ошибке хранилища запрос завершается `5xx`, строка БД не трогается), затем строка `documents`, затем пишется аудит `document.deleted`. Право `documents.delete` есть только у роли `owner`; удаление tenant-scoped. В веб-интерфейсе — кнопка удаления с подтверждением (`POST /app/documents/{id}/delete`).

## 9. AI-агенты

| Метод | Путь | Право |
|---|---|---|
| GET | `/api/v1/agents` | `ai.use` |
| POST | `/api/v1/agents/ask` | `ai.use` |
| GET | `/api/v1/agents/history` | `ai.use` |

```json
{
  "agent": "quality_controller",
  "question": "Сколько заявок не подтверждено за 7 дней?",
  "incident_id": null,
  "lead_id": null,
  "trace_id": null
}
```

Агент возвращает проверенные факты и источники; не меняет статусы и не выполняет критических действий. Запуск и отказ аудируются.

## 10. Демо, аудит, уведомления, админка

| Метод | Путь | Право |
|---|---|---|
| GET | `/api/v1/demo/scenarios` | `demo.write` (только не-production) |
| POST | `/api/v1/demo/generate` | `demo.write` |
| POST | `/api/v1/demo/fault` | `demo.write` |
| POST | `/api/v1/demo/reset` | `demo.write` |
| GET | `/api/v1/demo/state` | `demo.write` |
| GET | `/api/v1/audit` | `audit.read` |
| GET | `/api/v1/notifications` | сессия |
| POST | `/api/v1/notifications/{id}/read` | сессия |
| GET | `/api/v1/admin/overview` | `platform.admin` |

В production демо-эндпоинты недоступны; UI-лаборатория отключена.

## 11. Служебные

| Метод | Путь | Доступ |
|---|---|---|
| GET | `/health/live` | без auth, без схемы |
| GET | `/health/ready` | без auth; 503 при недоступной БД |
| GET | `/metrics` | токен/loopback |
| GET | `/` | redirect `/app` |

`/health/ready` возвращает версию, окружение и статус БД; не раскрывает DSN.

## 12. Веб-интерфейс

Server-rendered `/app`:

`/login`, `/`, `/leads`, `/leads/{id}`, `/sources`, `/integrations`, `/incidents`, `/incidents/{id}`, `/monitoring`, `/analytics`, `/documents`, `/agents`, `/org`, `/audit`, `/admin`, `/demo`, `/notifications`.

Формы защищены CSRF-полем `csrf_token`; cookie входа `lg_login_csrf`, сессия `lg_session`. Все мутации возвращают `303` на страницу с flash-сообщением; ошибки валидации — `422` с русским текстом.
