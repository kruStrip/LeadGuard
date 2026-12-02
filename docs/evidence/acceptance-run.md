# LeadGuard — протокол приёмочного прогона

**Дата:** 2026-12-01
**Окружение (локально):** Linux, Python 3.14.0, PostgreSQL 17.12 (Docker `leadguard-pg`, `127.0.0.1:55432`), FastAPI 0.165, SQLAlchemy 2.1.9, Alembic 1.20.1, Terraform 1.9.8 (локальная проверка IaC).
**Окружение (облако):** Ubuntu 24.04.5, Python 3.12.3, PostgreSQL 16.15, ревизия `25cd41f`.
**Ревизия:** `25cd41f` на облачной VM (Telegram-нотификатор, redaction логов и исключение on-demand проверок из freshness-метрики); локальный прогон на том же дереве.
**Секреты:** в отчёт не включены; тестовые значения синтетические.
**Актуальность:** это исторический снимок прогона. Публичный TLS и production-режим были включены позже, 2026-12-01; актуальный протокол — `docs/evidence/public-tls.md`.

**Обновление 2026-12-02:** после этого прогона добавлены off-site backup и PITR (`OFFSITE_RESTORE_VERIFIED`, `PITR_VERIFIED`), внешний watchdog, S3-документы, DataLens и ZAP baseline; локальный набор вырос до **215 passed** на ревизии `0bbeb4f`, на текущей ревизии — **219 passed**. Сводная актуальная картина — `docs/acceptance.md`, `docs/PROGRESS.md`; строки F07/F08/F09/N01/N03 ниже отражают момент прогона, а не текущий статус.

## 1. Качество кода

```text
$ .venv/bin/ruff check backend simulators tests functions scripts
All checks passed!

$ .venv/bin/mypy backend
Success: no issues found in 73 source files

$ .venv/bin/python -m compileall -q functions scripts
(no output; exit 0)
```

## 2. Тесты

```text
$ .venv/bin/python -m pytest
189 passed, 1 warning in 75.41s
```

Это текущее локальное дерево с Telegram-нотификатором (Python 3.14). Предыдущая проверка на облачной VM:

```text
$ cd /opt/leadguard   # ревизия 939603e
$ sudo -u leadguard bash -lc 'set -a; . /etc/leadguard/leadguard-test.env; set +a; \
    .venv/bin/python -m pytest -o addopts="--strict-markers" -q'
150 passed, 1 warning in 88.26s (0:01:28)
```

После добавления amoCRM-адаптера полный прогон повторён на VM на ревизии `9e80688` (2026-12-01):

```text
$ TEST_DATABASE_URL='postgresql+psycopg://…@127.0.0.1:5432/leadguard_test' \
    .venv/bin/python -m pytest -o addopts="--strict-markers" -q
174 passed, 1 warning in 103.49s (0:01:43)
```

Текущая ревизия `25cd41f` с Telegram-нотификатором прогнана на той же VM против временной БД `leadguard_test`:

```text
$ TEST_DATABASE_URL='postgresql+psycopg://…@127.0.0.1:5432/leadguard_test' \
    .venv/bin/python -m pytest -o addopts="--strict-markers" -q
189 passed, 1 warning in 103.13s (0:01:43)
```

Прогон использовал временную БД `leadguard_test` (создана и удалена в ходе проверки) и не загружал production-env: боевая БД и токены не задействованы.

Предупреждение: `StarletteDeprecationWarning` про `httpx` в `starlette.testclient`; не является ошибкой. Новые тесты: `test_readiness` (метрики из общей БД) и `test_reconciliation_skips_when_no_crm_is_configured`.

Фактический состав (collect):

| Файл | Тестов |
|---|---:|
| `tests/unit/test_diagnostics.py` | 12 |
| `tests/unit/test_agents.py` | 10 |
| `tests/unit/test_telegram_alerts.py` | 15 |
| `tests/security/test_tenant.py` | 7 |
| `tests/security/test_auth_csrf.py` | 7 |
| `tests/contract/test_crm_adapter.py` | 10 |
| `tests/contract/test_amocrm_adapter.py` | 24 |
| `tests/integration/test_ingest_idempotency.py` | 8 |
| `tests/integration/test_leads_api.py` | 8 |
| `tests/integration/test_outbox.py` | 5 |
| `tests/integration/test_vertical_slice.py` | 3 |
| `tests/integration/test_recovery.py` | 8 |
| `tests/integration/test_retry.py` | 6 |
| `tests/integration/test_reconciliation.py` | 6 |
| `tests/integration/test_documents.py` | 9 |
| `tests/integration/test_checks.py` | 10 |
| `tests/integration/test_readiness.py` | 6 |
| `tests/integration/test_worker.py` | 5 |
| `tests/integration/test_source_simulator.py` | 6 |
| `tests/integration/test_trace.py` | 2 |
| `tests/e2e/test_web.py` | 22 |
| **Итого** | **189** |

Таблица соответствует текущей ревизии `25cd41f`; на VM эти 189 тестов пройдены за 103.13 с, локально — за 75.41 с. Ранее на `9e80688` с amoCRM было 174 теста (103.49 с), на `939603e` без amoCRM — 150 (88.26 с).

## 3. Terraform

```text
$ terraform fmt -check -recursive infrastructure/terraform
(exit 0)

$ terraform validate
Success! The configuration is valid.
```

Terraform 1.9.8, провайдер `yandex-cloud/yandex` 0.257.0. `terraform plan`/`apply` выполнены 2026-12-01; state хранится только локально и не коммитится.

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

Это локальный результат; облачный прогон на loopback VM также PASS (200/200, p95 180.8 мс) — см. §9.

## 6. Smoke test

Приложение и эмулятор проверялись через E2E-тесты и локальный запуск. Отдельный smoke-прогон на облачном стенде выполнен 2026-12-01 — результат в §9.

## 7. Матрица требований — итог

| ID | Статус | Доказательство / ограничение |
|---|---|---|
| F01 | PASS (локально) | API/UI заявок, 8 тестов leads API, E2E |
| F02 | PASS (локально) | ingest/outbox, 8+5 тестов, дубли/409 |
| F03 | PASS (локально) | trace/events, 2 теста + recovery |
| F04 | PASS (локально) | 12 unit-тестов диагностики |
| F05 | PASS (локально + VM drill) | 8 recovery + 6 retry + 6 reconciliation; аварийные учения на VM |
| F06 | PASS (локально) | 7 tenant + 7 auth/CSRF + E2E RBAC |
| F07 | PASS (локально), PASS (S3 в production) | 9 documents, hash/quarantine/права; сквозная загрузка/скачивание S3 (`docs/evidence/s3-documents.md`) |
| F08 | PASS (локально + внешний watchdog) | checks 10; Cloud Function watchdog + таймер 5 мин; отдельная `database_external` не развёрнута |
| F09 | PASS (BI/DataLens), PARTIAL (живой GigaChat) | agents 10 + analytics API; 4 датасета, 3 чарта, дашборд; CSV обновляется вручную |
| F10 | PASS (restore + auto backup + PITR), BLOCKED (AutoSSH) | restore drill, `BACKUP_ARTIFACT_VERIFIED`, `PITR_VERIFIED`; AutoSSH — только шаблон |
| N01 | PASS (документированное отклонение) | VM `fhm2662lthborus1eida`, 7 сервисов `active`, публичный TLS 80/443, API/БД/metrics — loopback |
| N02 | PASS (локально и облако) | локально p95 157.3 мс; VM p95 180.8 мс, 200/200 ok |
| N03 | PASS (drill) | readiness 503 через ~100 мс; алерты firing ≤95 с (DB) и ~3 мин (API); RTO 1 с на 532 KB |
| N04 | PASS (локально) | security-тесты, синтетика, ревизия |
| N05 | PASS | бюджет 3 999 ₽ (Active, 80%/100%), потребление 12,23 ₽ покрыто скидкой (−12,23 ₽, к оплате 0 ₽), грант 3 990 ₽ / 4 000 ₽ |
| O1 | PASS | pytest на VM, ревизия `25cd41f`: 189 passed (103.13 с), временная БД удалена |

## 8. Ограничения и следующий прогон

1. Managed PostgreSQL не оплачивается; на локальном PostgreSQL настроены off-site backup, непрерывная архивация WAL и PITR (`PITR_VERIFIED`, RPO ≈ 1 мин). RTO измерен на 532 KB синтетики.
2. Cloud Function watchdog развёрнута и проверяет публичный `/health/ready`; отдельная функция `database_external` с прямым SQL к loopback не делалась.
3. Реальная amoCRM подключена и проверена (§10); дубликат интеграции удалён 2026-12-01, тестовая сделка `16828203` оставлена по решению пользователя как доказательство.
4. Публичный TLS и production-режим применены 2026-12-01 (`docs/evidence/public-tls.md`); AutoSSH остаётся проверенным шаблоном и для публичного веба не нужен.
5. Alertmanager не установлен. Telegram-канал настроен (`leadguard-alerts`, см. §11) и проверен фактической доставкой; полный отказ VM наблюдается внешним watchdog в Cloud Functions (`docs/evidence/external-watchdog.md`).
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

Важно: RTO 1 с — измерение на маленькой синтетической БД, а не обещание для продового объёма. RPO при ежедневном dump не равен нулю: всё, что записано после дампа, потеряется (до 24 ч). Managed PostgreSQL, непрерывная архивация WAL и off-site копии не настраивались.

### Автоматический backup (VM)

Установлены `/usr/local/sbin/leadguard-backup.sh`, `leadguard-backup.service`, `leadguard-backup.timer` и tmpfiles-правило для `/var/backups/leadguard` (0700 root:root). Расписание — ежедневно `03:30 UTC`, retention 14 дней, следующий запуск `2026-12-02 03:35:52 UTC` (с учётом randomized delay).

```text
next run (recorded): Tue 2026-12-02 03:35:52 UTC
$ sudo /usr/local/sbin/leadguard-backup.sh
backup ok: file=/var/backups/leadguard/leadguard-<stamp>.dump
  size_bytes=549995
  sha256=a666d4bb5fa1e67e299b3ef1d24235cda8cc2695cae1bf69f03172b7f22fabe7
  retention_days=14
```

Артефакт восстановлен во временную БД: 1000 заявок совпали, `BACKUP_ARTIFACT_VERIFIED`. Копия лежит на той же VM — это защита от ошибки оператора/миграции, но не от потери диска.

### Аварийные учения (VM)

```text
PostgreSQL stop   14:18:35Z
  /health/ready   503 через ~100 мс, /health/live остался 200
  recovery        14:18:38Z (~50 мс), все сервисы active

API stop          14:35:15Z → 14:38:10Z
  LeadGuardApiDown  firing, восстановление 14:38:12Z

PostgreSQL stop   14:39:05Z → 14:40:40Z
  /health/ready    503
  LeadGuardDatabaseMetricFailed firing, восстановление 14:40:42Z
```

Оба алерта после восстановления вернулись в `inactive`. Единственный оставшийся `firing` — честный seeded-алерт `LeadGuardOpenSev1Incident` об открытом SEV1-инциденте, а не сбой инфраструктуры.

### Мониторинг (VM)

```text
$ systemctl is-active prometheus prometheus-node-exporter prometheus-blackbox-exporter
active active active
$ sudo ss -lntp | grep -E ':(9090|9100|9115)\b'
127.0.0.1:9090  prometheus
127.0.0.1:9100  node_exporter
127.0.0.1:9115  blackbox_exporter
```

Все четыре scrape-target `up`; правила загружены. Alertmanager не устанавливался; `leadguard-alerts` доставляет firing/recovery в Telegram (см. §11), доступ к Prometheus — через SSH-туннель на `127.0.0.1:9090`. Метрики воркеров/сверки считаются из общей БД, поэтому не зависят от процесса, который отдаёт `/metrics`.

`leadguard_check_freshness_seconds` публикуется только для периодических проверок из `CHECK_CATALOG`. Проверка `integration_connection` выполняется по кнопке «Проверить подключение», а не воркером; поэтому её возраст больше не попадает в метрику и не поднимает ложный `LeadGuardCheckStale`. Исправление вошло в релиз `25cd41f`: после развёртывания серия `check_type="integration_connection"` исчезла из `/metrics`, `LeadGuardCheckStale` перешёл в `inactive`, а в состоянии нотификатора остался только честный `LeadGuardOpenSev1Incident`.

### Контролируемый релиз и исправление сверки

Код доставляется в `/srv/leadguard.git` → `/opt/leadguard`; релиз `939603e` выполнен `scripts/deploy.sh master --yes` с обязательным `SMOKE_PASSWORD`, миграцией отдельной ролью и smoke-тестом (все 200, `SMOKE TEST PASSED`).

В ходе проверки найдены и исправлены две эксплуатационные ошибки:

1. Воркер сверки падал каждые 300 с с `ConfigurationError: CRM emulator is disabled in this environment`, потому что все seed-интеграции — `emulator`, а `CRM_EMULATOR_ENABLED=false`. Теперь сверка пропускает интеграции, для которых нельзя построить рабочий адаптер, и завершает цикл предупреждением `reconciliation skipped: no usable CRM integration is configured` вместо аварии.
2. Heartbeat воркера с длинным интервалом обновлялся только раз в цикл (300 с), из-за чего алерт `LeadGuardWorkerStale` мог ложно срабатывать. Теперь ожидание разбито на шаги и heartbeat пишется каждые `WORKER_HEARTBEAT_SECONDS` (30 с); после релиза возраст heartbeat ≈ 20 с.

### Расходы

```text
billing account  <redacted: не публикуется в Git>
budget           LeadGuard monthly limit 3999 RUB (<budget-id>), 80%/100%, Active,
                 период месяц, 01.12.2026–31.12.2027, текущее 0 ₽ / 3 999 ₽
consumption      12,23 ₽ за текущий период (консоль, 2026-12-01)
discount        -12,23 ₽, к оплате 0,00 ₽ (покрыто грантом)
grant            3 990 ₽ / 4 000 ₽, 21.11.2026–20.01.2027
estimate         2 994,85 ₽/мес при тарифах с НДС
```

В детализации того же облака есть потребление вне LeadGuard — SpeechKit, 5 запросов на 1,16 ₽. Оно покрыто тем же грантом; при расчёте запаса это учтено как небольшое, но реальное совместное потребление.

Расчёт: 2 vCPU × 1,24 ₽/ч × 720 = 1 785,60 ₽; 4 GB × 0,33 ₽/GB·ч × 720 = 950,40 ₽; 20 GB HDD × 0,0048 ₽/GB·ч × 720 = 69,12 ₽; IP 0,26352 ₽/ч × 720 = 189,73 ₽.

### Что этот прогон не подтверждает

- Публичный TLS, домен, AutoSSH и production-режим (`APP_ENV=production`): не настроены; есть только не применённые шаблоны.
- Managed PostgreSQL, Object Storage, Cloud Function, Lockbox, DataLens, Monium: не создавались.
- Managed-backup/WAL, RPO near-zero и RTO для продового объёма: не подтверждены; измеренный RTO 1 с относится к 532 KB синтетики, ежедневный RPO — до 24 ч.
- Реальная amoCRM: подключена и проверена доставкой и сверкой; полный API amoCRM и другие CRM не покрыты.
- Внешняя доставка алертов: Alertmanager нет; Telegram-канал настроен и проверен, но полный отказ VM/сети снаружи не наблюдается.

## 10. Реальная amoCRM (2026-12-01, ревизия `21c795e`)

Подключение выполнено через внешнюю интеграцию amoCRM (API, без JS-виджета) и долгоживущий токен. Токен, client secret и адрес почты в отчёт не включены.

### Интеграция и доступ

```text
интеграция        LeadGuard (external, API only)
ID интеграции     77f42f2c-8ae0-4f30-ab31-0bbef3714af7
scope             Доступ к данным аккаунта
redirect URI      https://meowk.amocrm.ru/
токен             долгоживущий, срок до 01.12.2027
хранение          /etc/leadguard/leadguard.env, 0640 root:leadguard
                  только 4 строки CRM_AMOCRM_*; вне Git и логов
```

Проверка токена и аккаунта:

```text
GET https://meowk.amocrm.ru/api/v4/account
→ 200, id 32177746, subdomain meowk, currency RUB
```

В amo-market после настройки оставались две записи `LeadGuard`: рабочая `77f42f2c-…` и дубликат `19692b11-4435-45ad-8241-01d80a1080dd` без токена. Дубликат удалён 2026-12-01 через «Редактировать → Удалить интеграцию»; после удаления в списке осталась одна запись, а `check_connection` рабочей интеграции вернул `verified`, HTTP 200.

### Пилотный tenant в LeadGuard

```text
company      Учим Химию            bdcc7054-bb23-451f-80e3-976878a2a017
source       amoCRM: воронка LeadGuard  2e0c4afe-6127-4cf9-9c8a-17b70eb59a9d
integration  amoCRM → LeadGuard    82ef424f-cbea-4be1-8b77-0a36b28d72cc
config       base_url=https://meowk.amocrm.ru, pipeline_id=11555110, status_id=90435186
mapping      name/amount/comment/phone/email
```

`check_connection()` из процесса на VM:

```text
kind verified  http 200  detail connection ok
```

### Синтетическая доставка

Подписанное событие отправлено через штатный `ingest_event` (не прямой вызов CRM):

```text
trace_id   534563b55c814bab8ace9a91fafa9888
lead_id    1ac71daf-8ce9-4ea8-92f8-62e8e6a9d334
ingest     outcome accepted, status RECEIVED
delivery   status DELIVERED, attempt_count 1, crm_id 16828203
attempt    outcome accepted:verified, http_code 200
response   {"create": {"lead_id": "16828203", ...},
            "verify": {}, "verify_detail": "lead, trace marker and mapped fields verified"}
outbox     status DONE, attempts 1
```

Независимая проверка через API amoCRM (вне приложения):

```text
GET /api/v4/leads/16828203        → 200
  name        LeadGuard: проверка доставки [LG534563b55c814bab8ace9a91fafa9888]
  price       1500
  pipeline    11555110 (LeadGuard)
  status      90435186 (Первичный контакт)

GET /api/v4/leads/16828203/notes  → 200, 1 note
  LeadGuard trace: 534563b55c814bab8ace9a91fafa9888
  Телефон: +7 900 000-00-00
  Email: test@example.invalid
  Комментарий: Синтетическая заявка LeadGuard для проверки интеграции amoCRM. Можно удалить.
```

Сделка `16828203` — тестовая. Пользователь решил оставить её в воронке как доказательство доставки; удаление не выполнялось. Повторная проверка после удаления дубликата интеграции (2026-12-01): `GET /api/v4/leads/16828203` → 200, `pipeline_id=11555110`, `status_id=90435186`, `price=1500`.

### Что этот раздел не подтверждает

- Полный API amoCRM: покрыты только `account`, `leads` (create/get/search) и `notes`.
- Вебхуки, OAuth-refresh, лимиты высоких нагрузок и поведение production-аккаунта: не проверялись.
- Вторая CRM: не подключалась.
- Токен и платёжные/персональные данные в Git и отчёт не попадают.

## 11. Telegram-алерты (2026-12-01)

Alertmanager не устанавливался. Вместо него `leadguard-alerts.service` каждые 30 с читает `http://127.0.0.1:9090/api/v1/alerts` и отправляет одно сообщение на переход `firing` → `recovery`. Состояние хранится в `/var/lib/leadguard/telegram-alerts.json` (0600, `leadguard:leadguard`); сообщение повторяется на следующем опросе, пока Telegram не подтвердит `ok=true`.

```text
$ systemctl is-enabled leadguard-alerts && systemctl is-active leadguard-alerts
enabled
active
$ sudo stat -c '%a %U:%G %n' /etc/leadguard/alerting.env /var/lib/leadguard/telegram-alerts.json
640 root:leadguard /etc/leadguard/alerting.env
600 leadguard:leadguard /var/lib/leadguard/telegram-alerts.json
$ sudo journalctl -u leadguard-alerts -n 3 --no-pager
... INFO leadguard.telegram_alerts: checked 1 alerts, sent 0 messages
```

Фактическая доставка:

- тестовое сообщение — Telegram API вернул `ok: true`, `message_id: 2`;
- baseline при первом запуске — одно сообщение со списком активных firing-алертов;
- после релиза `25cd41f` состояние содержит только `LeadGuardOpenSev1Incident`; `LeadGuardCheckStale` ушёл в `inactive` вместе с исключением on-demand проверки `integration_connection`, и нотификатор отправил одно recovery-сообщение;
- после последующих опросов — `sent 0 messages`, то есть повторной отправки без смены состояния нет.

Особенность сети: DNS-адрес `api.telegram.org` (`149.154.166.110`) с этой VM не отвечает, рабочий edge-адрес — `149.154.167.220`. Клиент соединяется с закреплённым IP, но отправляет `Host: api.telegram.org` и SNI, поэтому TLS-проверка остаётся включённой. Адрес задаётся `TELEGRAM_API_IP` и может измениться у Telegram.

Логи: `httpx`/`httpcore` переведены в `WARNING`, а фильтр вырезает шаблон `bot<digits>:<secret>` из любого сообщения. Проверено журналом после перезапуска: строк `HTTP Request ... bot...` нет. Токен хранится только в `/etc/leadguard/alerting.env`; в Git его нет.

### Ротация токена

При отладке нотификатора токен попал в журнал. Журнал выгружен в `/root/leadguard-journal-20261201.txt` (`0600`, root), токен в выгрузке заменён на `<redacted>`, live-журнал очищен; поиск по шаблону `bot<digits>:<secret>` даёт 0 совпадений. В Git и рабочем дереве токена нет.

2026-12-01 в 17:22 UTC пользователь отозвал старый токен в BotFather и установил новый через `sudo /opt/leadguard/scripts/set_telegram_token.sh`: ввод скрыт, файл обновлён атомарно, сервис перезапущен.

```text
$ systemctl is-active leadguard-alerts
active
$ sudo stat -c '%a %U:%G %n' /etc/leadguard/alerting.env
640 root:leadguard /etc/leadguard/alerting.env
$ sudo -u leadguard bash -c 'set -a; . /etc/leadguard/alerting.env; set +a; \
    exec /opt/leadguard/.venv/bin/python -m app.modules.notifications.telegram --test-message'
... INFO leadguard.telegram_alerts: test message delivered
exit 0
$ sudo sh -c 'journalctl -u leadguard-alerts --no-pager | grep -cE "[0-9]{6,}:[A-Za-z0-9_-]{20,}"'
0
```

Состояние нотификатора после ротации сохранилось: один `LeadGuardOpenSev1Incident`, повторных сообщений без смены состояния нет. Сам старый токен на отказ не проверялся, потому что он нигде не сохраняется; факт отзыва подтверждён пользователем.

### Что этот раздел не подтверждает

- Полный отказ VM, диска или сети: нотификатор живёт на той же VM и не сможет сообщить о собственной недоступности; внешнего наблюдателя нет.
- Гарантию exactly-once: доставка at-least-once, возможен повтор после сбоя между ответом Telegram и записью состояния.
- Windows/Linux-агент, SMS и другие каналы: не настраивались.