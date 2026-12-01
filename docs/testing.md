# LeadGuard — тестирование

## 1. Принципы

- Тесты выполняются на **реальном PostgreSQL 17**, а не SQLite.
- Перед тестами применяются настоящие Alembic-миграции; таблицы очищаются между тестами.
- Данные синтетические; реальные токены/персональные данные не используются.
- Проверяются позитивные, негативные и повторные сценарии, tenant isolation, RBAC, CSRF, идемпотентность, outbox, сверка и восстановление.
- Неподтверждённый результат не выдаётся за PASS: облачные, нагрузочные и restore-проверки фиксируются отдельно.

## 2. Окружение

```bash
docker start leadguard-pg
pg_isready -h 127.0.0.1 -p 55432 -U leadguard
```

`tests/conftest.py`:

- `TEST_DATABASE_URL` (по умолчанию `postgresql+psycopg://leadguard:leadguard@127.0.0.1:55432/leadguard_test`);
- применяет `python -m alembic upgrade head`;
- очищает таблицы перед каждым тестом;
- создаёт двух tenant'ов, роли, пользователей, источник и интеграцию;
- поднимает uvicorn-hosted CRM-эмулятор;
- задаёт `APP_ENV=testing`, временные пути секретов/storage, `CRM_EMULATOR_TIMEOUT_SECONDS=0.15`, `LG_TEST_SOURCE_SECRET=test-source-secret`;
- пароль тестовых пользователей: `Test-pass-2026!`;
- управляющий токен эмулятора: `emulator-control-dev-token`.

## 3. Команды

```bash
.venv/bin/ruff check backend simulators tests functions scripts
.venv/bin/mypy backend
.venv/bin/python -m pytest
.venv/bin/python -m pytest tests/security -v
.venv/bin/python -m pytest tests/e2e/test_web.py -v
```

Запуск только unit без PostgreSQL:

```bash
.venv/bin/python -m pytest tests/unit
```

## 4. Фактический прогон 2026-12-01

```text
$ .venv/bin/ruff check backend simulators tests functions scripts
All checks passed!

$ .venv/bin/mypy backend
Success: no issues found in 71 source files

$ .venv/bin/python -m pytest
148 passed, 1 warning in 32.19s
```

Единственное предупреждение — deprecation от `starlette.testclient` про `httpx`; на результат не влияет.

### Состав набора (фактический collect)

| Файл | Тестов | Что проверяет |
|---|---:|---|
| `tests/unit/test_diagnostics.py` | 12 | правила 401/403/400/429/5xx/timeout/2xx, факты vs гипотезы |
| `tests/unit/test_agents.py` | 10 | 5 ролей, read-only tools, prompt injection, аудит |
| `tests/security/test_tenant.py` | 7 | изоляция компаний, чужие ID, RBAC |
| `tests/security/test_auth_csrf.py` | 7 | вход, сессия, CSRF, rate limit, logout |
| `tests/contract/test_crm_adapter.py` | 10 | контракт адаптера и режимы эмулятора |
| `tests/integration/test_ingest_idempotency.py` | 8 | дубли, конфликт payload, подпись, timestamp, лимит |
| `tests/integration/test_leads_api.py` | 8 | список/фильтры/пагинация/карточка/экспорт |
| `tests/integration/test_outbox.py` | 5 | публикация, lease, восстановление после сбоя |
| `tests/integration/test_vertical_slice.py` | 3 | ingest → outbox → CRM → сверка |
| `tests/integration/test_recovery.py` | 8 | timeout-after-create, UNKNOWN, безопасный retry |
| `tests/integration/test_retry.py` | 6 | backoff, 429/5xx, предусловия |
| `tests/integration/test_reconciliation.py` | 5 | confirmed/mismatch/missing/unavailable/stale |
| `tests/integration/test_documents.py` | 9 | версии, quarantine, hash, права, подмена |
| `tests/integration/test_checks.py` | 10 | freshness, внешние проверки, инциденты |
| `tests/integration/test_readiness.py` | 5 | health/ready, недоступная БД, отсутствие ложного ACK |
| `tests/integration/test_worker.py` | 5 | циклы, heartbeat, падение worker |
| `tests/integration/test_source_simulator.py` | 6 | подпись, ошибки, duplicate/conflict |
| `tests/integration/test_trace.py` | 2 | сквозной trace ID |
| `tests/e2e/test_web.py` | 22 | вход, страницы, 403, CSRF, logout, CSP, статика |
| **Итого** | **148** | |

## 5. Нагрузочный тест (локально)

```bash
.venv/bin/python -m app.cli serve --host 127.0.0.1 --port 8080 &
.venv/bin/python scripts/load_test.py \
  --base-url http://127.0.0.1:8080 --login admin \
  --password 'LeadGuard-demo-2026!' --requests 200 --concurrency 10
```

Фактический результат 2026-12-01 (dev-БД с 1000 заявок, один процесс API, локальная машина):

```text
requests: 200 ok, 0 failed
wall_seconds: 2.75
throughput_rps: 72.78
p50_ms: 108.5
p95_ms: 157.3
p99_ms: 191.4
mean_ms: 110.2
```

Это **локальная** проверка, а не подтверждение N02 в облаке. Требование N02 — p95 ≤ 2 с при 10 пользователях; локально p95 = 157 мс, но облачная конфигурация, сеть и managed PostgreSQL не проверены. Для приёмки нужен прогон на согласованном стенде.

## 6. Restore drill (локально)

```bash
docker exec leadguard-pg createdb -U leadguard leadguard_restore_check
SOURCE_DSN='postgresql://leadguard:leadguard@127.0.0.1:55432/leadguard' \
TARGET_DSN='postgresql://leadguard:leadguard@127.0.0.1:55432/leadguard_restore_check' \
scripts/backup_check.sh
```

Фактический результат: dump SHA-256 `1bbbfb…8526`, контрольные count совпали (1000 leads, 1000 outbox, 894 attempts, 6 audit_logs, 9 checks, 3 companies, 1 document), `RESTORE VERIFIED`. Подробности — `docs/backup-restore.md`.

Облачный restore — **BLOCKED**; RPO/RTO не подтверждены.

## 7. Что не покрыто / NOT RUN

| Проверка | Статус | Причина |
|---|---|---|
| N02 в облаке | NOT RUN | нет стенда; локальный результат есть |
| N03 обнаружение сбоя БД ≤10 мин | NOT RUN | нужен управляемый отказ и независимая функция |
| RPO/RTO на managed PostgreSQL | BLOCKED | нет кластера/бэкапов |
| Реальная amoCRM | BLOCKED | нет тестового аккаунта/документации |
| DataLens/Monium/Lockbox | BLOCKED | нет доступа/ресурсов |
| Penetration test | NOT RUN | вне объёма |
| Аудит зависимостей | NOT RUN | нет lock/audit-пайплайна |
| Antivirus scanning | NOT IMPLEMENTED | структурная проверка не заменяет AV |
| HA/отказ одной VM | NOT TESTED | архитектурное ограничение |

## 8. CI

`.github/workflows/ci.yml`:

- PostgreSQL 17 service;
- Python 3.12;
- `ruff`, `mypy`, `compileall` для functions/scripts;
- `pytest` на реальной БД;
- `terraform fmt -check -recursive`;
- проверка наличия обязательных документов.

CI не запускает `terraform validate` (только fmt) и не создаёт облачных ресурсов. Локально `validate` проходил (Terraform 1.9.8). CI не содержит реальных секретов.

## 9. Как добавить тест

1. Выбрать уровень: unit (без БД), integration (PostgreSQL), security, contract, e2e.
2. Использовать фикстуры `db`, `client`, `two_tenants`, `login_as`, `crm_emulator`.
3. Не обращаться к реальным CRM/облаку.
4. Для worker-изменений вызывать `db.expire_all()` перед повторным чтением ORM.
5. Проверить негативный сценарий и повтор.
6. Обновить `docs/acceptance.md`, если тест закрывает требование.
