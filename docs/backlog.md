# LeadGuard — backlog и трассировка

**Формат:** `LG-<инкремент>-<номер>`. Статусы: TODO / IN_PROGRESS / DONE / BLOCKED / N/A.
**Definition of Done:** код реализует требование; есть позитивные/негативные/повторные тесты; миграции/линтеры/тесты выполнены; границы tenant и секреты соблюдены; обновлены docs/OpenAPI; есть инструкция запуска; нет неподтверждённых заявлений.
**Легенда:** `DONE` — реализовано и проверено локально; `BLOCKED` — требуется внешний ресурс/доступ; `NOT RUN` — не выполнялось; облачные статусы не выдаются за локальные.

## Инкремент A — проектирование (этап 1)

| ID | Задача | Требование | Артефакт | Статус |
|---|---|---|---|---|
| LG-A-01 | Бизнес-процессы и границы | F01–F10 | docs/requirements.md | DONE |
| LG-A-02 | C4, ERD, sequence, state machine, сеть | F01–F06 | docs/architecture.md, docs/data-model.md | DONE |
| LG-A-03 | Модель угроз, RBAC, хранение | F06, N04 | docs/security.md | DONE |
| LG-A-04 | ADR ключевых решений | все | docs/adr/ | DONE |
| LG-A-05 | Backlog и трассировка | все | docs/backlog.md, docs/acceptance.md | DONE |

## Инкремент B — фундамент (этап 2)

| ID | Задача | Требование | Статус | Доказательство |
|---|---|---|---|---|
| LG-B-01 | Структура репозитория, конфигурация окружений | N04 | DONE | `pyproject.toml`, `.env.example`, config fail-fast |
| LG-B-02 | FastAPI, исключения, JSON-логи, request ID, health live/ready | N03 | DONE | `app/main.py`, `core/logging.py`, `test_readiness.py` |
| LG-B-03 | SQLAlchemy-модели и Alembic-миграции | F01 | DONE | 24 таблицы, `alembic upgrade head` |
| LG-B-04 | Auth: Argon2id, сессии, CSRF, rate limit логина | F06 | DONE | `test_auth_csrf.py` (7) |
| LG-B-05 | RBAC и tenant isolation | F06 | DONE | `permissions.py`, `test_tenant.py` (7) |
| LG-B-06 | Seed 3 компании/5 источников/1000 заявок | F01 | DONE | `app/seed.py`, `var/seed-summary.json` |
| LG-B-07 | CI: ruff, mypy, pytest | все | DONE | `.github/workflows/ci.yml`; GitHub Actions run 46718216883 — success |
| LG-B-08 | Тесты фундамента | F01, F06 | DONE | 219 passed локально (Python 3.14); на VM последний полный прогон — 189 (`25cd41f`) |

## Инкремент C — вертикальный срез (этапы 3–4)

| ID | Задача | Требование | Статус | Доказательство |
|---|---|---|---|---|
| LG-C-01 | Source HMAC-аутентификация, валидация, идемпотентный ingest | F02, F03 | DONE | `test_ingest_idempotency.py` (8) |
| LG-C-02 | Transactional outbox и state machine | F02 | DONE | `test_outbox.py` (5) |
| LG-C-03 | Абстракция очереди: PostgreSQL adapter | F02 | DONE | `modules/outbox`, `SKIP LOCKED` |
| LG-C-04 | Publisher и delivery worker (lease, SKIP LOCKED) | F02 | DONE | `test_worker.py` (5) |
| LG-C-05 | CRM adapter contract + классификация ошибок | F04 | DONE | `test_crm_adapter.py` (10) |
| LG-C-06 | CRM emulator: все ошибки, timeout before/after create, персистентность | F04, F05 | DONE | `simulators/crm_emulator.py` |
| LG-C-07 | Контрактные и интеграционные тесты вертикального среза | F02–F05 | DONE | `test_vertical_slice.py` (3) |

## Инкремент D — надёжность (этап 5)

| ID | Задача | Требование | Статус | Доказательство |
|---|---|---|---|---|
| LG-D-01 | Events/tracing, безопасные детали | F03 | DONE | `test_trace.py` (2) |
| LG-D-02 | Rule-based diagnostics (401/403/400/429/5xx/timeout/2xx) | F04 | DONE | `test_diagnostics.py` (12) |
| LG-D-03 | Reconciliation engine, результаты и TTL | F05, N03 | DONE | `test_reconciliation.py` (6); пропуск без рабочего CRM-адаптера |
| LG-D-04 | Incidents: fingerprint, grouping, статусы, reopen | F08 | DONE | `test_checks.py` (10) |
| LG-D-05 | Безопасный retry (single/bulk), RBAC, dry-run, аудит | F05, F06 | DONE | `test_retry.py` (6) |
| LG-D-06 | Scheduler: сверка, проверки, freshness, уведомления | F08, N03 | DONE | `workers/runner.py`, `test_checks.py` |
| LG-D-07 | Тесты аварийных сценариев | F05 | DONE | `test_recovery.py` (8) |

## Инкремент E — интерфейс (этап 6)

| ID | Задача | Требование | Статус | Доказательство |
|---|---|---|---|---|
| LG-E-01 | Дизайн-токены, адаптивная навигация, компоненты | F01 | DONE | `static/app.css`, шаблоны |
| LG-E-02 | Вход, обзор, заявки, карточка заявки | F01, F03 | DONE | `tests/e2e/test_web.py` |
| LG-E-03 | Источники, интеграции, инциденты, мониторинг | F01, F04 | DONE | E2E-страницы |
| LG-E-04 | Аналитика, документы, AI-чат | F07, F09 | DONE | E2E-страницы |
| LG-E-05 | Организация, аудит, демо-лаборатория | F06, F08 | DONE | E2E + RBAC-проверки |
| LG-E-06 | E2E: вход → сбой → инцидент → восстановление | F05 | DONE | 22 E2E-теста, demo-сценарий |

## Инкремент F — облачная практика (этапы 7–10)

| ID | Задача | Требование | Статус | Доказательство / блокер |
|---|---|---|---|---|
| LG-F-01 | Storage adapter local/S3, версии, проверка файлов, права | F07 | DONE (S3 в production) | `test_documents.py` (14), `test_storage_s3.py`; приватный бакет, ключи из Lockbox, сквозная проверка — `docs/evidence/s3-documents.md`; удаление документа (БД + объект + аудит `document.deleted`, право `documents.delete`) проверено на tenant/403/fail-closed |
| LG-F-02 | In-app уведомления, dedupe, настройки | F08 | DONE | `notifications` модуль/UI |
| LG-F-03 | Autonomous DB check function (вне ВМ) | F08 | DONE (код), BLOCKED (deploy) | `functions/db_check/`; не развёрнута |
| LG-F-04 | Scheduler/triggers, тестируемые вызовы | F08 | DONE | checks/reconcile циклы |
| LG-F-05 | Метрики Prometheus, freshness, дашборды, алерты, runbooks | N03 | DONE (VM, loopback + Telegram) | Prometheus/node/blackbox на VM, 4 target `up`; Alertmanager нет, `leadguard-alerts` доставляет firing/recovery в Telegram (baseline и тест доставлены) |
| LG-F-06 | BI views + SQL-контроль | F09 | DONE (SQL/API + DataLens, ручное обновление) | analytics API; CSV-снимок `scripts/datalens_snapshot.py` (6 CSV, включая `security.csv`); подключение, 5 датасетов, 4 чарта и дашборд; ручное обновление 2026-12-02 — `docs/evidence/datalens-workbook.md` |
| LG-F-07 | 5 AI-агентов, типизированные read-only инструменты, чат, аудит | F09 | DONE (детерминированный + живой GigaChat-2) | `test_agents.py` (10), `test_ai_narrator.py`; адаптер GigaChat и безопасный промпт; живая генерация через `AI_BACKEND=gigachat`, модель `GigaChat-2` — `docs/evidence/gigachat-live.md` |
| LG-F-08 | Terraform, nginx, systemd, deploy/rollback, costs | N01, N05 | DONE (apply + deploy pipeline) | VM/SG/VPC развёрнуты; bare remote `/srv/leadguard.git`; релиз `0bbeb4f` через `deploy.sh`; egress 9443 для GigaChat OAuth; см. `docs/costs.md` |
| LG-F-09 | amoCRM adapter | P2 | DONE (real account) | `tests/contract/test_amocrm_adapter.py` (24); `check_connection` HTTP 200; доставка в сделку `16828203` — `accepted:verified`; см. `docs/evidence/acceptance-run.md` §10 |

## Инкремент G — защита данных (этап 11)

| ID | Задача | Требование | Статус | Доказательство |
|---|---|---|---|---|
| LG-G-01 | Security hardening, headers, rate limit, маскирование | N04 | DONE | `security-hardening.md`, middleware |
| LG-G-02 | Backup/restore проверки, RPO/RTO протокол | F10, N03 | DONE (auto backup + off-site + PITR) | `leadguard-backup.timer` 03:30 UTC/14 дней; off-site восстановление — `docs/evidence/offsite-restore.md`; PITR — `docs/evidence/pitr.md`; managed RPO не оплачивался |
| LG-G-03 | IaC fmt/validate, state/секреты, FinOps | N05 | DONE (apply выполнен) | Terraform, VM развёрнута, `costs.md` |
| LG-G-04 | Негативные security-тесты | F06, N04 | DONE | tenant/auth/CSRF/documents/agents |

## Инкремент H — приёмка (этапы 12–13)

| ID | Задача | Требование | Статус | Доказательство |
|---|---|---|---|---|
| LG-H-01 | Unit/integration/contract/E2E/security/performance | F01–F10 | DONE (local pytest + VM smoke/load) | 219 passed локально; на VM последний полный прогон — 189 (`25cd41f`); p95 180.8 ms; failure drill PASS; ZAP FAIL-NEW 0 |
| LG-H-02 | Матрица F/N с фактическими результатами | все | DONE | `docs/acceptance.md`, evidence |
| LG-H-03 | README, API, runbooks, презентация | все | DONE | docs suite, `presentation.md` |
| LG-H-04 | Демо-сценарий и резервная запись | F10 | DONE (сценарий/план) | `docs/demo.md`; запись не приложена |

## Инкремент I — коммерциализация (этап 14)

| ID | Задача | Статус | Комментарий |
|---|---|---|---|
| LG-I-01 | Гипотезы спроса, пилот, метрики успеха | TODO | Вне обязательного объёма; план в презентации |
| LG-I-02 | production hardening, публичный контур | PARTIAL | TLS/публичный контур DONE 2026-12-01 (`docs/evidence/public-tls.md`); остаются WAF/legal/HA |
| LG-I-03 | plans/subscriptions/usage | TODO | Не реализовано; не выдаётся за готовое |
| LG-I-04 | реальная amoCRM и дополнительные CRM | DONE (amoCRM), TODO (others) | amoCRM проверена на реальном аккаунте; другие CRM не подключались |

## Сводка

| Инкремент | DONE | BLOCKED / NOT RUN | TODO |
|---|---:|---:|---:|
| A | 5 | 0 | 0 |
| B | 8 | 0 | 0 |
| C | 7 | 0 | 0 |
| D | 7 | 0 | 0 |
| E | 6 | 0 | 0 |
| F | 8 | 1 (LG-F-03: внешняя DB-функция не развёрнута) | 0 |
| G | 4 | 0 (managed RPO отмечен внутри G-02) | 0 |
| H | 4 | 0 | 0 |
| I | 1 | 0 | 3 |

Точные ограничения: облачный контур развёрнут (VM + локальный PostgreSQL), smoke/load/restore drill, автоматический backup, off-site копия в Object Storage с проверенным восстановлением, WAL/PITR (RPO ≈ 1 мин), мониторинг, Telegram-алерты и аварийные учения выполнены; pytest на текущей ревизии — **219 passed локально** (Python 3.14), на VM последний полный прогон — 189 (`25cd41f`). Реальная amoCRM проверена: внешняя интеграция, долгоживущий токен, доставка и сверка сделки. Lockbox подключён для ключей backup, документов, GigaChat и watchdog. DataLens подключён: 5 датасетов, 4 чарта, дашборд; снимок 2026-12-02 обновлён вручную и сверен с API, `security.csv` собран ролью `security`, датасет `LeadGuard security` — `docs/evidence/datalens-workbook.md`. Документы переведены на S3 с ключами из Lockbox; реализовано удаление документа с аудитом `document.deleted`. GigaChat-2 вызывается вживую (`AI_BACKEND=gigachat`, `docs/evidence/gigachat-live.md`). Остаются `BLOCKED`/`PARTIAL`/`NOT RUN`: LG-F-03 (автономная DB-функция не развёрнута), Monium, managed PostgreSQL, AutoSSH (шаблон проверен), плановое/автоматическое обновление DataLens (коннектор «Файлы» только ручной) и включение WAF/полного пентеста (вне MVP). Публичный TLS/домен и production-режим включены 2026-12-01 (`docs/evidence/public-tls.md`); это осознанное отклонение от N01, зафиксированное в `docs/acceptance.md`.