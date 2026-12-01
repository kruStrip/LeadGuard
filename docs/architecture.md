# LeadGuard — архитектура

**Версия:** 1.0
**Статус:** архитектура реализована; учебный контур развёрнут в Yandex Cloud 2026-12-01 (одна VM, локальный PostgreSQL). Неразвёрнутые элементы отмечены `PLANNED` и не считаются подтверждёнными.

## 1. C4 — контекст (Level 1)

```mermaid
flowchart LR
  U[Пользователи: владелец, поддержка, техник, аналитик, ИБ] -->|HTTPS| LG[LeadGuard SaaS]
  S[Источники заявок: веб-формы, backend сайтов] -->|подписанные события| LG
  LG -->|создание и поиск сделок| CRM[CRM: эмулятор / amoCRM]
  OPS[DevOps / преподаватель] -->|SSH, мониторинг, Terraform| YC[Yandex Cloud]
  LG --- YC
  LG -->|уведомления в кабинете| U
  BI[DataLens] -->|read-only представления| LG
```

## 2. C4 — контейнеры (Level 2)

```mermaid
flowchart TB
  subgraph Client
    BR[Браузер: HTML/CSS/JS кабинет]
    SRC[Source generator / сайт клиента]
  end
  subgraph "Ubuntu 24.04 VM (Yandex Cloud, развёрнута)"
    NG[Nginx :80/:443 TLS; app loopback]
    API[FastAPI API :8000]
    PUB[Outbox publisher]
    WRK[Delivery worker]
    SCH[Scheduler: reconciliation, checks, notifications]
    EMU[CRM emulator :8100 — education/testing only]
    SRCGEN[Source simulator :8200 — education/testing only]
    FN[Cloud Functions / triggers — PLANNED]
  end
  PG[(PostgreSQL :5432 loopback)]
  MQ[[Message Queue — abstraction, local PG adapter]]
  S3[(Object Storage — local/S3 adapter)]
  MON[Prometheus /metrics loopback]
  BR --> NG --> API
  SRC -->|HMAC| NG
  API --> PG
  API --> S3
  API --> MQ
  PUB --> PG
  PUB --> MQ
  MQ --> WRK
  WRK --> PG
  WRK -->|HTTP| EMU
  WRK -->|HTTP + long-lived token| CRM[(amoCRM — external integration)]
  SCH --> PG
  SCH --> S3
  FN --> PG
  API --> MON
  PUB --> MON
  WRK --> MON
  MON --> DASH[Дашборд/алерты]
  PG --> VIEWS[BI views] --> DL[DataLens]
```

**Процессы systemd из одной кодовой базы:** `leadguard-api`, `leadguard-publisher`, `leadguard-delivery`, `leadguard-reconcile`, `leadguard-checks`. CRM-эмулятор и симулятор источника запускаются вручную только в education/testing и не являются production-юнитами.

## 3. C4 — компоненты backend (Level 3)

```mermaid
flowchart TB
  subgraph API Layer
    R1[auth, companies, memberships]
    R2[sources, integrations]
    R3[leads, ingest, retry, verify]
    R4[incidents, diagnostics]
    R5[analytics, monitoring, documents]
    R6[agents, audit, admin, demo]
  end
  subgraph Domain Modules
    ID[Identity/RBAC]
    TEN[Tenant Management]
    ING[Ingestion]
    OBT[Outbox]
    DEL[Delivery Engine]
    RCN[Reconciliation]
    DIA[Rule-based Diagnostics]
    INC[Incidents]
    NOT[Notifications]
    ANA[Analytics]
    DOC[Documents]
    AI[AI Tools]
    AUD[Audit]
  end
  subgraph Adapters
    Q[Queue: Postgres / YMQ]
    CRMA[CRM: emulator / amoCRM]
    ST[Storage: local / S3]
    NTF[Notification channels]
    LLM[LLM: deterministic / OpenAI-compatible]
  end
  R1-->ID
  R2-->TEN
  R3-->ING-->OBT
  DEL-->CRMA
  RCN-->CRMA
  R4-->INC-->DIA
  R5-->ANA
  R5-->DOC-->ST
  R6-->AI-->LLM
  AI-->ANA
  ING-->AUD
  DEL-->AUD
  OBT-->Q
  NOT-->NTF
```

Каждый модуль — пакет `backend/app/modules/<name>` с явными use cases. API-слой только валидирует запрос, проверяет права и вызывает use case. Адаптеры реализуют интерфейсы из `app/adapters`.

## 4. Диаграмма успешной доставки

```mermaid
sequenceDiagram
  participant S as Источник
  participant A as API
  participant DB as PostgreSQL
  participant P as Publisher
  participant Q as Queue
  participant W as Worker
  participant C as CRM
  participant R as Reconciliation
  S->>A: POST /api/v1/ingest/{source_id} (HMAC)
  A->>DB: BEGIN
  A->>DB: INSERT lead
  A->>DB: INSERT outbox
  A->>DB: COMMIT
  DB-->>A: commit
  A-->>S: 202 {lead_id, trace_id}
  P->>DB: claim outbox (FOR UPDATE SKIP LOCKED)
  P->>Q: publish outbox id
  P->>DB: status=QUEUED
  W->>Q: receive
  W->>DB: claim lead attempt (lease)
  W->>C: POST lead (external_id)
  C-->>W: 201 {crm_id}
  W->>DB: attempt + ACCEPTED_BY_CRM + VERIFYING(visible_at)
  R->>C: GET by external_id
  C-->>R: record matches
  R->>DB: DELIVERED + event + audit
  W-->>Q: ack after durable commit
```

## 5. Таймаут после создания сделки

```mermaid
sequenceDiagram
  participant W as Worker
  participant C as CRM
  participant DB as PostgreSQL
  participant R as Reconciliation
  W->>C: POST lead
  C->>C: запись создана
  C--xW: таймаут / обрыв
  W->>DB: attempt outcome=unknown, status=UNKNOWN
  Note over W,DB: Повтор запрещён до сверки
  R->>C: GET by external_id
  C-->>R: запись найдена, поля совпадают
  R->>DB: DELIVERED (без второго POST)
```

Если сверка недоступна: `UNKNOWN`/«не проверено»; после восстановления CRM — `missing_observed` → `MANUAL_REVIEW` или безопасный retry по политике. Автоматический повтор при неопределённом исходе запрещён.

## 6. State machine

```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> QUEUED: publisher опубликовал
  QUEUED --> PROCESSING: worker claim
  PROCESSING --> ACCEPTED_BY_CRM: CRM 2xx
  PROCESSING --> RETRY_SCHEDULED: доказанная временная ошибка
  PROCESSING --> FAILED: доказанный постоянный отказ / лимит
  PROCESSING --> UNKNOWN: таймаут / неопределённость
  PROCESSING --> MANUAL_REVIEW: небезопасно повторять
  ACCEPTED_BY_CRM --> VERIFYING: окно видимости истекло
  UNKNOWN --> VERIFYING: сверка
  VERIFYING --> DELIVERED: подтверждено
  VERIFYING --> RETRY_SCHEDULED: доказано отсутствует и повтор безопасен
  VERIFYING --> FAILED: подтверждённый отказ
  VERIFYING --> MANUAL_REVIEW: несовпадение / дубль / нет доказательств
  RETRY_SCHEDULED --> QUEUED: наступило время
  DELIVERED --> [*]
  FAILED --> QUEUED: ручное восстановление (RBAC)
  MANUAL_REVIEW --> QUEUED: ручное решение (RBAC)
```

Переходы централизованы в `app/modules/delivery/state_machine.py`; недопустимые переходы → доменная ошибка. Все переходы пишут `events`, критические — `audit_logs`.

## 7. Сеть (фактический учебный контур)

```mermaid
flowchart LR
  NET[Интернет] -->|TCP 443 HTTPS demo| NG[Nginx :443 TLS]
  NET -->|TCP 80 → 301| NG
  PC[Доверенный ПК] -->|TCP 22 только allowlist| VM[app-a 10.42.10.19]
  PC -.->|SSH -L 18080→127.0.0.1:8000| VM
  NG -->|127.0.0.1:8000| API[API]
  API -->|127.0.0.1:5432| DB[(PostgreSQL 16 на VM)]
  VM -->|443| YC[внешние API, если включены]
  NET x--x|запрещено: 5432/8000/9090| DB
```

Правила, CIDR и порты — в `docs/security.md`, `docs/deployment.md` и `infrastructure/terraform`. Managed PostgreSQL не создавался: база работает локально на VM, порт 6432 зарезервирован для будущего managed-контура. Публичный веб — единственный публичный сервис; API, PostgreSQL и Prometheus слушают loopback.

## 8. Хранение и консистентность

- PostgreSQL — источник истины о принятой заявке, outbox и журнале событий.
- Заявка принимается одной транзакцией с outbox. Ответ источнику формируется только после commit.
- Внешние HTTP-вызовы выполняются вне транзакций БД; lease защищает от параллельных workers.
- `source_event_id` уникален в рамках `(company_id, integration_id)`; payload hash обнаруживает конфликт.
- Все клиентские таблицы содержат `company_id` и составные FK на уровне БД, помимо проверок приложения.
- Реконсиляция использует отдельный статус проверки и TTL; результат «устарел» не считается успехом.
- Секреты в БД представлены ссылками (`secret_ref`), значения — в env/Lockbox (адаптер `SecretResolver`).

## 9. Развёртывание

Локально: Python venv, PostgreSQL (Docker для разработки), uvicorn, эмуляторы. Docker не используется для учебного развёртывания в облаке (ограничение плана). Фактически в облаке: Ubuntu 24.04 VM, venv, локальный PostgreSQL 16, Nginx на публичных 80/443 с Let's Encrypt (TLS 1.2/1.3), семь systemd-сервисов, Terraform. API, PostgreSQL и Prometheus остаются на loopback. Managed PostgreSQL, Functions и Monium не создавались; Object Storage и Lockbox используются для off-site backup, WAL/base backup и документов. См. `infrastructure/`, `docs/deployment.md` и `docs/evidence/public-tls.md`.

## 10. Ограничения

- Одна ВМ не обеспечивает промышленную HA; backup не предотвращает простой.
- Реальная amoCRM проверена на одном аккаунте (account/leads/notes); вебхуки, высокие нагрузки и полный API не покрыты, другие CRM не подключались.
- DataLens подключён через CSV-снимок (4 датасета, 3 чарта, дашборд; обновление ручное, Yandex Query отключён). Message Queue и Monium не подключались — BLOCKED; локальные адаптеры остаются рабочими. GigaChat-адаптер готов, живой вызов ждёт ключ в Lockbox.
- Демо-интерфейс опубликован по HTTPS как осознанное отклонение от N01; используются только синтетические данные, реальные персональные данные не обрабатываются.
- Публичный TLS защищает только веб-слой; TLS БД не настроен, потому что PostgreSQL не покидает хост.
