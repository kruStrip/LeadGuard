# LeadGuard — протокол приёмочного прогона

**Дата:** 2026-12-01
**Окружение:** Linux, Python 3.14.0, PostgreSQL 17.12 (Docker `leadguard-pg`, `127.0.0.1:55432`), FastAPI 0.165, SQLAlchemy 2.1.9, Alembic 1.20.1, Terraform 1.9.8 (локальная проверка IaC).
**Ревизия:** рабочее дерево; история коммитов — в `git log`.
**Секреты:** в отчёт не включены; тестовые значения синтетические.

## 1. Качество кода

```text
$ .venv/bin/ruff check backend simulators tests functions scripts
All checks passed!

$ .venv/bin/mypy backend
Success: no issues found in 71 source files

$ .venv/bin/python -m compileall -q functions scripts
(no output; exit 0)
```

## 2. Тесты

```text
$ .venv/bin/python -m pytest
148 passed, 1 warning in 32.19s
```

Предупреждение: `StarletteDeprecationWarning` про `httpx` в `starlette.testclient`; не является ошибкой.

Фактический состав (collect):

| Файл | Тестов |
|---|---:|
| `tests/unit/test_diagnostics.py` | 12 |
| `tests/unit/test_agents.py` | 10 |
| `tests/security/test_tenant.py` | 7 |
| `tests/security/test_auth_csrf.py` | 7 |
| `tests/contract/test_crm_adapter.py` | 10 |
| `tests/integration/test_ingest_idempotency.py` | 8 |
| `tests/integration/test_leads_api.py` | 8 |
| `tests/integration/test_outbox.py` | 5 |
| `tests/integration/test_vertical_slice.py` | 3 |
| `tests/integration/test_recovery.py` | 8 |
| `tests/integration/test_retry.py` | 6 |
| `tests/integration/test_reconciliation.py` | 5 |
| `tests/integration/test_documents.py` | 9 |
| `tests/integration/test_checks.py` | 10 |
| `tests/integration/test_readiness.py` | 5 |
| `tests/integration/test_worker.py` | 5 |
| `tests/integration/test_source_simulator.py` | 6 |
| `tests/integration/test_trace.py` | 2 |
| `tests/e2e/test_web.py` | 22 |
| **Итого** | **148** |

## 3. Terraform

```text
$ terraform fmt -check -recursive infrastructure/terraform
(exit 0)

$ terraform validate
Success! The configuration is valid.
```

Terraform 1.9.8, провайдер `yandex-cloud/yandex` 0.257.0. `terraform plan`/`apply` не выполнялись.

## 4. Restore drill (локально)

```bash
docker exec leadguard-pg createdb -U leadguard leadguard_restore_check
SOURCE_DSN='postgresql://leadguard:leadguard@127.0.0.1:55432/leadguard' \
TARGET_DSN='postgresql://leadguard:leadguard@127.0.0.1:55432/leadguard_restore_check' \
scripts/backup_check.sh
```

```text
dump SHA-256: 1bbbfb565ef8fed61e42da8573c2321473f4229ce44d858cb11e9fb2f8248526
audit_logs,6
checks,9
companies,3
delivery_attempts,894
documents,1
leads,1000
outbox,1000
RESTORE VERIFIED: critical row counts match
```

Дефект, найденный в ходе drill: `scripts/backup_check.sh` использовал имя `audit_log` вместо `audit_logs`. Исправлено, повторный прогон успешен.

## 5. Нагрузочный тест (локально)

```bash
.venv/bin/python scripts/load_test.py \
  --base-url http://127.0.0.1:8080 --login admin \
  --password 'LeadGuard-demo-2026!' --requests 200 --concurrency 10
```

```text
requests: 200 ok, 0 failed
wall_seconds: 2.75
throughput_rps: 72.78
p50_ms: 108.5
p95_ms: 157.3
p99_ms: 191.4
mean_ms: 110.2
```

Это локальный результат, не облачный. N02 в целевом контуре — NOT RUN.

## 6. Smoke test

Приложение и эмулятор проверялись через E2E-тесты и локальный запуск; `scripts/smoke_test.py` рассчитан на работающий стенд и требует пароль. В рамках данного прогона E2E-набор (`tests/e2e/test_web.py`, 22 теста) покрывает health/UI/вход/страницы/CSRF. Отдельный smoke-прогон на облачном стенде — NOT RUN.

## 7. Матрица требований — итог

| ID | Статус | Доказательство / ограничение |
|---|---|---|
| F01 | PASS (локально) | API/UI заявок, 8 тестов leads API, E2E |
| F02 | PASS (локально) | ingest/outbox, 8+5 тестов, дубли/409 |
| F03 | PASS (локально) | trace/events, 2 теста + recovery |
| F04 | PASS (локально) | 12 unit-тестов диагностики |
| F05 | PASS (локально) | 8 recovery + 6 retry + 5 reconciliation |
| F06 | PASS (локально) | 7 tenant + 7 auth/CSRF + E2E RBAC |
| F07 | PASS (локально) | 9 documents, hash/quarantine/права |
| F08 | PASS (локально), BLOCKED (Cloud Function) | checks 10; функция не развёрнута |
| F09 | PASS (локально, deterministic), BLOCKED (DataLens) | agents 10 + analytics API; DataLens не подключён |
| F10 | PASS (локально drill), BLOCKED (облако) | restore drill; AutoSSH/облако не проверены |
| N01 | BLOCKED | IaC/конфиг готовы; публичный контур не развёрнут |
| N02 | NOT RUN (облако), локально p95 157 мс | нужен согласованный стенд |
| N03 | NOT RUN/BLOCKED | нет управляемого отказа/облачной БД |
| N04 | PASS (локально) | security-тесты, синтетика, ревизия |
| N05 | BLOCKED | бюджет/ресурсы не согласованы, расходов нет |

## 8. Ограничения и следующий прогон

1. Выполнить `terraform plan`/`apply` после явного согласования; проверить порты/TLS/AutoSSH.
2. Развернуть Cloud Function и проверить `database_external` при остановленной VM.
3. Провести restore drill на managed PostgreSQL, зафиксировать RPO/RTO.
4. Выполнить load test на целевом стенде, зафиксировать p95.
5. Подключить реальную amoCRM после получения тестового аккаунта/документации.
6. Снять фактические расходы и budget alerts.

До выполнения этих пунктов соответствующие статусы остаются `BLOCKED`/`NOT RUN`; они не выдаются за PASS.