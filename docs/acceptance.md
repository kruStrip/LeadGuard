# LeadGuard — приёмка и протокол результатов

**Правило:** статус PASS ставится только после фактического выполнения. Неподтверждённое — PENDING/BLOCKED/NOT RUN. Артефакты — в `docs/evidence/` и CI-логах, без секретов.
**Дата фактического локального прогона:** 2026-12-02. **Окружение:** Python 3.14, PostgreSQL 17.12 (Docker), локальный стенд; на VM — Python 3.12.3, PostgreSQL 16.15. **Облако:** развёрнуто 2026-12-01 — одна VM `leadguard-app-a` с локальным PostgreSQL, Nginx, Prometheus и семью systemd-сервисами; smoke/load/restore drill и аварийные учения PASS; pytest локально на текущей ревизии — **219 passed**; на VM последний полный прогон `25cd41f` — 189 passed за 103.13 с, на `9e80688` — 174, на `939603e` — 150. Реальная amoCRM подключена и проверена (сделка `16828203`, `accepted:verified`); Telegram-алерты проверены фактической доставкой. Off-site backup в Object Storage настроен и проверен восстановлением (`OFFSITE_RESTORE_VERIFIED`). Публичный TLS выпущен и проверен 2026-12-01: `https://leadguard.kotelnikova-ek.ru` отвечает 200, сертификат Let's Encrypt действителен до 2027-03-01, `scripts/public_smoke.sh` — PASS, приложение работает в `APP_ENV=production` с Secure-cookie (`docs/evidence/public-tls.md`). Внешний watchdog (Cloud Function + таймер 5 мин) развёрнут и проверен (`docs/evidence/external-watchdog.md`); WAL-архивирование и PITR выполнены, RPO ≈ 1 мин (`docs/evidence/pitr.md`). Документы переведены на приватный S3-бакет (`docs/evidence/s3-documents.md`); DataLens подключён и содержит дашборд; 2026-12-02 CSV-снимок обновлён вручную (394/306, 77,7%) (`docs/evidence/datalens-workbook.md`); ZAP baseline — `FAIL-NEW: 0` (`docs/evidence/zap-baseline.md`). Живой вызов GigaChat выполнен 2026-12-02 (`AI_BACKEND=gigachat`, модель `GigaChat-2`), run `ede2a142…`: `status=OK`, `model=gigachat`, русский AI-блок в ответе (`docs/evidence/gigachat-live.md`).

## 1. Матрица F01–F10, N01–N05, P2

| ID | Требование | Проверка (команда/сценарий) | Фактический результат | Статус |
|---|---|---|---|---|
| F01 | Компании/источники/интеграции/заявки, поиск/фильтры/сортировка/пагинация | `pytest tests/integration/test_leads_api.py tests/e2e/test_web.py` | 8 + 22 теста PASS; API/UI работают, чужие объекты недоступны | PASS (локально) |
| F02 | Атомарные leads+outbox, безопасные повторы | `pytest tests/integration/test_ingest_idempotency.py tests/integration/test_outbox.py` | 8 + 5 PASS; дубли → 200, конфликт → 409, outbox возобновляется | PASS (локально) |
| F03 | Trace ID, попытки, HTTP-код, время, сверка | `pytest tests/integration/test_trace.py tests/integration/test_recovery.py` | 2 + 8 PASS; trace сквозной, детали безопасны | PASS (локально) |
| F04 | Диагностика с фактами/гипотезами | `pytest tests/unit/test_diagnostics.py` | 12 PASS; 401/429/500/timeout/2xx-без-записи классифицированы | PASS (локально) |
| F05 | Retry/восстановление, timeout-after-create | `pytest tests/integration/test_recovery.py tests/integration/test_retry.py tests/integration/test_reconciliation.py` | 8 + 6 + 5 PASS; дубль не создаётся, UNKNOWN → сверка | PASS (локально) |
| F06 | Auth/RBAC/tenant isolation/аудит | `pytest tests/security tests/e2e/test_web.py` | 7 + 7 + 22 PASS; 403/404, CSRF, аудит | PASS (локально) |
| F07 | Документы и версии | `pytest tests/integration/test_documents.py tests/unit/test_storage_s3.py`; сквозной S3-сценарий | 14 PASS; quarantine, hash, права, подмена отклонена; удаление (БД + объект + аудит `document.deleted`, tenant/403/fail-closed). Production `STORAGE_BACKEND=s3`: приватный бакет, ключи из Lockbox, legacy-документ мигрирован, загрузка → `ACCEPTED` → скачивание с совпадением SHA-256; анонимные GET/LIST → 403 (`docs/evidence/s3-documents.md`) | PASS |
| F08 | Автономные проверки и инциденты | `pytest tests/integration/test_checks.py`; внешний watchdog | 10 PASS; fingerprint/дедупликация. Внешний watchdog (`leadguard-watchdog`, Cloud Function + таймер 5 мин) развёрнут 2026-12-01 и проверяет публичный `/health/ready` (включает БД); тики `19:40:33`/`19:45:20` подтверждены в `/var/log/nginx/leadguard-health.log`; отказный прогон → Telegram `telegram_ok: true`. Отдельная функция `database_external` (прямой SQL к loopback) не делалась — БД остаётся закрытой | PASS (локально), PASS (внешний наблюдатель; `database_external` не отдельная функция) |
| F09 | BI + 5 агентов | `pytest tests/unit/test_agents.py tests/unit/test_ai_narrator.py`; analytics API; `scripts/datalens_snapshot.py` | 10 PASS; 5 ролей, read-only tools; CSV-снимок снят и сверен (первый: 396 заявок, `delivery_rate=0.7778`; обновление 2026-12-02: 394 заявки, 306 доставлено, 77,7%); DataLens: 5 датасетов, 4 чарта, KPI и дашборд «LeadGuard — доставка лидов» (`aqg78lgimfa6t`), 6 CSV (включая `security.csv`) заменены вручную через **Заменить**, дашборд пересчитан; GigaChat: живой прогон `status=OK`, `model=gigachat`, модель `GigaChat-2` (`docs/evidence/gigachat-live.md`) | PASS (BI/DataLens, живой вызов GigaChat) |
| F10 | SSH/AutoSSH, восстановление | `docs/runbooks/restore.md`, `scripts/backup_check.sh`, `leadguard-backup.timer` | SSH к VM работает; restore drill на VM PASS (counts + SHA-256, RTO 1 с); артефакт ежедневного backup восстановлен и сверен (`BACKUP_ARTIFACT_VERIFIED`); AutoSSH — только не применённый шаблон | PASS (restore + auto backup), BLOCKED (AutoSSH) |
| N01 | Закрытый контур, TLS | Конфигурация Nginx/SG + `scripts/public_smoke.sh` | API/PostgreSQL/metrics слушают только loopback; 5432/8000/9090/9100/9115 SG не открывает. Публичные 80/443 открыты **намеренно** для демо-домена `leadguard.kotelnikova-ek.ru`; TLS 1.2/1.3, HSTS, redirect 80→443, `/metrics` → 404, сертификат Let's Encrypt до 2027-03-01, `scripts/public_smoke.sh` — PASS (`docs/evidence/public-tls.md`) | PASS (документированное отклонение от «публичных 80/443 нет») |
| N02 | p95 поиска ≤2 с, 10 пользователей | `scripts/load_test.py` | Локально: p95 **157.3 мс**; на облачной VM: 200/200 ok, p95 **180.8 мс**, throughput 85.88 rps | PASS (локально и облако) |
| N03 | Обнаружение сбоя БД ≤10 мин; RPO/RTO | freshness + restore-протокол + аварийные учения + PITR | Restore drill на VM PASS; автоматический backup проверен восстановлением. DB stop: `/health/ready` 503 через ~100 мс, алерт `LeadGuardDatabaseMetricFailed` — `firing` за ~95 с; API stop: `LeadGuardApiDown` — `firing` за ~3 мин; оба алерта восстановились после старта. **PITR 2026-12-01:** off-site base + WAL восстановлены на заданный момент (до маркера `0`, после `1`, данные позже цели отсутствуют), RPO ≈ 1 мин — `PITR_VERIFIED` (`docs/evidence/pitr.md`); внешний watchdog за полным отказом VM развёрнут | PASS (drill ≤10 мин, RTO 1 с на 532 KB, PITR PASS) |
| N04 | Синтетика, минимальные права, маскирование | security-тесты, ревизия | Синтетические данные, RBAC/маскирование, негативные тесты PASS | PASS (локально) |
| N05 | Бюджет/теги/лимиты | `docs/costs.md` | Потолок 3 999 ₽; алерт `LeadGuard monthly limit 3999 RUB` активен (80%/100%); потребление 12,23 ₽ покрыто скидкой (−12,23 ₽, к оплате 0 ₽), грант 3 990 ₽ / 4 000 ₽; расчёт ≈ 3 054 ₽/мес; метки/лимиты в IaC | PASS |
| P2 | amoCRM: внешняя интеграция, долгоживущий токен, доставка и сверка | `tests/contract/test_amocrm_adapter.py`; `check_connection`; synthetic ingest | 24 contract-теста PASS; токен валиден (`GET /api/v4/account` 200, account 32177746); сделка `16828203` в воронке `11555110`, note и поля сверены; `accepted:verified` HTTP 200 | PASS (реальный аккаунт) |

## 2. Критические аварийные сценарии

| # | Сценарий | Ожидание | Тест | Статус |
|---|---|---|---|---|
| 1 | Нормальный запрос | ACK после commit, DELIVERED после сверки | `test_vertical_slice` | PASS |
| 2 | Два одинаковых запроса одновременно | одна заявка | `test_ingest_idempotency` | PASS |
| 3 | Тот же event_id, другой payload | 409, данные не заменены | `test_ingest_idempotency` | PASS |
| 4 | Сбой после commit до publish | outbox возобновляет публикацию | `test_outbox` | PASS |
| 5 | Сбой после publish до фиксации | повтор безопасен | `test_worker` | PASS |
| 6 | Worker погиб перед CRM | lease/состояние восстанавливают | `test_worker` | PASS |
| 7 | Worker погиб после вызова | сверка до повтора | `test_recovery` | PASS |
| 8 | Timeout до создания | сверка, retry только при доказанной безопасности | `test_recovery` | PASS |
| 9 | Timeout после создания | найден существующий, дубля нет | `test_recovery` | PASS |
| 10 | CRM 401 | факт отказа, без «токен истёк» | `test_diagnostics` | PASS |
| 11 | CRM 429 | Retry-After/backoff | `test_retry` | PASS |
| 12 | CRM 500/503 | категория, сверка неопределённых эффектов | `test_diagnostics` | PASS |
| 13 | 2xx без записи | не DELIVERED | `test_recovery` | PASS |
| 14 | CRM недоступна при сверке | UNKNOWN/не проверено | `test_reconciliation` | PASS |
| 15 | LeadGuard недоступен | источник хранит событие до ACK | `test_source_simulator` | PASS |
| 16 | БД недоступна | нет ложного ACK, независимый алерт | `test_readiness` + учения на VM | PASS (readiness 503, алерт firing), внешняя функция BLOCKED |
| 17 | Подмена company_id | нет доступа | `test_tenant` | PASS |
| 18 | Prompt injection | нет секретов/критических действий | `test_agents` | PASS |
| 19 | Сбой очереди | заявки сохранены, доставка из outbox | `test_outbox` | PASS |
| 20 | Удаление файла | версия восстановлена, hash совпал | `test_documents` | PASS |

## 3. Сводные результаты прогона

```text
ruff check backend simulators tests functions scripts → All checks passed!
mypy backend                                          → Success: no issues found in 74 source files
pytest (локально, Python 3.14, текущая ревизия)      → 219 passed
pytest (VM, Python 3.12.3, последний полный прогон, 25cd41f) → 189 passed in 103.13s
pytest (VM, Python 3.12.3, ревизия 9e80688, история)  → 174 passed, 1 warning in 103.49s
pytest (VM, Python 3.12.3, ревизия 939603e, история)  → 150 passed, 1 warning in 88.26s
terraform fmt -check -recursive infrastructure/terraform → exit 0
terraform validate                                    → Success! The configuration is valid.
backup_check.sh (локально)                            → RESTORE VERIFIED: critical row counts match
load_test.py (локально)                               → p95 157.3 ms, 200/200 ok
load_test.py (облачная VM, loopback)                  → p95 180.8 ms, 200/200 ok, 85.88 rps
backup_check.sh (облачная VM, локальный PostgreSQL)   → RESTORE VERIFIED, counts match, RTO 1 s
leadguard-backup.timer + restore артефакта            → BACKUP_ARTIFACT_VERIFIED, 1000 leads
smoke_test.py (облачная VM)                           → health/live, health/ready, login, api/leads, web/app, metrics = 200
public_smoke.sh (внешний HTTPS)                       → PUBLIC SMOKE TEST PASSED
deploy.sh master (ревизия 0bbeb4f)                    → release 0bbeb4f deployed and smoke-tested
ZAP baseline (публичный стенд)                        → FAIL-NEW 0, WARN-NEW 4, PASS 64
S3 documents (публичный API)                          → upload 200 → ACCEPTED → download 200, SHA-256 match
DataLens                                              → 5 датасетов, 4 чарта, дашборд aqg78lgimfa6t
pytest (локально, ревизия 21c795e, история)           → 174 passed, 1 warning
amoCRM contract (локально)                            → 24 passed (httpx.MockTransport)
amoCRM check_connection (VM → meowk.amocrm.ru)        → verified, HTTP 200
amoCRM synthetic delivery (VM)                        → DELIVERED, crm_id 16828203, accepted:verified
GitHub Actions CI (run 46746808008, 0bbeb4f)          → success: quality, terraform-format, docs
GitHub Actions Deploy (run 46747092182, 0bbeb4f)      → success, release deployed and smoke-tested
```

На облачной VM сервисы приложения и мониторинга `active`, плюс юниты WAL (`leadguard-wal-receive.service`, `leadguard-wal-upload.timer`, `leadguard-basebackup.timer`); Nginx слушает публичные 80/443 (TLS), PostgreSQL, API и Prometheus — только loopback. Telegram-нотификатор отправил baseline и тестовое сообщение; состояние — в `/var/lib/leadguard/telegram-alerts.json`. Аварийные учения: API остановлен 14:35:15–14:38:10Z (`LeadGuardApiDown` firing, восстановление 14:38:12Z); PostgreSQL остановлен 14:39:05–14:40:40Z (`/health/ready` 503, `LeadGuardDatabaseMetricFailed` firing, восстановление 14:40:42Z). Остался `firing` только честный seeded-алерт `LeadGuardOpenSev1Incident`.

## 4. Что именно не подтверждено

| Пункт | Почему | Как закрыть |
|---|---|---|
| Cloud Function | `leadguard-watchdog` развёрнута (таймер 5 мин, Telegram); отдельная функция `database_external` с прямым SQL к loopback не делалась | — (внешний наблюдатель закрыт; БД остаётся закрытой) |
| Managed PostgreSQL RPO/RTO | Кластер не создавался; база локальная, управляемых backup нет | Согласовать managed PostgreSQL, выполнить restore drill, измерить |
| Отказ БД (N03) | Учения на VM выполнены: readiness 503, алерт firing ≤95 с. Управляемый отказ managed-кластера не проверялся | Отдельный drill на managed PostgreSQL после его создания |
| AutoSSH | Шаблон `infrastructure/client/leadguard-tunnel.service.example` не включался (autossh не установлен), но `systemd-analyze verify` ошибок не нашёл, а те же правила проверены обычным `ssh -N`: health/live, health/ready, Prometheus `/-/ready` — 200. Для публичного веба не нужен | Установить autossh/systemd на рабочей станции, проверить автопереподключение |
| RPO продового объёма | **Закрыто:** непрерывное WAL-архивирование (`pg_receivewal`) + ежедневный base backup, off-site; PITR проверен (`PITR_VERIFIED`), RPO ≈ 1 мин | — (достигнуто; RTO на большом объёме не измерялся) |
| Внешние уведомления | **Закрыто:** внешний watchdog в Cloud Functions проверяет публичный `/health/ready` каждые 5 мин и шлёт Telegram при отказе; тики подтверждены | — (полный отказ VM наблюдается снаружи) |
| DataLens | **Закрыто с ограничением:** подключён без платёжного аккаунта (15-дневный триал, затем одно бесплатное место), созданы 5 датасетов, 4 чарта и дашборд; 2026-12-02 шесть CSV (включая `security.csv`) заменены вручную через **Заменить**, числа и KPI обновлены и сверены (394/306, 77,7%). Плановое обновление невозможно — Yandex Query отключён 2026-12-01, у Files-коннектора нет API/расписания (`docs/evidence/datalens-workbook.md`) | Автоматизировать обновление при появлении доступного механизма |
| Monium | В матрице F/N отсутствует, доступа нет | Не требуется |
| Живой вызов GigaChat | **Закрыто:** ключ в Lockbox `leadguard-gigachat`, `AI_BACKEND=gigachat`, `GIGACHAT_MODEL=GigaChat-2`, Russian Trusted Root CA; реальный вызов агента `quality_controller` — `status=OK`, `model=gigachat`, русский AI-блок; первый `404` из-за несуществующей модели `GigaChat` исправлен на `GigaChat-2` (`docs/evidence/gigachat-live.md`) | — (подтверждено одним реальным вызовом; устойчивость к длительному сбою провайдера — только fallback и unit-тесты) |
| Antivirus | Не реализован | Внедрить сканер для коммерческого контура |
| HA/SLA | Одна VM | Отдельный этап после измерений |

## 5. Соответствие объёму задания

Исходный текст задания (PDF-паспорт, методички) в рабочей среде недоступен, поэтому `docs/requirements.md` — реконструкция по плану реализации, а не цитата преподавателя. Ниже — соответствие внутренней спецификации; перед сдачей его нужно сверить с фактическим текстом задания.

| Пункт | Требование | Обязательность | Фактический статус и комментарий |
|---|---|---|---|
| Публичный TLS/домен, `APP_ENV=production` | N01, §7 | Да (по запросу владельца) | **Сделано 2026-12-01.** Осознанное отклонение от буквального N01. Публично открыт только веб 80/443 для `leadguard.kotelnikova-ek.ru`; API, PostgreSQL и metrics остаются на loopback. A-запись в Beget добавлена, сертификат Let's Encrypt выпущен (до 2027-03-01), `scripts/public_smoke.sh` — PASS, `APP_ENV=production` и `APP_COOKIE_SECURE=true` включены. TLS БД при локальном PostgreSQL не настраивался: трафик БД не покидает хост. |
| Внешний наблюдатель за полным отказом VM | F08, N03 | Да | **Сделано 2026-12-01.** Cloud Function `leadguard-watchdog` + таймер 5 мин проверяет публичный `/health/ready` (включает БД) и шлёт Telegram при отказе; секреты в Lockbox, неподписанный вызов — 403. Тики подтверждены в `/var/log/nginx/leadguard-health.log` (`docs/evidence/external-watchdog.md`). Отдельная функция `database_external` с прямым SQL к loopback не делалась — БД остаётся закрытой, публичная проверка покрывает тот же отказ. |
| Off-site backup | F10, N03 | Нет (как отдельный пункт) | **Сделано:** ежедневный `pg_dump` + off-site (`OFFSITE_RESTORE_VERIFIED`) и непрерывное WAL-архивирование + ежедневный base backup + PITR (`PITR_VERIFIED`, `docs/evidence/pitr.md`). RPO ≈ 1 мин, цель N03 ≤ 1 ч достигнута; RTO на синтетике 1 с. |
| Managed PostgreSQL | N03 | Нет | Контур построен на локальном PostgreSQL; managed-кластер не обязателен и не оплачивается. |
| Object Storage (S3) | F07 | Нет | **Сделано:** документы в приватном бакете `leadguard-documents-b1g1dkpiqk5a1e82n84t` (версионирование, квота 1 ГиБ, анонимный доступ выключен); ключи только в Lockbox; legacy-документ мигрирован, сквозная загрузка/скачивание проверены (`docs/evidence/s3-documents.md`). Bucket также хранит off-site backup/WAL/base. |
| Lockbox | N04 | Нет | **Сделано:** секреты `leadguard-backup-s3` (S3-ключи), `leadguard-documents-s3` (ключи документов) и `leadguard-watchdog` (Telegram) читает только соответствующий SA; runtime-ключи попадают в tmpfs. Остальные секреты приложения остаются в env `0640` с маскированием. |
| DataLens | F09 | Серая зона | F09 включает DataLens, но §7 ограничивает MVP «BI-представлениями» — SQL/API/UI готовы. **Сделано:** CSV-снимок `scripts/datalens_snapshot.py` (2026-12-01: 396 заявок, `daily_series` 30 дней, `leads` 400 строк, манифест с SHA-256; 2026-12-02: 394 заявки, `leads` 396 строк), CSV-подключение, 5 датасетов (включая `LeadGuard security`), 4 чарта, KPI и дашборд «LeadGuard — доставка лидов» (`aqg78lgimfa6t`) — `docs/evidence/datalens-workbook.md`. 2026-12-02 шесть файлов (включая `security.csv`) заменены через **Заменить**, дашборд и KPI обновлены и сверены. Ограничение: плановое обновление невозможно (Yandex Query отключён, у Files-коннектора нет API), CSV перезагружается вручную; одно бесплатное место. Живого подключения к PostgreSQL нет: БД loopback, публикация порта нарушает N01, managed PostgreSQL вне бюджета. |
| Monium | — | Нет | В матрице F/N отсутствует. |
| amoCRM: вебхуки, высокие нагрузки, другие CRM | P2 | Нет | P2 требует реальную amoCRM — она подключена и проверена (сделка `16828203`). Вебхуки, полный API, нагрузка и другие CRM в критерий не входят. |
| AutoSSH | F10 | Серая зона | F10 в названии содержит AutoSSH, но критерий — «инструкции и артефакты туннеля»: шаблон и runbook есть, применение не выполнялось; для публичного веба не нужен. Честно говорить «шаблон», а не «настроено». |

**Вывод.** По границам MVP (§7) P0 закрыт полностью; из P1 сделаны документы, мониторинг, BI-представления, DataLens с ручным обновлением, пять агентов, IaC, закрытый контур, внешний watchdog, off-site backup и PITR. По полной матрице F01–F10 закрыты BI/DataLens (F09, с ручной перезагрузкой CSV) и S3-документы (F07); AutoSSH (F10) остаётся проверенным шаблоном без включения, для публичного веба не нужен. Публичный TLS/домен и production-режим выполнены 2026-12-01 (`docs/evidence/public-tls.md`); внешний watchdog — `docs/evidence/external-watchdog.md`; WAL/PITR — `docs/evidence/pitr.md`; S3 — `docs/evidence/s3-documents.md`; ZAP — `docs/evidence/zap-baseline.md`; живой вызов GigaChat — `docs/evidence/gigachat-live.md`. Функциональная матрица MVP закрыта; незакрытыми остаются только заявленные ограничения (ручное обновление DataLens, отсутствие HA/WAF/антивируса, AutoSSH как шаблон). Managed PostgreSQL, Monium, вебхуки и другие CRM не обязательны ни в одном чтении. Все ограничения перечислены в §4 и `docs/backlog.md`, поэтому сдача не требует выдавать их за выполненные.

## 6. Протокол

Для каждого прогона фиксируется: дата, commit, окружение, команда, результат, артефакт. Итоговый прогон — `docs/evidence/acceptance-run.md`. Скриншоты не должны содержать токены, cookie, платёжные данные и лишние идентификаторы. Неподтверждённые пункты остаются `BLOCKED`/`NOT RUN`, а не `PASS`.