# LeadGuard — приёмка и протокол результатов

**Правило:** статус PASS ставится только после фактического выполнения. Неподтверждённое — PENDING/BLOCKED/NOT RUN. Артефакты — в `docs/evidence/` и CI-логах, без секретов.
**Дата фактического локального прогона:** 2026-12-01. **Окружение:** Python 3.14, PostgreSQL 17.12 (Docker), локальный стенд. **Облако:** не развёрнуто.

## 1. Матрица F01–F10, N01–N05

| ID | Требование | Проверка (команда/сценарий) | Фактический результат | Статус |
|---|---|---|---|---|
| F01 | Компании/источники/интеграции/заявки, поиск/фильтры/сортировка/пагинация | `pytest tests/integration/test_leads_api.py tests/e2e/test_web.py` | 8 + 22 теста PASS; API/UI работают, чужие объекты недоступны | PASS (локально) |
| F02 | Атомарные leads+outbox, безопасные повторы | `pytest tests/integration/test_ingest_idempotency.py tests/integration/test_outbox.py` | 8 + 5 PASS; дубли → 200, конфликт → 409, outbox возобновляется | PASS (локально) |
| F03 | Trace ID, попытки, HTTP-код, время, сверка | `pytest tests/integration/test_trace.py tests/integration/test_recovery.py` | 2 + 8 PASS; trace сквозной, детали безопасны | PASS (локально) |
| F04 | Диагностика с фактами/гипотезами | `pytest tests/unit/test_diagnostics.py` | 12 PASS; 401/429/500/timeout/2xx-без-записи классифицированы | PASS (локально) |
| F05 | Retry/восстановление, timeout-after-create | `pytest tests/integration/test_recovery.py tests/integration/test_retry.py tests/integration/test_reconciliation.py` | 8 + 6 + 5 PASS; дубль не создаётся, UNKNOWN → сверка | PASS (локально) |
| F06 | Auth/RBAC/tenant isolation/аудит | `pytest tests/security tests/e2e/test_web.py` | 7 + 7 + 22 PASS; 403/404, CSRF, аудит | PASS (локально) |
| F07 | Документы и версии | `pytest tests/integration/test_documents.py` | 9 PASS; quarantine, hash, права, подмена отклонена | PASS (локально) |
| F08 | Автономные проверки и инциденты | `pytest tests/integration/test_checks.py`; функция | 10 PASS; fingerprint/дедупликация; Cloud Function **не развёрнута** | PASS (локально), BLOCKED (облако) |
| F09 | BI + 5 агентов | `pytest tests/unit/test_agents.py`; analytics API | 10 PASS; 5 ролей, read-only tools; DataLens **не подключён** | PASS (локально, deterministic), BLOCKED (DataLens) |
| F10 | SSH/AutoSSH, восстановление | `docs/runbooks/restore.md`, `scripts/backup_check.sh` | Локальный restore drill PASS, count совпали; AutoSSH/облако не проверены | PASS (локально), BLOCKED (облако) |
| N01 | Закрытый контур, TLS | Конфигурация Nginx/SG + проверка портов | Конфиг loopback/private готов; стенд не развёрнут, TLS не проверен | BLOCKED |
| N02 | p95 поиска ≤2 с, 10 пользователей | `scripts/load_test.py` | Локально: 200 запросов, 10 конкурентных, p95 **157.3 мс**, 0 ошибок; облако не проверено | PASS (локально), NOT RUN (облако) |
| N03 | Обнаружение сбоя БД ≤10 мин; RPO/RTO | freshness + restore-протокол | Механизмы есть; управляемый отказ и облачные RPO/RTO не измерены | NOT RUN/BLOCKED |
| N04 | Синтетика, минимальные права, маскирование | security-тесты, ревизия | Синтетические данные, RBAC/маскирование, негативные тесты PASS | PASS (локально) |
| N05 | Бюджет/теги/лимиты | `docs/costs.md` | IaC-метки/лимиты есть; бюджет не согласован, платных ресурсов 0 | BLOCKED |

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
| 16 | БД недоступна | нет ложного ACK, независимый алерт | `test_readiness` | PASS (локально), внешняя функция BLOCKED |
| 17 | Подмена company_id | нет доступа | `test_tenant` | PASS |
| 18 | Prompt injection | нет секретов/критических действий | `test_agents` | PASS |
| 19 | Сбой очереди | заявки сохранены, доставка из outbox | `test_outbox` | PASS |
| 20 | Удаление файла | версия восстановлена, hash совпал | `test_documents` | PASS |

## 3. Сводные результаты прогона

```text
ruff check backend simulators tests functions scripts → All checks passed!
mypy backend                                          → Success: no issues found in 71 source files
pytest                                                → 148 passed, 1 warning in 32.19s
terraform fmt -check -recursive infrastructure/terraform → exit 0
terraform validate                                    → Success! The configuration is valid.
backup_check.sh (локально)                            → RESTORE VERIFIED: critical row counts match
load_test.py (локально)                               → p95 157.3 ms, 200/200 ok
```

## 4. Что именно не подтверждено

| Пункт | Почему | Как закрыть |
|---|---|---|
| Облачный контур | `apply` не выполнялся, платные ресурсы запрещены без согласования | Согласовать бюджет, выполнить plan/apply, проверить порты/TLS |
| Cloud Function | Не развёрнута | Создать функцию/триггер, проверить `database_external` при остановленной VM |
| Managed PostgreSQL RPO/RTO | Нет кластера/бэкапов | Развернуть, выполнить restore drill, измерить |
| N02 в облаке | Нет стенда | Прогнать load test на согласованной конфигурации |
| Реальная amoCRM | Нет тестового аккаунта/документации | Получить доступ, подтвердить поля/лимиты/токены, добавить contract-тесты |
| DataLens/Monium/Lockbox | Нет доступа/ресурсов | Подключить после согласования |
| Antivirus | Не реализован | Внедрить сканер для коммерческого контура |
| HA/SLA | Одна VM | Отдельный этап после измерений |

## 5. Протокол

Для каждого прогона фиксируется: дата, commit, окружение, команда, результат, артефакт. Итоговый прогон — `docs/evidence/acceptance-run.md`. Скриншоты не должны содержать токены, cookie, платёжные данные и лишние идентификаторы. Неподтверждённые пункты остаются `BLOCKED`/`NOT RUN`, а не `PASS`.