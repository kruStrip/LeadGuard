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

Приложение и эмулятор проверялись через E2E-тесты и локальный запуск. Отдельный smoke-прогон на облачном стенде выполнен 2026-12-01 — результат в §9.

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
| N01 | PASS (облачный стенд) | VM `fhm2662lthborus1eida`, 5 сервисов `active`, smoke PASS; публичный TLS не заявлен |
| N02 | NOT RUN (облако), локально p95 157 мс | облачный load test не выполнялся |
| N03 | NOT RUN/BLOCKED | нет управляемого отказа/облачной БД |
| N04 | PASS (локально) | security-тесты, синтетика, ревизия |
| N05 | PASS | бюджет 3 999 ₽, алерт активен, расход 1,82 ₽, грант 3 998 ₽ |

## 8. Ограничения и следующий прогон

1. Выполнить облачный load test (`scripts/load_test.py`) и зафиксировать p95.
2. Провести restore drill на облачном контуре (локальный PostgreSQL) и зафиксировать RPO/RTO; managed PostgreSQL не создавался.
3. Развернуть Cloud Function и проверить `database_external` при остановленной VM.
4. Подключить реальную amoCRM после получения тестового аккаунта/документации.
5. Настроить AutoSSH и публичный TLS, если потребуется контур вне SSH-туннеля; в production-режиме нужен `APP_COOKIE_SECURE=true`.
6. Контролировать остаток гранта (до 20.01.2027) и потребление.

До выполнения этих пунктов соответствующие статусы остаются `BLOCKED`/`NOT RUN`; они не выдаются за PASS.

## 9. Облачный контур (2026-12-01)

### Ресурсы

```text
cloud     b1gvtmpvv0ajk9hqm57t
folder    b1g1dkpiqk5a1e82n84t
network   enpu48rcgkfaqqheh94h  leadguard-vpc 10.42.0.0/16
subnet    e9b7c2h1rlhbt3s8k8tm  leadguard-app-a 10.42.10.0/24
subnet    e9bo9g4adh7h153etta7  leadguard-db-a  10.42.20.0/24
sg        enp7vuheoq7c254c6bfl  ingress 22/trusted, 6432/app-subnet; egress 443/53/123
vm        fhm2662lthborus1eida  leadguard-app-a, RUNNING, ru-central1-a
disk      fhml3nr285svuu7it4l9  network-hdd, 20 GB
public ip 84.201.175.109
```

`terraform plan` до apply: `5 to add, 0 to change, 0 to destroy`. Первый запуск с 30 GB SSD завершился ошибкой квоты `network-ssd` (лимит 10 GiB на зону); после перехода на 20 GB HDD применены 5 ресурсов.

### Квоты, которые ограничили конфигурацию

```text
compute.instanceCores.count.ru-central1-a   limit 2   usage 0
compute.ssdDisks.size.ru-central1-a         limit 10 GiB
compute.hddDisks.size.ru-central1-a         limit 20 GiB
```

### Проверки на VM

```text
Ubuntu 24.04.5 LTS, Python 3.12.3, PostgreSQL 16.15, Nginx 1.24.0
systemctl is-active leadguard-api leadguard-publisher leadguard-delivery \
  leadguard-reconcile leadguard-checks
→ active active active active active

health/live: 200
health/ready: 200
login: 200
api/leads: 200
web/app: 200
metrics: 200
SMOKE TEST PASSED

ss -lntp:
127.0.0.1:80    nginx
127.0.0.1:8000  python (uvicorn)
127.0.0.1:5432  postgres
```

Доступ с рабочей станции:

```bash
ssh -i <private-key> -N -L 18080:127.0.0.1:80 ubuntu@84.201.175.109
curl -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18080/health/live
→ 200
```

Публичные порты 80/443/5432/8000 не разрешены security group; попытки подключения извне не проходят. Внутри VM Nginx слушает только loopback (после `systemctl restart nginx`; одного `reload` было недостаточно, пока старый master держал `0.0.0.0:80`).

### Load test и restore drill на VM (2026-12-01)

Load test выполнен на самой VM против loopback API, чтобы исключить влияние SSH-туннеля и внешней сети:

```text
cd /opt/leadguard
.venv/bin/python scripts/load_test.py --base-url http://127.0.0.1:8000 \
  --login admin --requests 200 --concurrency 10

requests:        200 ok, 0 failed
wall_seconds:    2.33
throughput_rps:  85.88
p50_ms:          93.6
p95_ms:          180.8
p99_ms:          190.8
mean_ms:         95.4
```

Restore drill выполнен на локальном PostgreSQL VM с реальными данными стенда (1000 заявок). Целевая БД `leadguard_restore` создавалась пустой, после проверки удалена:

```text
SOURCE_DSN  postgresql://leadguard_migrate:***@127.0.0.1:5432/leadguard
TARGET_DSN  postgresql://leadguard_migrate:***@127.0.0.1:5432/leadguard_restore
dump        532 KB, SHA-256 e3c77f086e187837e4ffd9f420c1e4160423108355816cd8560d0847b670dfea

leads 1000, outbox 1000, delivery_attempts 894, documents 1,
checks 81, audit_logs 3, companies 3
→ source и restored совпали
RESTORE VERIFIED: critical row counts match
RTO: 1 с (для 532 KB синтетических данных; не переносится на прод)
RPO: равен моменту снятия dump (ручной режим, без WAL/архивации)
```

Важно: RTO 1 с — измерение на маленькой синтетической БД, а не обещание для продового объёма. RPO при ручном dump не равен нулю: всё, что записано после дампа, потеряется. Managed PostgreSQL, непрерывная архивация WAL и автоматические бэкапы не настраивались.

### Расходы

```text
billing account  dn2cwej4nar2ejuuirsb (account-rigel-1469)
budget           LeadGuard monthly limit 3999 RUB (dn2t01neai8evao3rvde), 80%/100%, Active
consumption      1,82 ₽ за 30 дней (консоль, 2026-12-01)
grant            3 998 ₽ / 4 000 ₽, до 20.01.2027
estimate         2 994,85 ₽/мес при тарифах с НДС
```

Расчёт: 2 vCPU × 1,24 ₽/ч × 720 = 1 785,60 ₽; 4 GB × 0,33 ₽/GB·ч × 720 = 950,40 ₽; 20 GB HDD × 0,0048 ₽/GB·ч × 720 = 69,12 ₽; IP 0,26352 ₽/ч × 720 = 189,73 ₽.

### Что этот прогон не подтверждает

- Публичный TLS, домен, AutoSSH и production-режим (`APP_ENV=production`): не настроены.
- Managed PostgreSQL, Object Storage, Cloud Function, Lockbox, DataLens, Monium: не создавались.
- Managed-backup/WAL, RPO near-zero и RTO для продового объёма: не подтверждены; измеренный RTO 1 с относится к 532 KB синтетики.
- Реальная amoCRM: недоступна.