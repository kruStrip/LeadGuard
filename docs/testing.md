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

## 4. Фактический прогон 2026-12-02

```text
$ .venv/bin/ruff check backend simulators tests functions scripts
All checks passed!

$ .venv/bin/mypy backend
Success: no issues found in 74 source files

$ .venv/bin/python -m pytest
219 passed
```

Исторический прогон с Telegram-нотификатором на ревизии `25cd41f` проверен локально (Python 3.14) и на облачной VM (Python 3.12.3, PostgreSQL 16.15) против временной БД `leadguard_test`:

```text
$ TEST_DATABASE_URL='postgresql+psycopg://…@127.0.0.1:5432/leadguard_test' \
    .venv/bin/python -m pytest -o addopts="--strict-markers" -q
189 passed, 1 warning in 103.13s (0:01:43)
```

Ещё раньше на `939603e` без amoCRM-контракта тот же набор проходил как 150 passed за 88.26 с; на `9e80688` с amoCRM — 174 passed.

Единственное предупреждение — deprecation от `starlette.testclient` про `httpx`; на результат не влияет.

### Состав набора (фактический collect)

| Файл | Тестов | Что проверяет |
|---|---:|---|
| `tests/unit/test_diagnostics.py` | 12 | правила 401/403/400/429/5xx/timeout/2xx, факты vs гипотезы |
| `tests/unit/test_agents.py` | 10 | 5 ролей, read-only tools, prompt injection, аудит |
| `tests/unit/test_telegram_alerts.py` | 15 | парсинг Prometheus, dedup/recovery, состояние, redaction токена, pinned IP |
| `tests/security/test_tenant.py` | 7 | изоляция компаний, чужие ID, RBAC |
| `tests/security/test_auth_csrf.py` | 7 | вход, сессия, CSRF, rate limit, logout |
| `tests/contract/test_crm_adapter.py` | 10 | контракт адаптера и режимы эмулятора |
| `tests/contract/test_amocrm_adapter.py` | 24 | amoCRM API v4: создание, note, сверка, ошибки, токен |
| `tests/integration/test_ingest_idempotency.py` | 8 | дубли, конфликт payload, подпись, timestamp, лимит |
| `tests/integration/test_leads_api.py` | 8 | список/фильтры/пагинация/карточка/экспорт |
| `tests/integration/test_outbox.py` | 5 | публикация, lease, восстановление после сбоя |
| `tests/integration/test_vertical_slice.py` | 3 | ingest → outbox → CRM → сверка |
| `tests/integration/test_recovery.py` | 8 | timeout-after-create, UNKNOWN, безопасный retry |
| `tests/integration/test_retry.py` | 6 | backoff, 429/5xx, предусловия |
| `tests/integration/test_reconciliation.py` | 6 | confirmed/mismatch/missing/unavailable/stale, пропуск без CRM |
| `tests/integration/test_documents.py` | 14 | версии, quarantine, hash, права, подмена, удаление/аудит/tenant/fail-closed |
| `tests/integration/test_checks.py` | 10 | freshness, внешние проверки, инциденты |
| `tests/integration/test_readiness.py` | 6 | health/ready, недоступная БД, DB-backed метрики; on-demand проверка не попадает в freshness |
| `tests/integration/test_worker.py` | 5 | циклы, heartbeat, падение worker |
| `tests/integration/test_source_simulator.py` | 6 | подпись, ошибки, duplicate/conflict |
| `tests/integration/test_trace.py` | 2 | сквозной trace ID |
| `tests/e2e/test_web.py` | 22 | вход, страницы, 403, CSRF, logout, CSP, статика |
| **Итого** | **189** | |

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

Это **локальная** проверка. На облачной VM тот же сценарий против loopback API дал 200/200 ok, p95 **180.8 мс**, p99 190.8 мс, 85.88 rps. Требование N02 — p95 ≤ 2 с при 10 пользователях — выполнено с большим запасом. Managed PostgreSQL и внешняя сеть не проверялись.

## 6. Restore drill (локально)

```bash
docker exec leadguard-pg createdb -U leadguard leadguard_restore_check
SOURCE_DSN='postgresql://leadguard:leadguard@127.0.0.1:55432/leadguard' \
TARGET_DSN='postgresql://leadguard:leadguard@127.0.0.1:55432/leadguard_restore_check' \
scripts/backup_check.sh
```

Фактический результат: dump SHA-256 `1bbbfb…8526`, контрольные count совпали (1000 leads, 1000 outbox, 894 attempts, 6 audit_logs, 9 checks, 3 companies, 1 document), `RESTORE VERIFIED`. Подробности — `docs/backup-restore.md`.

Облачный restore drill выполнен на VM с локальным PostgreSQL: count и SHA-256 совпали, RTO 1 с на 532 KB, артефакт ежедневного backup также восстановлен (`BACKUP_ARTIFACT_VERIFIED`). Off-site копия, WAL/PITR и RPO ≈ 1 мин настроены и проверены (`OFFSITE_RESTORE_VERIFIED`, `PITR_VERIFIED`); managed PostgreSQL не оплачивается — **BLOCKED/NOT RUN**.

## 7. Что не покрыто / NOT RUN

| Проверка | Статус | Причина |
|---|---|---|
| N02 в облаке | PASS | VM loopback: p95 180.8 мс, 200/200 |
| N03 обнаружение сбоя БД ≤10 мин | PASS (VM drill) | readiness 503, алерт firing ≤95 с |
| RPO/RTO на managed PostgreSQL | BLOCKED | нет кластера/бэкапов; локальный RTO 1 с на 532 KB |
| Off-site backup / WAL/PITR | PASS | ежедневная off-site копия (`OFFSITE_RESTORE_VERIFIED`) + непрерывный WAL и base backup, PITR проверен (`PITR_VERIFIED`, RPO ≈ 1 мин) |
| Публичный TLS/AutoSSH | PASS / BLOCKED | TLS выпущен и проверен `scripts/public_smoke.sh` 2026-12-01 (`docs/evidence/public-tls.md`); AutoSSH — только шаблон |
| Внешняя доставка алертов | PASS | `leadguard-alerts` (Telegram) + Cloud Function watchdog с таймером 5 мин наблюдает публичный `/health/ready` (`docs/evidence/external-watchdog.md`) |
| Реальная amoCRM | PASS (real account) | external integration; delivery `16828203` — `accepted:verified`; см. evidence §10 |
| S3-бэкенд документов | PASS | приватный бакет, ключи из Lockbox, сквозная загрузка/скачивание, анонимный доступ 403 (`docs/evidence/s3-documents.md`) |
| DataLens | PASS (ручное обновление) | 5 датасетов, 4 чарта, дашборд; плановое обновление невозможно — CSV перезагружается вручную (`docs/evidence/datalens-workbook.md`) |
| Monium | BLOCKED | в матрице F/N отсутствует, доступа нет |
| ZAP baseline | PASS | `FAIL-NEW: 0`, `WARN-NEW: 4` (информационные), `PASS: 64`; только публичная поверхность без аутентификации (`docs/evidence/zap-baseline.md`) |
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

Фактический прогон на GitHub: run `46718216883` (commit `d2e4f7e`) — `quality`, `terraform-format` и `docs` успешны.

### 8.1. CD

`.github/workflows/deploy.yml` запускается вручную или по тегу `v*` на self-hosted runner внутри VM. Runner работает под `ghrunner`, которому разрешён только root-owned `/usr/local/sbin/leadguard-deploy.sh`; SSH для GitHub не открывается. Деплой: fetch → `pip install -e .` → Alembic → restart `leadguard-*` → `smoke_test.py`.

Фактический прогон: run `46718263340`, release `d2e4f7e`, smoke `health/live`, `health/ready`, `login`, `api/leads`, `web/app`, `metrics` — все 200, `SMOKE TEST PASSED`. Подробности и ограничения — `docs/ci-cd.md` и `docs/evidence/ci-cd.md`.

## 9. Как добавить тест

1. Выбрать уровень: unit (без БД), integration (PostgreSQL), security, contract, e2e.
2. Использовать фикстуры `db`, `client`, `two_tenants`, `login_as`, `crm_emulator`.
3. Не обращаться к реальным CRM/облаку.
4. Для worker-изменений вызывать `db.expire_all()` перед повторным чтением ORM.
5. Проверить негативный сценарий и повтор.
6. Обновить `docs/acceptance.md`, если тест закрывает требование.
