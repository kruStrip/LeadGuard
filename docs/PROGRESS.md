# LeadGuard — журнал прогресса

**Дата среза:** 2026-12-01
**Репозиторий:** `/home/kate/LeadGuard`
**Локальная ревизия:** рабочее дерево; история коммитов — в `git log`
**Окружение проверок:** Linux, Python 3.14.0, PostgreSQL 17 (Docker `leadguard-pg`, `127.0.0.1:55432`), FastAPI 0.165, SQLAlchemy 2.1.9, Alembic 1.20.1.

## Сводка по этапам

| Этап | Содержание | Статус | Ключевое доказательство |
|---|---|---|---|
| 1 | Системное проектирование | DONE | `docs/requirements.md`, `architecture.md`, `data-model.md`, `security.md`, ADR 0001–0009 |
| 2 | Технический фундамент | DONE | PostgreSQL, Alembic, auth/RBAC, seed, health, 148 тестов |
| 3 | Ядро доставки | DONE | ingest + outbox + publisher/delivery, integration-тесты |
| 4 | CRM-интеграции | DONE (эмулятор), BLOCKED (amoCRM) | контракт адаптера, 10 contract-тестов, режимы отказа |
| 5 | Диагностика и восстановление | DONE | правила, инциденты, retry, reconciliation, recovery-тесты |
| 6 | Пользовательский интерфейс | DONE (локально) | 20 шаблонов, 22 E2E-теста, CSP |
| 7 | Документы и автоматизация | DONE (локально) | storage adapter, quarantine, checks, Cloud Function-шаблон |
| 8 | Наблюдаемость и BI | DONE (локально), BLOCKED (DataLens) | `/metrics`, алерты, дашборд, analytics API |
| 9 | ИИ-агенты | DONE (детерминированный), BLOCKED (облачная модель) | 5 ролей, read-only tools, 10 unit-тестов |
| 10 | Развёртывание в Yandex Cloud | DONE | VM `leadguard-app-a`, smoke test PASS; расходы 2,20 ₽ |
| 11 | Безопасность, восстановление, IaC | DONE (локально + VM restore drill) | security-тесты, backup drill, hardening, Terraform |
| 12 | Тестирование и приёмка | DONE (локально + cloud smoke/load/restore), NOT RUN (failure drill) | 148 passed; p95 180.8 мс на VM; restore VERIFIED; matrix F/N в `acceptance.md` |
| 13 | Документация и защита | DONE | README, docs suite, demo, presentation, evidence |
| 14 | Коммерческое развитие | NOT_APPLICABLE (вне обязательного объёма) | гипотезы и ограничения в `docs/presentation.md` |

## Этап 1 — системное проектирование

**Статус:** DONE.

- Прочитана полная спецификация `LeadGuard_Development_Plan.md` (867 строк).
- Зафиксированы границы: что система доказывает и что не может доказать.
- Созданы требования F01–F10/N01–N05, пользовательские истории, инварианты и риски.
- Спроектированы C4-уровни, ERD, state machine, sequence-диаграммы, сетевая схема.
- Описана модель угроз, RBAC-матрица, правила хранения и маскирования.
- Приняты 9 ADR: модульный монолит, PostgreSQL как источник истины, outbox, at-least-once + идемпотентность, безопасная сверка, закрытый контур, авторизация, локальные/облачные адаптеры, время и повторы.

**Файлы:** `docs/requirements.md`, `docs/architecture.md`, `docs/data-model.md`, `docs/security.md`, `docs/adr/0001`–`0009`, `docs/backlog.md`, `docs/acceptance.md`.

**Проблемы:** исходный паспорт v0.1 и методички преподавателя недоступны; это явно зафиксировано, требования построены на плане, а не выданы за официальные.

## Этап 2 — технический фундамент

**Статус:** DONE.

- Python-пакет `leadguard`, конфигурация через Pydantic Settings, запрет SQLite, fail-fast для production.
- 24 ORM-таблицы, композитные внешние ключи `(company_id, id)`, `UNIQUE(company_id, id)`.
- Начальная Alembic-миграция; `alembic upgrade head` выполнена на dev-БД.
- Argon2id, серверные сессии, HttpOnly/SameSite cookies, CSRF synchronizer token, rate limit логина.
- RBAC: 5 ролей, 24 разрешения, платформенный администратор, tenant-scoped запросы.
- Структурные JSON-логи, request ID, security headers, `/health/live`, `/health/ready`, токен-защищённый `/metrics`.
- Seed: 3 компании, 9 пользователей, 5 источников, 5 интеграций, 1000 заявок, инциденты, документ.
- CLI: `migrate`, `seed`, `worker`, `serve`, dev-only `source-secret`.

**Команды и результат:**

```text
.venv/bin/python -m app.cli migrate   → migrations applied
.venv/bin/python -m app.cli seed --force --leads 200 → 1000 leads, 5 sources, 3 companies
.venv/bin/python -m pytest            → 148 passed
```

**Проблемы:** при обновлении окружения контейнер PostgreSQL останавливался; восстановление — `docker start leadguard-pg` и `pg_isready`. SQLite сознательно не используется.

## Этап 3 — ядро доставки

**Статус:** DONE.

- HMAC-подпись источника, timestamp-окно, ограничение тела, rate limit.
- Идемпотентный ingest: уникальность `(company_id, integration_id, source_event_id)`, payload hash, `409` при конфликте.
- Атомарная запись `leads + outbox`; ACK только после commit.
- Outbox с lease, `FOR UPDATE SKIP LOCKED`, повторной публикацией после сбоя.
- Publisher/delivery workers, state machine заявки и задания, `delivery_attempts`, `events`.
- Интеграционные тесты: дубли, конкуренция, сбой после commit, сбой после publish, падение worker.

**Доказательства:** `tests/integration/test_ingest_idempotency.py` (8), `test_outbox.py` (5), `test_vertical_slice.py` (3), `test_worker.py` (5), `test_recovery.py` (8).

## Этап 4 — CRM-интеграции

**Статус:** DONE для контракта и эмулятора; реальная amoCRM — BLOCKED.

- Протокол CRM-адаптера: create/find/verify/close, типизированные ошибки.
- Эмулятор: идемпотентные внешние ID, `ok`, `auth_401`, `rate_429`, `server_error`, `timeout_after_create`, `verify_missing`, `verify_mismatch`.
- Timeout-after-create не приводит к слепому созданию дубля: сначала сверка.
- amoCRM-адаптер присутствует как явно заблокированный: нет тестового аккаунта, подтверждённых прав и документации API. API не выдумывается.
- Контрактные тесты: 10 (параметризация по режимам).

**Проблемы:** без тестового аккаунта нельзя подтвердить поля, лимиты, refresh-токены и поведение повторов. Статус `BLOCKED` сохранён.

## Этап 5 — диагностика и восстановление

**Статус:** DONE.

- Rule-based диагностика: 400/401/403/429/5xx/timeout/2xx-без-записи; факты отделены от гипотез.
- Инциденты: fingerprint, группировка, статусы, reopen, привязка заявок, аудит.
- Reconciliation: `confirmed`, `mismatch`, `missing`, `unavailable`, `stale`; отсутствие ответа CRM не трактуется как успех.
- Retry: RBAC, dry-run, предусловия, аудит, безопасный single/bulk.
- Scheduler: проверки, сверка, freshness, уведомления; heartbeat воркеров.
- Тесты: `test_diagnostics.py` (12), `test_checks.py` (10), `test_retry.py` (6), `test_reconciliation.py` (5), `test_recovery.py` (8).

## Этап 6 — пользовательский интерфейс

**Статус:** DONE (локально). Облачная демонстрация — BLOCKED.

- 20 Jinja2-шаблонов: вход, обзор, заявки, карточка, источники, интеграции, инциденты, мониторинг, аналитика, документы, AI, организация, аудит, админка, демо, уведомления, ошибки.
- Адаптивная навигация, дизайн-токены, внешние CSS/JS, CSP без inline-скриптов и стилей.
- CSRF для всех мутаций; cookie `lg_login_csrf` на входе и `csrf_token` в формах.
- Роли: owner/support/engineer/analyst/security; аудит доступен только security, админка — платформенному администратору.
- E2E: 22 теста (`tests/e2e/test_web.py`) — вход, редиректы, 13 страниц, 403, CSRF-less 422, CSRF 303, logout, статика/CSP.

**Проблемы:** при старте FastAPI/Pydantic отклонил поле формы с ведущим подчёркиванием; поле переименовано в `csrf_token`.

## Этап 7 — документы и автоматизация

**Статус:** DONE (локально). Облачные S3/Cloud Functions — BLOCKED до ресурсов.

- Storage adapter: `LocalStorage` сейчас, S3-совместимый для Yandex Cloud.
- Версии, hash, размер, MIME/структурные проверки, quarantine → accepted/rejected.
- Нет заявления об антивирусе: выполняется только структурная проверка.
- Проверка отсутствующего/подменённого объекта отклоняет версию.
- Независимая Cloud Function `functions/db_check/handler.py` (psycopg, секрет из env, без доступа к внутренним модулям ВМ).
- Уведомления с dedupe и настройками.

**Доказательства:** `test_documents.py` (9), `test_checks.py` (10), README функции.

## Этап 8 — наблюдаемость и BI

**Статус:** DONE (локально); DataLens/Monium — BLOCKED.

- Prometheus-метрики: HTTP, очередь, исходы доставки, инциденты, freshness, heartbeat, reconciliation.
- Алерты: API down, readiness, backlog, oldest item, unknown delivery, SEV1, stale workers/checks/reconciliation, 5xx rate.
- Дашборд `monitoring/dashboards/leadguard-overview.json` (JSON валиден).
- Analytics API: summary, series, quality, security; SQL-контроль знаменателей и пустых выборок.
- `scripts/load_test.py`: локально 200/200 успешных запросов, 10 конкурентных, p95 **157.3 мс**, p99 191.4 мс, 72.78 rps; облачный прогон — NOT RUN.

## Этап 9 — ИИ-агенты

**Статус:** DONE для детерминированного адаптера; облачная модель — BLOCKED.

- Пять ролей: бизнес-аналитик, системный администратор, контролёр качества, специалист ИБ, помощник руководителя.
- Только read-only tenant-scoped инструменты; лимит вызовов; аудит каждого запуска, включая отказ.
- Prompt injection: вывод инструментов считается данными, не инструкциями; секреты и мутации недоступны.
- Облачный OpenAI-совместимый адаптер может только пересказывать проверенные результаты, не менять статусы.
- Тесты: `tests/unit/test_agents.py` (10).

## Этап 10 — развёртывание в Yandex Cloud

**Статус:** DONE (облачный контур развёрнут), кроме не перечисленных ниже проверок.

- Бюджет согласован: потолок 3 999 ₽/мес; создан алерт `LeadGuard monthly limit 3999 RUB` (80%/100%, активен).
- Terraform apply выполнен 2026-12-01: VPC `enpu48rcgkfaqqheh94h`, подсети `e9b7c2h1rlhbt3s8k8tm` и `e9bo9g4adh7h153etta7`, SG `enp7vuheoq7c254c6bfl`, VM `fhm2662lthborus1eida`.
- VM: Ubuntu 24.04 LTS, 2 vCPU / 4 GB / 20 GB network-HDD, публичный IP `84.201.175.109`.
- Первый apply упал на квоте SSD (10 GiB/зона). Решение: HDD 20 GB, переменные `vm_disk_type`/`vm_disk_gb`; квота не запрашивалась.
- Локально на VM: PostgreSQL 16.15 (127.0.0.1:5432), Nginx 1.24 (127.0.0.1:80), приложение 127.0.0.1:8000.
- systemd-юниты `leadguard-api/-publisher/-delivery/-reconcile/-checks` — все `active`.
- Миграции и seed выполнены; 1000 синтетических заявок.
- `scripts/smoke_test.py`: health/live, health/ready, login, api/leads, web/app, metrics — 200, `SMOKE TEST PASSED`.
- Load test на VM: 200/200 ok, p95 180.8 мс, 85.88 rps.
- Restore drill на VM (локальный PostgreSQL): counts совпали, SHA-256 зафиксирован, RTO 1 с на 532 KB синтетики.
- Доступ только через SSH-туннель на loopback; публичные 80/443/5432/8000 закрыты security group.
- Фактические расходы: 2,20 ₽ за 30 дней, грант 3 998 ₽ из 4 000 ₽.

**Ограничения:** `APP_ENV=education`, потому что публичный TLS-контур не разворачивался; managed PostgreSQL/Object Storage/Cloud Function/Lockbox/DataLens/Monium не созданы; управляемый отказ БД, AutoSSH и RPO продового объёма не проверены; Git-remote на VM не настроен.

## Этап 11 — безопасность, восстановление, IaC

**Статус:** DONE (локально); облачная часть — BLOCKED.

- Security headers, CSP, HttpOnly/SameSite, CSRF, rate limit, Argon2id, маскирование логов.
- Негативные тесты tenant isolation и auth/CSRF: `test_tenant.py` (7), `test_auth_csrf.py` (7).
- `scripts/backup_check.sh`: dump → restore в пустую БД → сравнение контрольных count → SHA-256; отказывается восстанавливать в source.
- Локальный restore drill выполнен: dump SHA-256 `1bbbfb565ef8fed61e42da8573c2321473f4229ce44d858cb11e9fb2f8248526`, count совпали (1000 leads, 1000 outbox, 894 delivery_attempts, 6 audit_logs, 9 checks, 3 companies, 1 document), итог `RESTORE VERIFIED`.
- В ходе drill найден и исправлен дефект скрипта: таблица `audit_log` заменена на фактическую `audit_logs`; повторный прогон успешен.
- `docs/backup-restore.md`, `docs/runbooks/restore.md`, `docs/security-hardening.md`.
- Terraform не содержит секретов; state/tfvars исключены `.gitignore`.

**Не выполнено:** restore drill на облачной managed PostgreSQL (кластер не создавался) — NOT RUN/BLOCKED; управляемый отказ БД и RPO продового объёма не проверены. Restore drill на локальном PostgreSQL VM выполнен (RTO 1 с на 532 KB, counts + SHA-256).

## Этап 12 — тестирование и приёмка

**Статус:** DONE для локального контура и облачного smoke/load/restore drill; управляемый отказ БД, AutoSSH и RPO продового объёма — NOT RUN/BLOCKED.

Фактический прогон 2026-12-01:

```text
.venv/bin/ruff check backend simulators tests functions scripts
All checks passed!

.venv/bin/mypy backend
Success: no issues found in 71 source files

.venv/bin/python -m pytest
148 passed, 1 warning in 32.19s
```

Покрытие по категориям: 12 unit (диагностика) + 10 unit (агенты), 8 ingest, 5 outbox, 3 vertical slice, 8 recovery, 6 retry, 5 reconciliation, 9 documents, 10 checks, 5 readiness, 5 worker, 6 source simulator, 8 leads API, 2 trace, 10 contract, 7 tenant, 7 auth/CSRF, 22 E2E. Сумма — 148.

Дополнительные локальные проверки:

```text
scripts/backup_check.sh  → RESTORE VERIFIED, SHA-256 1bbbfb…8526, контрольные count совпали
scripts/load_test.py     → 200/200 ok, p95 157.3 ms, p99 191.4 ms, 72.78 rps, concurrency 10
```

Непроверенное честно помечено: нагрузочный тест ≤2 с на облачном стенде (N02) — NOT RUN (локально PASS); обнаружение сбоя БД ≤10 мин и RPO/RTO (N03) — NOT RUN/BLOCKED; бюджет и фактические расходы (N05) — BLOCKED.

## Этап 13 — документация и защита

**Статус:** DONE.

- README с запуском, демо-аккаунтами, ограничениями и картой документации.
- `docs/deployment.md`, `docs/operations.md`, `docs/runbooks/restore.md`, `docs/backup-restore.md`, `docs/security-hardening.md`, `docs/costs.md`, `docs/api.md`, `docs/testing.md`, `docs/demo.md`, `docs/presentation.md`.
- `docs/evidence/acceptance-run.md` с фактическими командами и результатами.
- Матрица F/N и backlog обновлены фактическими статусами.
- Сценарий демонстрации включает 401, timeout-after-create, восстановление, метрики, BI и агентов; предусмотрена резервная локальная запись.

## Этап 14 — коммерческое развитие

**Статус:** NOT_APPLICABLE для обязательной сдачи; гипотезы зафиксированы.

- План интервью, пилота, метрик успеха и монетизации описан в презентации как гипотеза, а не подтверждённая продажа.
- Реальная amoCRM, публичный контур, тарифы и платежи не реализованы; это осознанная граница MVP.

## Известные проблемы и следующий шаг

1. **Yandex Cloud** — контур развёрнут; smoke/load/restore drill выполнены. Осталось: управляемый отказ БД, AutoSSH, TLS и мониторинг ресурсов. Публичный TLS/AutoSSH и production-режим (`APP_ENV=production`) не заявляются.
2. **amoCRM** — получить тестовый аккаунт и документацию, подтвердить поля/лимиты/токены, включить контрактные тесты на реальном API. До этого статус BLOCKED; эмулятор не выдаётся за реальную CRM.
3. **N02** — PASS локально и на VM (p95 157.3 / 180.8 мс, 200/200 ok).
4. **N03/F10** — restore drill на VM PASS (counts + SHA-256, RTO 1 с на 532 KB); управляемый отказ БД, RPO продового объёма и AutoSSH не проверены; managed PostgreSQL не создавался.
5. **N05** — бюджет согласован, алерт активен, расходы сняты; далее контролировать остаток гранта (до 20.01.2027) и потребление.
6. **Git** — история оформлена английскими коммитами; далее поддерживать атомарные коммиты и не добавлять секреты/`var/`.
7. **GitHub Actions** — workflow не запускался на GitHub; проверен только локальный эквивалент.
