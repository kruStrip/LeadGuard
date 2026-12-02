# LeadGuard — журнал прогресса

**Дата среза:** 2026-12-02
**Репозиторий:** `/home/kate/LeadGuard`
**Локальная ревизия:** текущая (`git log -1`); сдаточные артефакты — `7ed415c` (история — в `git log`)
**Окружение проверок:** Linux, Python 3.14.0 локально и 3.12.3 на VM, PostgreSQL 17 (Docker) и 16.15 (VM), FastAPI 0.165, SQLAlchemy 2.1.9, Alembic 1.20.1.

## Сводка по этапам

| Этап | Содержание | Статус | Ключевое доказательство |
|---|---|---|---|
| 1 | Системное проектирование | DONE | `docs/requirements.md`, `architecture.md`, `data-model.md`, `security.md`, ADR 0001–0009 |
| 2 | Технический фундамент | DONE | PostgreSQL, Alembic, auth/RBAC, seed, health, 219 тестов |
| 3 | Ядро доставки | DONE | ingest + outbox + publisher/delivery, integration-тесты |
| 4 | CRM-интеграции | DONE (эмулятор + реальная amoCRM) | контракт адаптера, 24 contract-теста, реальная доставка в сделку `16828203` |
| 5 | Диагностика и восстановление | DONE | правила, инциденты, retry, reconciliation, recovery-тесты |
| 6 | Пользовательский интерфейс | DONE (локально) | 20 шаблонов, 22 E2E-теста, CSP |
| 7 | Документы и автоматизация | DONE (S3 в production) | storage adapter, quarantine, checks, приватный бакет + Lockbox |
| 8 | Наблюдаемость и BI | DONE (DataLens с ручным обновлением) | `/metrics`, Prometheus на VM, алерты, analytics API, дашборд DataLens |
| 9 | ИИ-агенты | DONE (детерминированный + живой GigaChat) | 5 ролей, read-only tools, 10 unit-тестов, GigaChat-2 narration |
| 10 | Развёртывание в Yandex Cloud | DONE | VM `leadguard-app-a`, smoke/load/restore drill; расходы 12,23 ₽ покрыты грантом |
| 11 | Безопасность, восстановление, IaC | DONE (локально + VM) | security-тесты, auto backup + restore, hardening, Terraform |
| 12 | Тестирование и приёмка | DONE | 219 passed локально; p95 180.8 мс; failure drill PASS; ZAP FAIL-NEW 0; matrix F/N |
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
.venv/bin/python -m pytest            → 219 passed (локально, Python 3.14)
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

**Статус:** DONE для контракта, эмулятора и реальной amoCRM.

- Протокол CRM-адаптера: create/find/verify/close, типизированные ошибки.
- Эмулятор: идемпотентные внешние ID, `ok`, `auth_401`, `rate_429`, `server_error`, `timeout_after_create`, `verify_missing`, `verify_mismatch`.
- Timeout-after-create не приводит к слепому созданию дубля: сначала сверка.
- amoCRM-адаптер реализован по API v4: `POST /leads`, note с trace/полями, `GET /leads/{id}` + notes для сверки, поиск по маркеру `LG<trace_id>`; неопределённый исход не приводит к слепому повтору.
- Подключение — внешняя интеграция с долгоживущим токеном (scope «Доступ к данным аккаунта»), без OAuth-refresh и JS-виджета; токен хранится только в env на VM.
- Контрактные тесты: 24 (httpx.MockTransport, режимы отказа и проверка полей).
- Реальная проверка 2026-12-01: `check_connection` HTTP 200; синтетическая заявка доставлена в сделку `16828203`, `accepted:verified`, note и поля сверены независимым запросом к API.

**Ограничение:** покрыты только account/leads/notes; вебхуки, высокие нагрузки и полный API amoCRM не проверялись. Дубликат интеграции в amo-market удалён 2026-12-01, осталась одна рабочая запись; тестовая сделка `16828203` оставлена как доказательство.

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

**Статус:** DONE (S3 в production). Независимая Cloud Function для БД — BLOCKED (см. LG-F-03).

- Storage adapter: `LocalStorage` для dev, `S3Storage` в production (`STORAGE_BACKEND=s3`).
- Приватный бакет Yandex Object Storage, версионирование, квота 1 ГиБ, lifecycle 3 дня; отдельный SA с ролью `storage.editor` только на бакете.
- Статические ключи созданы Terraform и лежат только в Lockbox; `leadguard-secrets.service` пишет их в `/run/leadguard/runtime.env` (tmpfs, `0600`).
- Версии, hash, размер, MIME/структурные проверки, quarantine → accepted/rejected.
- Нет заявления об антивирусе: выполняется только структурная проверка.
- Проверка отсутствующего/подменённого объекта отклоняет версию.
- Удаление документа: жёсткое удаление объекта и строки, аудит `document.deleted`, право `documents.delete` только у `owner`; API `DELETE /api/v1/documents/{id}` и кнопка с подтверждением в UI.
- Legacy-документ перенесён скриптом `scripts/migrate_documents_to_s3.py` (`migrated=1`), сквозная загрузка/скачивание проверены на production.
- Независимая Cloud Function `functions/db_check/handler.py` — шаблон (psycopg, секрет из env, без доступа к внутренним модулям ВМ), но в облаке не развёрнута.
- Уведомления с dedupe и настройками.

**Доказательства:** `test_documents.py` (14), `test_storage_s3.py`, `test_checks.py` (10), `docs/evidence/s3-documents.md`, README функции.

## Этап 8 — наблюдаемость и BI

**Статус:** DONE; DataLens — DONE с ручным обновлением CSV; Monium — BLOCKED.

- Prometheus-метрики: HTTP, очередь, исходы доставки, инциденты, freshness, heartbeat, reconciliation.
- Алерты: API down, readiness, backlog, oldest item, unknown delivery, SEV1, stale workers/checks/reconciliation, 5xx rate.
- Дашборд `monitoring/dashboards/leadguard-overview.json` (JSON валиден).
- На VM установлены Prometheus 2.45.3, node_exporter 1.7.0, blackbox_exporter 0.24.0; все listener'ы — loopback, четыре target `up`, правила загружены. Alertmanager не устанавливался; `leadguard-alerts` доставляет firing/recovery в Telegram.
- Метрики воркеров, очереди и сверки считаются из общей БД (`core/db_metrics.py`), а не из процесса API.
- Analytics API: summary, series, quality, security; SQL-контроль знаменателей и пустых выборок.
- `scripts/load_test.py`: локально 200/200 успешных запросов, 10 конкурентных, p95 **157.3 мс**, p99 191.4 мс, 72.78 rps; на VM — 200/200, p95 **180.8 мс**, 85.88 rps.
- CSV-снимок `scripts/datalens_snapshot.py` (`20261201T205254Z`): summary 19, daily 30, errors 5, sources 2, quality 8, leads 400; `security.csv` пропущен (у роли `owner` нет `audit.read`).
- Повторный снимок (`20261202T083204Z`, период 02.11–02.12): summary 19, daily 30, errors 5, sources 2, quality 8, leads 396; 5 файлов заменены в подключении через **Заменить**, дашборд и KPI сохранены (`394/306`, 77,7%).
- Снимок с `security.csv` (`20261202T085607Z`, роль `security`): все 6 CSV, `security.csv` 10 строк, `skipped` пуст; по нему созданы датасет `LeadGuard security` (`4kdl1rgu15yun`) и чарт «LeadGuard — безопасность» (`iyrzmhcvsygy1`).
- DataLens: CSV-подключение («Файлы»), 5 датасетов (включая `LeadGuard security` по `security.csv`), 4 чарта, KPI-виджет и дашборд «LeadGuard — доставка лидов» (`aqg78lgimfa6t`), организация `organization-typhoon-375`, workbook «LeadGuard BI» (`6mc0mzde5m0yp`).
- DataLens активирован без платёжного аккаунта: 15-дневный триал, затем одно бесплатное место. Плановое обновление невозможно (Yandex Query отключён 2026-12-01, у Files-коннектора нет API/расписания), обновление — ручная замена CSV.
- Сверка: `306 / 394 = 0,7766`, `22 + 56 + 10 = 88`, серия и разрез по источникам сходятся со сводкой.

**Доказательства:** `docs/evidence/datalens-workbook.md`, `docs/evidence/datalens-snapshot.md`, `docs/evidence/datalens-dashboard.png`, `docs/evidence/datalens-dashboard-2026-12-02.png`, `docs/evidence/datalens-security-2026-12-02.png`.

## Этап 9 — ИИ-агенты

**Статус:** DONE; детерминированный адаптер и живой вызов GigaChat подтверждены.

- Пять ролей: бизнес-аналитик, системный администратор, контролёр качества, специалист ИБ, помощник руководителя.
- Только read-only tenant-scoped инструменты; лимит вызовов; аудит каждого запуска, включая отказ.
- Prompt injection: вывод инструментов считается данными, не инструкциями; секреты и мутации недоступны.
- Адаптеры: детерминированный (по умолчанию) и `GigaChatNarrator` (`https://api.giga.chat/v1`, OAuth `ngw.devices.sberbank.ru:9443`, scope `GIGACHAT_API_PERS`).
- Облачная модель может только пересказывать проверенные результаты, не менять статусы; таймаут, лимит токенов и отсутствие инструментов у модели.
- Русский Trusted Root CA установлен в `/etc/leadguard/russian_trusted_root_ca.pem` (2 сертификата, SHA-256 `6b0878ae…74c7`), TLS до `api.giga.chat` и OAuth-хоста проверен.
- Egress TCP 9443 к `185.157.96.243/32` добавлен в Terraform (`var.gigachat_oauth_cidr`); после apply OAuth отвечает HTTP 415 без тела запроса.
- Секрет `leadguard-gigachat` (ключ `auth_key`) создан; `AI_BACKEND=gigachat`, `GIGACHAT_MODEL=GigaChat-2`, `GIGACHAT_CA_BUNDLE=/etc/leadguard/russian_trusted_root_ca.pem`.
- Живой прогон 2026-12-02: агент `quality_controller`, `status=OK`, `model=gigachat`, русский AI-блок; первый `404` из-за дефолтной модели `GigaChat` (её нет в каталоге `api.giga.chat`) исправлен на `GigaChat-2`. Протокол — `docs/evidence/gigachat-live.md`.
- Тесты: `tests/unit/test_agents.py` (10), `tests/unit/test_ai_narrator.py`.

## Этап 10 — развёртывание в Yandex Cloud

**Статус:** DONE (облачный контур развёрнут), кроме не перечисленных ниже проверок.

- Бюджет согласован: потолок 3 999 ₽/мес; создан алерт `LeadGuard monthly limit 3999 RUB` (80%/100%, активен).
- Terraform apply выполнен 2026-12-01: VPC `enpu48rcgkfaqqheh94h`, подсети `e9b7c2h1rlhbt3s8k8tm` и `e9bo9g4adh7h153etta7`, SG `enp7vuheoq7c254c6bfl`, VM `fhm2662lthborus1eida`.
- VM: Ubuntu 24.04 LTS, 2 vCPU / 4 GB / 20 GB network-HDD, публичный IP `84.201.175.109`.
- Первый apply упал на квоте SSD (10 GiB/зона). Решение: HDD 20 GB, переменные `vm_disk_type`/`vm_disk_gb`; квота не запрашивалась.
- Локально на VM: PostgreSQL 16.15 (127.0.0.1:5432), приложение 127.0.0.1:8000, Nginx 1.24 — сначала 127.0.0.1:80, с 2026-12-01 публичные 0.0.0.0:80/443 (TLS).
- systemd-юниты `leadguard-api/-publisher/-delivery/-reconcile/-checks` — все `active`.
- Миграции и seed выполнены; 1000 синтетических заявок.
- `scripts/smoke_test.py`: health/live, health/ready, login, api/leads, web/app, metrics — 200, `SMOKE TEST PASSED`.
- Load test на VM: 200/200 ok, p95 180.8 мс, 85.88 rps.
- Restore drill на VM (локальный PostgreSQL): counts совпали, SHA-256 зафиксирован, RTO 1 с на 532 KB синтетики.
- Ежедневный backup: `leadguard-backup.timer` (03:30 UTC, retention 14 дней), артефакт восстановлен и сверен (`BACKUP_ARTIFACT_VERIFIED`).
- Prometheus/node_exporter/blackbox_exporter на loopback; все target `up`. Telegram-нотификатор `leadguard-alerts` доставляет firing/recovery; Alertmanager нет, полный отказ VM снаружи не наблюдается.
- Аварийные учения: API stop → `LeadGuardApiDown` firing и recovery; PostgreSQL stop → readiness 503 и `LeadGuardDatabaseMetricFailed` firing; оба восстановились.
- Доставка релизов: bare-репозиторий `/srv/leadguard.git`, рабочая копия `/opt/leadguard`, релиз `0bbeb4f` через self-hosted runner и root-owned `scripts/deploy.sh`; CI run `46746808008` и Deploy run `46747092182` успешны (`release 0bbeb4f deployed and smoke-tested`).
- Документы переведены на S3 (`STORAGE_BACKEND=s3`); миграция legacy-документа и сквозная загрузка/скачивание через публичный API проверены (`docs/evidence/s3-documents.md`).
- Доступ: SSH — только из доверенного CIDR; публичные 80/443 — только веб-слой. API 8000, PostgreSQL 5432, Prometheus 9090 и exporters SG наружу не открывает.
- Фактические расходы: 12,23 ₽ за текущий период (скидка −12,23 ₽, к оплате 0 ₽), грант 3 990 ₽ из 4 000 ₽ (до 20.01.2027); в детализации есть 1,16 ₽ SpeechKit вне LeadGuard.

### Публичный TLS (2026-12-01)

- A-запись `leadguard.kotelnikova-ek.ru → 84.201.175.109` добавлена в Beget.
- Certbot 2.9.0 выпустил сертификат Let's Encrypt (HTTP-01, webroot), срок — до 2027-03-01, продление `certbot.timer`.
- Nginx переключён на публичные 80/443: HTTP → HTTPS, TLS 1.2/1.3, HSTS, security headers, `/metrics` → 404.
- `APP_ENV=production`, `APP_COOKIE_SECURE=true`, `APP_BASE_URL=https://leadguard.kotelnikova-ek.ru`; API/PostgreSQL остаются на loopback.
- `scripts/public_smoke.sh` — `PUBLIC SMOKE TEST PASSED`; вход демо-пользователем и `/app` проверены по HTTPS. Протокол — `docs/evidence/public-tls.md`.

**Ограничения:** managed PostgreSQL и Monium не созданы; DataLens подключён, но обновление CSV ручное (`docs/evidence/datalens-workbook.md`); AutoSSH — проверенный шаблон без включения; Alertmanager отсутствует, но внешний watchdog в Cloud Functions наблюдает полный отказ VM; WAL/PITR и RPO ≈ 1 мин настроены; живой вызов GigaChat выполнен (`docs/evidence/gigachat-live.md`), устойчивость к длительному сбою провайдера подтверждается только fallback и unit-тестами.

## Этап 11 — безопасность, восстановление, IaC

**Статус:** DONE (локально + VM); managed PostgreSQL — BLOCKED (не оплачивается), off-site backup и WAL/PITR — DONE.

- Security headers, CSP, HttpOnly/SameSite, CSRF, rate limit, Argon2id, маскирование логов.
- Негативные тесты tenant isolation и auth/CSRF: `test_tenant.py` (7), `test_auth_csrf.py` (7).
- `scripts/backup_check.sh`: dump → restore в пустую БД → сравнение контрольных count → SHA-256; отказывается восстанавливать в source.
- Локальный restore drill выполнен: dump SHA-256 `1bbbfb565ef8fed61e42da8573c2321473f4229ce44d858cb11e9fb2f8248526`, count совпали (1000 leads, 1000 outbox, 894 delivery_attempts, 6 audit_logs, 9 checks, 3 companies, 1 document), итог `RESTORE VERIFIED`.
- В ходе drill найден и исправлен дефект скрипта: таблица `audit_log` заменена на фактическую `audit_logs`; повторный прогон успешен.
- `docs/backup-restore.md`, `docs/runbooks/restore.md`, `docs/security-hardening.md`.
- Terraform не содержит секретов; state/tfvars исключены `.gitignore`.
- Автоматический backup: `/usr/local/sbin/leadguard-backup.sh` + service/timer/tmpfiles; ежедневно 03:30 UTC, retention 14 дней, root-only `/var/backups/leadguard`; первый артефакт 549 995 B, SHA-256 `a666d4bb…fabe7`, восстановление `BACKUP_ARTIFACT_VERIFIED`.
- Off-site: логический дамп в Object Storage (`leadguard-offsite-b1g1dkpiqk5a1e82n84t`), ключи в Lockbox `leadguard-backup-s3`; восстановление из копии — `OFFSITE_RESTORE_VERIFIED` (`docs/evidence/offsite-restore.md`).
- WAL/PITR: `pg_receivewal` в `wal/`, ежедневный `pg_basebackup` в `base/`; PITR доказан восстановлением на точку (`docs/evidence/pitr.md`), RPO ≈ 1 мин.
- ZAP baseline по публичному стенду: `FAIL-NEW: 0`, `WARN-NEW: 4` (все информационные), `PASS: 64`; отчёт и разбор — `docs/evidence/zap-baseline.md`.
- Внешний watchdog (Cloud Function + timer 5 мин) проверяет публичный `/health/ready` и доставляет тревогу в Telegram (`docs/evidence/external-watchdog.md`).
- Учения на VM: DB stop → readiness 503 ~100 мс, recovery ~50 мс; API/DB stop → алерты `firing` и recovery; прогон pytest на VM — 189 passed (`9e80688`), локально на текущей ревизии — 219 passed.

**Не выполнено:** restore drill на облачной managed PostgreSQL — NOT RUN/BLOCKED (кластер не создавался и не оплачивается). Off-site копия, WAL/PITR и внешний watchdog развёрнуты и проверены 2026-12-01; restore drill и автоматический backup на локальном PostgreSQL VM выполнены. Полный пентест, WAF, антивирус и HA — вне MVP и бюджета.

## Этап 12 — тестирование и приёмка

**Статус:** DONE для локального и облачного контура; публичный TLS, ZAP baseline и S3 — DONE; managed RPO/RTO и AutoSSH — BLOCKED.

Текущий локальный прогон, ревизия `0bbeb4f` (Python 3.14):

```text
.venv/bin/python -m pytest -q
219 passed

.venv/bin/ruff check backend simulators tests functions scripts
All checks passed!

.venv/bin/mypy backend
Success: no issues found in 74 source files
```

Последний полный прогон на облачной VM, ревизия `9e80688`:

```text
ruff check backend simulators tests functions scripts
All checks passed!

mypy backend
Success: no issues found in 73 source files

TEST_DATABASE_URL=… .venv/bin/python -m pytest -o addopts="--strict-markers" -q
189 passed, 1 warning in 103.13s (0:01:43)
```

Прогон на VM использовал временную БД `leadguard_test`; production-env не загружался. Локально на `25cd41f` — 189 passed, на `21c795e` — 174 passed (включая 24 contract-теста amoCRM), на `939603e` — 150 passed.

Дополнительные проверки:

```text
scripts/backup_check.sh (VM)      → RESTORE VERIFIED, SHA-256 e3c77f…dfea, RTO 1 с
leadguard-backup + temp restore   → BACKUP_ARTIFACT_VERIFIED, 1000 leads
scripts/load_test.py (VM)         → 200/200 ok, p95 180.8 ms, p99 190.8 ms, 85.88 rps
failure drill (API/DB stop)       → readiness 503, алерты firing и recovery ≤3 мин
deploy.sh master                  → release 0bbeb4f deployed and smoke-tested
ZAP baseline (public)             → FAIL-NEW 0, WARN-NEW 4, PASS 64
S3 documents (public API)         → upload 200 → ACCEPTED → download 200, SHA-256 match
```

Непроверенное честно помечено: managed-backup и RPO near-zero на managed — NOT RUN/BLOCKED; AutoSSH — шаблон без применения (для публичного веба не нужен); публичный TLS и production-режим — DONE 2026-12-01 (`docs/evidence/public-tls.md`); внешний watchdog за полным отказом VM — DONE 2026-12-01 (`docs/evidence/external-watchdog.md`); WAL/PITR — DONE, RPO ≈ 1 мин (`docs/evidence/pitr.md`); S3-бэкенд документов — DONE (`docs/evidence/s3-documents.md`); ZAP baseline — DONE (`docs/evidence/zap-baseline.md`); живой вызов GigaChat — DONE 2026-12-02 (`docs/evidence/gigachat-live.md`). Реальная amoCRM проверена доставкой и сверкой сделки `16828203`.

## Этап 13 — документация и защита

**Статус:** DONE.

- README с запуском, демо-аккаунтами, ограничениями и картой документации.
- `docs/deployment.md`, `docs/operations.md`, `docs/runbooks/restore.md`, `docs/backup-restore.md`, `docs/security-hardening.md`, `docs/costs.md`, `docs/api.md`, `docs/testing.md`, `docs/demo.md`, `docs/presentation.md`.
- Финальная презентация: `docs/LeadGuard-presentation.pptx` (14 слайдов, заметки докладчика, включая фактическую инвентаризацию облачных ресурсов) и `docs/LeadGuard-presentation.pdf`; валидация вёрстки — PASS.
- Демо-видео: `docs/demo/leadguard-demo.mp4` — 170,6 с, 1920×1080, 60 fps, русская озвучка, титры и оригинальная фоновая музыка; путь заявки, панель, Yandex Cloud, DataLens, amoCRM, схема алертов и реальные Telegram-сообщения firing/recovery; кинетическая типографика и анимированные схемы без длительных статичных записей экрана; секретов и реальных email в кадрах нет. Исходники и воспроизводимая сборка — `video/` (Remotion + TypeScript), тайминг — по длительности TTS-дорожек.
- `docs/evidence/acceptance-run.md` с фактическими командами и результатами.
- Матрица F/N и backlog обновлены фактическими статусами.
- Сценарий демонстрации включает 401, timeout-after-create, восстановление, метрики, BI и агентов; предусмотрена резервная локальная запись.

## Этап 14 — коммерческое развитие

**Статус:** NOT_APPLICABLE для обязательной сдачи; гипотезы зафиксированы.

- План интервью, пилота, метрик успеха и монетизации описан в презентации как гипотеза, а не подтверждённая продажа.
- Публичный контур (домен, TLS, production-режим) реализован и проверен; тарифы, платежи и WAF/legal/HA не реализованы; amoCRM реализована и проверена, это осознанная граница MVP.

## Известные проблемы и следующий шаг

1. **Yandex Cloud** — контур развёрнут; smoke/load/restore drill, автоматический backup с off-site копией, мониторинг, Telegram-алерты и аварийные учения выполнены. Публичный TLS и production-режим (`APP_ENV=production`) включены 2026-12-01. Внешний watchdog за полным отказом VM развёрнут (`docs/evidence/external-watchdog.md`); WAL-архивирование и PITR выполнены, RPO ≈ 1 мин (`docs/evidence/pitr.md`); S3-бэкенд документов, DataLens и живой вызов GigaChat подтверждены (`docs/evidence/gigachat-live.md`). Осталось: managed PostgreSQL и AutoSSH (для публичного веба не нужен).
2. **amoCRM** — подключена внешней интеграцией и проверена: токен, `check_connection`, доставка и сверка сделки `16828203`. Дубликат интеграции удалён, тестовая сделка оставлена как доказательство; вебхуки и полный API не покрыты.
3. **N02** — PASS локально и на VM (p95 157.3 / 180.8 мс, 200/200 ok).
4. **N03/F10** — PASS: restore drill, автоматический backup и восстановление из off-site копии проверены (`OFFSITE_RESTORE_VERIFIED`); отказ API/БД обнаружен ≤3 мин, readiness 503 через ~100 мс, RTO 1 с на 532 KB. Managed RPO near-zero не подтверждён (managed не оплачивается); AutoSSH — шаблон без применения.
5. **N05** — бюджет согласован, алерт активен, расходы сняты; далее контролировать остаток гранта (до 20.01.2027) и потребление.
6. **Git** — история оформлена английскими коммитами; далее поддерживать атомарные коммиты и не добавлять секреты/`var/`.
7. **GitHub Actions** — репозиторий опубликован, CI зелёный (run 46718216883), CD на self-hosted runner выполнил деплой `d2e4f7e` (run 46718263340); подробности — `docs/evidence/ci-cd.md`.
8. **Мониторинг** — Prometheus видит firing-алерты; Telegram-канал доставляет firing/recovery, Alertmanager отсутствует, но внешний watchdog за полным отказом VM развёрнут и шлёт Telegram из Cloud Functions; локальный UI/API остаётся основным пультом.
