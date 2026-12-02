# LeadGuard

[![CI](https://github.com/kruStrip/LeadGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/kruStrip/LeadGuard/actions/workflows/ci.yml)
[![Deploy](https://github.com/kruStrip/LeadGuard/actions/workflows/deploy.yml/badge.svg)](https://github.com/kruStrip/LeadGuard/actions/workflows/deploy.yml)

**Контроль надёжности передачи заявок из источников в CRM.**

LeadGuard — учебно-практический B2B-сервис, который отвечает на три вопроса эксплуатации интеграций:

1. Заявка действительно **принята**?
2. Она действительно **доставлена** в CRM?
3. Если что-то сломалось — **что именно известно**, а что является только гипотезой?

Система не обещает «100% доставку» и не выдаёт HTTP 2xx за доказательство записи в CRM. Она фиксирует факты, сверяет результат с CRM и позволяет безопасно восстановить доставку без слепых повторов.

**Публичный демо-стенд:** <https://leadguard.kotelnikova-ek.ru/app> — вход `owner` / `LeadGuard-demo-2026!` (синтетические данные). TLS-протокол и ограничения — в `docs/evidence/public-tls.md`.

## Что реализовано

| Блок | Возможности |
|---|---|
| Приём заявок | Подписанный HMAC-запрос источника, timestamp-окно, лимит частоты, идемпотентность по `(company_id, integration_id, source_event_id)`, защита payload-hash |
| Надёжность | Атомарные `leads + outbox` в PostgreSQL, transactional outbox, lease и `FOR UPDATE SKIP LOCKED`, безопасные повторы |
| CRM | Контракт адаптера, классификация ошибок, учебный CRM-эмулятор со всеми режимами отказа, включая timeout-after-create |
| Сверка | `confirmed / mismatch / missing / unavailable / stale`; неопределённый исход никогда не превращается в успех |
| Диагностика | Rule-based факты и гипотезы для 401/403/400/429/5xx/timeout/2xx-без-записи, fingerprint и группировка инцидентов |
| Восстановление | Single/bulk retry с RBAC, предусловиями, dry-run и аудитом; запрет слепого повтора после неопределённого вызова |
| Интерфейс | Server-rendered Jinja2: вход, обзор, заявки, источники, интеграции, инциденты, мониторинг, аналитика, документы, AI-чат, организация, аудит, демо-лаборатория |
| Документы | Production S3-бэкенд (приватный бакет, ключи из Lockbox), версии, quarantine → accepted/rejected, структурные проверки, hash и права доступа |
| Наблюдаемость | JSON-логи с request/trace ID, `/metrics` Prometheus, heartbeat воркеров, freshness проверок, алерты и дашборд |
| BI | SQL-представления и API-аналитика с явным контролем знаменателей |
| AI | Пять фиксированных ролей с read-only tenant-scoped инструментами; детерминированный адаптер по умолчанию |
| Инфраструктура | Terraform для Yandex Cloud (без автоматического `apply`), systemd, Nginx, автоматический backup с off-site копией, Prometheus на VM, deploy-скрипт, CI/CD, runbooks |
| Тесты | 219 тестов на реальном PostgreSQL: unit, integration, contract, security, E2E; 219 passed локально, 189 на VM (исторический прогон 174 на `9e80688`) |

## Стек

Python 3.12+ (локально проверено на 3.14), FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 17, Pydantic 2, Jinja2, Argon2id, Prometheus, httpx, Terraform, systemd, Nginx.

SQLite **не поддерживается**: PostgreSQL является источником истины, а тесты выполняются на реальной СУБД.

## Быстрый старт

### 1. PostgreSQL

```bash
docker run --name leadguard-pg \
  -e POSTGRES_USER=leadguard \
  -e POSTGRES_PASSWORD=leadguard \
  -e POSTGRES_DB=leadguard \
  -p 55432:5432 -d postgres:17
docker exec leadguard-pg createdb -U leadguard leadguard_test
```

Если контейнер уже создан: `docker start leadguard-pg`.

### 2. Окружение

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
```

`.env` содержит только локальные значения. Реальные секреты в Git не попадают; production использует `env:`/Lockbox-ссылки.

### 3. Миграции и синтетические данные

```bash
.venv/bin/python -m app.cli migrate
.venv/bin/python -m app.cli seed --force --leads 200
```

Seed создаёт 3 компании, 9 пользователей, 5 источников и 1000 синтетических заявок. Повторный запуск без `--force` идемпотентно пропускается.

### 4. CRM-эмулятор и приложение

```bash
# терминал 1
.venv/bin/python -m uvicorn simulators.crm_emulator:app --host 127.0.0.1 --port 8100

# терминал 2
.venv/bin/python -m app.cli serve --host 127.0.0.1 --port 8080
```

Откройте <http://127.0.0.1:8080/app>.

Демонстрационные пользователи (пароль `LeadGuard-demo-2026!`):

| Логин | Роль |
|---|---|
| `admin` | владелец + платформенный администратор |
| `owner` | владелец компании |
| `support` | сопровождение |
| `engineer` | техник |
| `analyst` | аналитик |
| `security` | информационная безопасность |
| `owner2`, `engineer2`, `owner3` | вторая и третья компании (проверка изоляции) |

### 5. Воркеры

```bash
.venv/bin/python -m app.cli worker all
```

Или отдельно: `publisher`, `delivery`, `checks`, `reconcile`. Для отладки — `--once`.

### 6. Симулятор источника

```bash
.venv/bin/python -m app.cli source-secret <source-id>
.venv/bin/python -m simulators.source_simulator \
  --source-id <source-id> --secret '<secret>' --count 20 --interval 0.2
```

Режимы `--fault bad_signature|stale_timestamp|duplicate|conflict|bad_payload|bad_json|rate_limit` воспроизводят аварии.

## Проверки

```bash
.venv/bin/ruff check backend simulators tests functions scripts
.venv/bin/mypy backend
.venv/bin/python -m pytest
```

Фактический результат текущей ревизии: **219 passed** локально (Python 3.14); на облачной VM последний полный прогон — 189 passed за 103.13 с (Python 3.12.3, ревизия `25cd41f`, временная тестовая БД), на `21c795e` локально — 174, на `9e80688` — 174. Ruff и mypy без замечаний. Отдельно выполнен ZAP baseline по публичному стенду: `FAIL-NEW: 0`, `PASS: 64` (`docs/evidence/zap-baseline.md`). Подробности — в [`docs/testing.md`](docs/testing.md) и [`docs/evidence/acceptance-run.md`](docs/evidence/acceptance-run.md).

## CI/CD

- **CI** (`.github/workflows/ci.yml`) на каждый push и pull request: ruff, mypy, compileall, pytest на PostgreSQL 17, `terraform fmt -check` и проверка обязательных документов.
- **CD** (`.github/workflows/deploy.yml`) — вручную (`workflow_dispatch`) или по тегу `v*`: self-hosted runner внутри VM выполняет `deploy.sh` (fetch → migrate → restart → smoke). SSH для GitHub не открывается, ключи в секретах не хранятся.

Подробности, установка раннера и откат — в [`docs/ci-cd.md`](docs/ci-cd.md).

## Структура репозитория

```text
backend/app/            FastAPI, доменные модули, адаптеры, воркеры, web UI
backend/app/web/        Jinja2-шаблоны и статические файлы
migrations/             Alembic
simulators/             CRM-эмулятор и симулятор источника
tests/                  unit / integration / contract / security / e2e
infrastructure/         Terraform, systemd, Nginx
monitoring/             Prometheus, алерты, дашборд
functions/              независимая Cloud Function проверки БД
scripts/                deploy, backup drill, smoke, load test
docs/                   требования, архитектура, ADR, runbooks, приёмка
```

## Документация

- [Требования](docs/requirements.md) · [Архитектура](docs/architecture.md) · [Модель данных](docs/data-model.md) · [Безопасность](docs/security.md)
- [ADRs](docs/adr/) · [Backlog](docs/backlog.md) · [Приёмка](docs/acceptance.md) · [Прогресс](docs/PROGRESS.md)
- [Развёртывание](docs/deployment.md) · [CI/CD](docs/ci-cd.md) · [Эксплуатация](docs/operations.md) · [Backup/restore](docs/backup-restore.md) · [Runbook восстановления](docs/runbooks/restore.md)
- [API](docs/api.md) · [Тестирование](docs/testing.md) · [Демонстрация](docs/demo.md) · [Презентация](docs/presentation.md) · [Расходы](docs/costs.md) · [Hardening](docs/security-hardening.md)
- [Внешний watchdog](docs/watchdog.md) · [Evidence: watchdog](docs/evidence/external-watchdog.md) · [Evidence: PITR](docs/evidence/pitr.md)
- [DataLens и CSV-снимок](docs/datalens.md) · [Evidence: DataLens](docs/evidence/datalens-workbook.md) · [Evidence: CSV-снимок](docs/evidence/datalens-snapshot.md) · [Evidence: S3](docs/evidence/s3-documents.md) · [Evidence: ZAP](docs/evidence/zap-baseline.md)

## Границы и честный статус

- **amoCRM подключена и проверена**: внешняя интеграция с долгоживущим токеном; синтетическая сделка `16828203` доставлена в воронку `LeadGuard` и сверена (`accepted:verified`, HTTP 200). Покрыты только используемые ресурсы API (account/leads/notes); полный API amoCRM и вебхуки не заявляются. Для локальной демонстрации без внешней CRM остаётся эмулятор.
- **Yandex Cloud развёрнут 2026-12-01**: одна VM (2 vCPU / 4 GB / 20 GB HDD) с локальным PostgreSQL, Nginx, Prometheus и семью постоянными systemd-сервисами плюс oneshot `leadguard-secrets`. SSH доступен только из доверенного CIDR, API/PostgreSQL/metrics — на loopback; публично открыты только 80/443 для демо-домена (осознанное отклонение от N01). Публичный веб работает по HTTPS (`APP_ENV=production`, Secure-cookie), сертификат Let's Encrypt — до 2027-03-01. Managed PostgreSQL не создавался. Фактические расходы и бюджет — в `docs/costs.md`.
- **Backup и мониторинг**: ежедневный `pg_dump` по таймеру (03:30 UTC, 14 дней, артефакт проверен восстановлением) плюс off-site копия в приватный bucket Object Storage (30 дней, ключи из Lockbox, восстановление из копии проверено — `OFFSITE_RESTORE_VERIFIED`). Добавлены непрерывное WAL-архивирование (`pg_receivewal` + выгрузка раз в минуту) и ежедневный `pg_basebackup`; PITR проверен (`PITR_VERIFIED`, RPO ≈ 1 мин) — `docs/evidence/pitr.md`. Prometheus/node/blackbox на loopback. Alertmanager нет; `leadguard-alerts` отправляет firing/recovery в Telegram, а внешний watchdog в Cloud Functions (`leadguard-watchdog`, таймер 5 мин) наблюдает полный отказ VM снаружи — `docs/evidence/external-watchdog.md`.
- **Load test и restore drill** выполнены локально и на облачной VM (load p95 180.8 мс; restore counts/SHA-256 совпали, RTO 1 с на 532 KB). Отказ API/БД проверен: readiness 503, алерты `firing` и recovery. RPO продового объёма снижен до ≈ 1 мин через WAL/PITR; managed PostgreSQL и RPO near-zero на managed не подтверждены (managed не оплачивается).
- **Публичный TLS включён и проверен 2026-12-01**: A-запись `leadguard.kotelnikova-ek.ru`, сертификат Let's Encrypt, TLS 1.2/1.3, HSTS, redirect 80→443, `/metrics` публично отдаёт 404. `scripts/public_smoke.sh` — `PUBLIC SMOKE TEST PASSED`; протокол — `docs/evidence/public-tls.md`. AutoSSH остаётся шаблоном без включения (autossh не установлен), но его правила проверены обычным `ssh -N` — 200 на health/live, health/ready и Prometheus; для публичного веба не нужен.
- **S3-бэкенд документов и DataLens:** production использует приватный бакет Object Storage (`STORAGE_BACKEND=s3`, ключи только в Lockbox, анонимный доступ → 403), сквозная загрузка/скачивание проверены — `docs/evidence/s3-documents.md`. DataLens подключён без платёжного аккаунта (15-дневный триал, затем одно бесплатное место): 5 датасетов (включая `LeadGuard security`), 4 чарта и дашборд «LeadGuard — доставка лидов» — `docs/evidence/datalens-workbook.md`. Ручное обновление проверено 2026-12-02: шесть CSV (включая `security.csv`) заменены через **Заменить**, дашборд пересчитан (394 лида, 306 доставлено, 77,7%) — `docs/evidence/datalens-dashboard-2026-12-02.png`. Плановое обновление невозможно (Yandex Query отключён, у Files-коннектора нет API/расписания), CSV перезагружается вручную; живой коннект к loopback-PostgreSQL не используется.
- **AI-агенты:** пять ролей с read-only tenant-scoped инструментами; детерминированный адаптер и живой GigaChat (`GigaChat-2`, Russian Trusted Root CA, egress 9443) проверены (`docs/evidence/gigachat-live.md`).
- Одна ВМ — осознанное ограничение учебного контура; HA/SLA не заявляются.
- AI-адаптер по умолчанию детерминированный; облачная модель может только пересказывать уже проверенные результаты инструментов.
- Юридическое соответствие 152-ФЗ не заявляется: используются только синтетические данные, для коммерческого контура нужна отдельная правовая оценка.

## Лицензия и назначение

Проект создан как учебный/портфолио-проект с архитектурой, пригодной для дальнейшей коммерциализации после пилота, правовой оценки и подключения реальной CRM.
