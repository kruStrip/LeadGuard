# LeadGuard — модель данных

**СУБД:** PostgreSQL 15+ (проверка на 17).
**ID:** UUID (`gen_random_uuid()` / Python `uuid4`), время — `timestamptz` в UTC.
**Принцип:** `company_id` — обязательная граница tenant; для дочерних сущностей используются составные FK `(company_id, <parent_id>)`.

## 1. ERD

```mermaid
erDiagram
  companies ||--o{ memberships : has
  users ||--o{ memberships : joins
  roles ||--o{ memberships : grants
  companies ||--o{ sources : owns
  sources ||--o{ integrations : feeds
  companies ||--o{ integrations : owns
  integrations ||--o{ leads : receives
  companies ||--o{ leads : owns
  leads ||--o{ outbox : schedules
  leads ||--o{ delivery_attempts : attempts
  leads ||--o{ events : traces
  leads }o--o{ incidents : affected
  incidents ||--o{ diagnostics : explains
  companies ||--o{ checks : scopes
  companies ||--o{ documents : owns
  companies ||--o{ notifications : receives
  users ||--o{ sessions : authenticates
  companies ||--o{ audit_logs : scopes
  companies ||--o{ agent_runs : uses

  companies {
    uuid id PK
    text name
    text status
    numeric cpl_rub
    timestamptz created_at
  }

  users {
    uuid id PK
    text login UK
    text email
    text password_hash
    text status
    timestamptz created_at
  }

  roles {
    smallint id PK
    text code UK
    text name
  }

  memberships {
    uuid company_id PK, FK
    uuid user_id PK, FK
    smallint role_id FK
    timestamptz created_at
  }

  sources {
    uuid id PK "UNIQUE (company_id, id)"
    uuid company_id FK
    text name
    text type
    text status
    text secret_ref
    timestamptz last_seen_at
    jsonb config
  }

  integrations {
    uuid id PK "UNIQUE (company_id, id)"
    uuid company_id FK
    uuid source_id FK
    text crm_type
    text secret_ref
    jsonb mapping
    jsonb config
    text status
  }

  leads {
    uuid id PK
    uuid company_id FK
    uuid integration_id FK
    text source_event_id "UNIQUE (company_id, integration_id, source_event_id)"
    uuid trace_id UK
    jsonb payload
    text payload_hash
    text status
    text crm_id
    timestamptz received_at
    timestamptz delivered_at
  }

  outbox {
    uuid id PK
    uuid company_id FK
    uuid lead_id FK
    text event_key UK
    text status
    int attempts
    timestamptz next_attempt_at
    timestamptz lease_until
    timestamptz published_at
  }

  delivery_attempts {
    uuid id PK
    uuid company_id FK
    uuid lead_id FK
    int attempt_no "UNIQUE (lead_id, attempt_no)"
    timestamptz started_at
    timestamptz ended_at
    int http_code
    text outcome
    text error_code
    jsonb safe_response
  }

  events {
    uuid id PK
    uuid company_id FK
    uuid lead_id FK
    uuid trace_id
    text event_type
    text component
    timestamptz observed_at
    int duration_ms
    text result
    text error_code
    jsonb safe_details
  }

  checks {
    uuid id PK
    uuid company_id FK
    uuid integration_id FK
    text check_type
    text source
    timestamptz checked_at
    timestamptz expires_at
    text status
    jsonb evidence
    int duration_ms
  }

  incidents {
    uuid id PK
    uuid company_id FK
    uuid integration_id FK
    text fingerprint
    text status
    text severity
    text title
    text category
    timestamptz opened_at
    timestamptz closed_at
    uuid assignee_id
    int occurrence_count
    timestamptz last_seen_at
  }

  incident_leads {
    uuid company_id PK, FK
    uuid incident_id PK, FK
    uuid lead_id PK, FK
    timestamptz added_at
  }

  diagnostics {
    uuid id PK
    uuid company_id FK
    uuid incident_id FK
    uuid lead_id FK
    text rule_version
    text category
    text confidence
    jsonb facts
    jsonb hypotheses
    jsonb unknowns
    jsonb recommendations
    jsonb evidence_refs
    timestamptz created_at
  }

  documents {
    uuid id PK
    uuid company_id FK
    text object_key
    text version_id "UNIQUE (object_key, version_id)"
    text original_name
    text content_type
    bigint size_bytes
    text sha256
    text status
    uuid uploaded_by
    timestamptz created_at
  }

  notifications {
    uuid id PK
    uuid company_id FK
    uuid incident_id FK
    uuid user_id FK
    text channel
    text dedupe_key UK
    text status
    text title
    text body
    timestamptz created_at
    timestamptz read_at
  }

  audit_logs {
    uuid id PK
    uuid company_id
    uuid actor_id
    text actor_type
    text action
    text target_type
    uuid target_id
    text result
    timestamptz occurred_at
    jsonb safe_details
    inet ip
  }

  sessions {
    uuid id PK
    uuid user_id FK
    text token_hash UK
    text csrf_token
    timestamptz created_at
    timestamptz expires_at
    timestamptz revoked_at
    inet ip
    text user_agent
  }

  agent_runs {
    uuid id PK
    uuid company_id FK
    uuid user_id FK
    text agent_code
    text question
    text answer
    text status
    text model
    int latency_ms
    jsonb tool_calls
    timestamptz created_at
  }
```

## 2. Ограничения и индексы

| Таблица | Ограничения / индексы |
|---|---|
| `leads` | UQ `(company_id, integration_id, source_event_id)`; UQ `trace_id`; индекс `(company_id, received_at DESC, id)`; `(company_id, status)`; `(crm_id)`; CHECK status |
| `outbox` | UQ `event_key`; индекс `(status, next_attempt_at)`; `(lease_until)`; CHECK status |
| `delivery_attempts` | UQ `(lead_id, attempt_no)`; индекс `(company_id, started_at)` |
| `events` | индекс `(company_id, lead_id, observed_at)`; `(trace_id)` |
| `incidents` | UQ `(company_id, fingerprint)`; CHECK status/severity; индекс `(company_id, status, opened_at)` |
| `checks` | индекс `(check_type, checked_at DESC)`; `(company_id, integration_id, checked_at)` |
| `audit_logs` | индекс `(company_id, occurred_at DESC)`; `(actor_id)` |
| `source_events` (журнал источника) | UQ `(source_id, event_id)` — используется для сверки журнала источника |

Для всех дочерних таблиц — составные FK `(company_id, parent_id)` на UNIQUE-ключи родителя, чтобы исключить межклиентские связи на уровне БД. Дополнительно RLS не используется как замена авторизации; при включении требуется тест контекста соединений.

## 3. Статусы

- `leads.status`: RECEIVED, QUEUED, PROCESSING, ACCEPTED_BY_CRM, VERIFYING, DELIVERED, RETRY_SCHEDULED, FAILED, UNKNOWN, MANUAL_REVIEW.
- `outbox.status`: PENDING, PUBLISHED, DONE, DEAD.
- `attempts.outcome`: succeeded, http_error, timeout_before_create, timeout_after_create, network_error, invalid_response, rate_limited, skipped.
- `incidents.status`: OPEN, INVESTIGATING, MITIGATED, RESOLVED, CLOSED.
- `incidents.severity`: SEV1..SEV4.
- `documents.status`: QUARANTINED, ACCEPTED, REJECTED.
- `checks.status`: OK, DEGRADED, FAIL, UNKNOWN.

## 4. Жизненный цикл заявки

Подробно — `docs/architecture.md` §6. Инварианты:
1. `RECEIVED` создаётся только вместе с outbox в одной транзакции.
2. `DELIVERED` невозможен без записи сверки (confirmed).
3. `UNKNOWN` не переходит в `RETRY_SCHEDULED` без доказанной безопасности.
4. Повторная обработка сообщения идемпотентна по `(lead_id)` и `(attempt_no)`.
5. Позднее удаление сделки в CRM фиксируется новым результатом сверки/инцидентом, не стирает историю.

## 5. Хранение

- Payload заявки хранится в `jsonb`; в события и логи попадают только безопасные поля/маскированные значения.
- Срок хранения логов/событий — 30 дней (настраивается), документы — по политике retention, audit — 180 дней (учебные значения, не SLA).
- Секреты: в БД только `secret_ref`. Резолвер: env (dev) / Lockbox (cloud, PLANNED).

## 6. Миграции и seed

- Alembic, forward-only в учебном контуре; разрушительные миграции не автоматизируются.
- `python -m app.cli seed` создаёт 3 компании, 5 источников, 1 000 синтетических заявок, аварийные сценарии и инциденты. Повторный запуск идемпотентен по фиксированным UUID.
- Проверочные SQL — `scripts/checks.sql`.
