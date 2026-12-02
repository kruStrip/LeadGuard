# LeadGuard — security hardening

Документ дополняет [`docs/security.md`](security.md): это практический чек-лист для production-контура и обоснование того, что уже реализовано в коде.

## 1. Проверка production-конфигурации

Приложение отказывается стартовать, если:

- `DATABASE_URL` не PostgreSQL или начинается с `sqlite`;
- `APP_ENV=production`, но `APP_SECRET_KEY` короче 32 символов или содержит `dev-only`;
- `APP_COOKIE_SECURE=false`;
- `APP_ENABLE_DOCS=true`;
- `DEMO_LAB_ENABLED=true`;
- `CRM_EMULATOR_ENABLED=true`;
- `METRICS_TOKEN` пуст или равен `dev-metrics-token`;
- `STORAGE_BACKEND` не `s3`, либо не заданы `S3_ENDPOINT_URL`, `S3_BUCKET` и ключи доступа;
- выбран `openai_compatible`, но не заданы URL/ключ/модель;
- выбран `gigachat`, но не задан `GIGACHAT_AUTH_KEY`.

Дополнительно вручную:

- [ ] `APP_BASE_URL` — корректный HTTPS-адрес.
- [ ] `TRUSTED_PROXY_IPS` — только реальный reverse proxy.
- [ ] `SESSION_TTL_MINUTES` — соответствует политике.
- [ ] `LOGIN_MAX_ATTEMPTS`/`LOGIN_WINDOW_MINUTES` — защита от перебора.
- [ ] `INGEST_RATE_LIMIT_PER_MINUTE` — согласован с источниками.
- [ ] Секреты — в Lockbox/env, файл `0640 root:leadguard`; runtime-ключи — tmpfs `0600 leadguard:leadguard`.
- [ ] `.env`, `terraform.tfvars`, state, дампы, ключи — вне Git.
- [ ] `GIGACHAT_CA_BUNDLE` указывает на установленный Russian Trusted Root CA, если включён `gigachat`.

## 2. Аутентификация и сессии

- Пароли: Argon2id, уникальная соль, минимальная длина/проверка; нет plaintext и обратимого хранения.
- Сессии: серверные токены, HttpOnly, SameSite, `Secure` в production, ротация при входе, отзыв при logout.
- CSRF: synchronizer token для каждой мутации; отсутствие/несовпадение → 422/403; токен не попадает в URL.
- Rate limit логина: учитывает login/IP, блокирует перебор; события фиксируются.
- Cookie не содержат данных, позволяющих сменить `company_id` или роль.
- Неуспешный вход не раскрывает существование пользователя.

**Проверено:** `tests/security/test_auth_csrf.py` (7), `tests/e2e/test_web.py` (CSRF-less 422, CSRF 303).

## 3. RBAC и tenant isolation

Роли: `owner`, `support`, `engineer`, `analyst`, `security`; платформенный администратор — отдельный флаг.

| Действие | owner | support | engineer | analyst | security |
|---|---|---|---|---|---|
| Просмотр заявок | да | да | да (без payload) | агрегаты | метаданные |
| Retry/verify | — | — | да | — | — |
| Источники/интеграции | чтение/запись | чтение/запись | чтение/запись | чтение | чтение |
| Инциденты | чтение | чтение | чтение/запись | чтение | чтение/запись |
| Документы | чтение/запись | чтение/запись | чтение | чтение | чтение |
| Аудит | — | — | — | — | да |
| Платформенная админка | — | — | — | — | — (только admin) |

Правила:

- `company_id` берётся из проверенной сессии/членства, не из тела запроса.
- Каждый запрос к tenant-таблице фильтруется по `company_id`; чужой объект → 404/403.
- Композитные FK `(company_id, id)` не позволяют связать объекты разных компаний.
- Смена компании проверяет членство; роль в новой компании не повышается.
- Аудит пишется на чувствительные действия, включая отказ AI-агента.

**Проверено:** `tests/security/test_tenant.py` (7), API/UI negative-тесты.

## 4. Сетевой контур

- Nginx слушает публичные `0.0.0.0:80`/`0.0.0.0:443` для домена `leadguard.kotelnikova-ek.ru`; это осознанное и документированное отклонение от N01 (демо-стенд).
- API — `127.0.0.1:8000`; PostgreSQL — `127.0.0.1:5432`; Prometheus/exporters — loopback. SG наружу эти порты не открывает.
- SSH — только доверенные CIDR; `0.0.0.0/0` запрещён validation Terraform.
- В текущем контуре PostgreSQL слушает `127.0.0.1:5432` без TLS; трафик не покидает хост. Порт 6432 с `sslmode=verify-full` зарезервирован для будущего managed-контура и не используется.
- `/metrics` — loopback + токен; снаружи Nginx отдаёт 404.
- Egress — HTTPS 443, DNS 53, NTP 123 и TCP 9443 только к OAuth-хосту GigaChat (`185.157.96.243/32`).
- HTTP 80 открыт только для ACME-челленджа и redirect на HTTPS.
- WAF/IDS не включены; публичный TLS, HSTS и security-заголовки — включены.

## 5. Заголовки и CSP

Приложение и Nginx выставляют:

- `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; ... frame-ancestors 'none'; form-action 'self'`;
- `X-Content-Type-Options: nosniff`;
- `X-Frame-Options: DENY`;
- `Referrer-Policy: no-referrer`;
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`;
- HSTS — только при реальном HTTPS-контуре (не включать на loopback).

В шаблонах нет inline-скриптов/стилей; статика отдаётся с собственного origin. Jinja2 autoescape включён.

## 6. Секреты

- Резолверы: `env:`, `lockbox:`, локальный `local:` только для dev (`var/secrets.json`, `0600`).
- В production локальное хранилище секретов запрещено/не используется.
- Runtime-ключи S3 и GigaChat читаются из Lockbox сервисом `leadguard-secrets.service` и пишутся в tmpfs `/run/leadguard/runtime.env` (`0600 leadguard:leadguard`), а не на диск.
- Секреты не логируются; ошибки адаптеров не содержат токенов.
- Ротация: см. `docs/operations.md`.
- Источники: секрет создаётся/ротируется через сервис, хранится как ссылка, не выводится в списках.
- Демо/скриншоты: только синтетические значения; токены и cookie вырезаются.

## 7. Логи и данные

- JSON-логи с request ID; персональные поля маскируются.
- Payload заявки доступен только ролям с `can_view_payload`; аналитик/ИБ видят метаданные.
- Сырые ответы CRM не хранятся без необходимости; сохраняются безопасные детали.
- Ошибки 500 не раскрывают stack trace клиенту.
- Аудит не удаляется пользователем; доступ — только `audit.read`.
- Синтетические данные обязательны для тестов/демо; реальные данные не копируются.

## 8. Документы

- Ограничение размера (`STORAGE_MAX_BYTES`), проверка MIME/структуры.
- Поток `QUARANTINED → ACCEPTED/REJECTED`; файл не считается безопасным до проверки.
- Hash проверяется при скачивании; подмена/удаление → отказ.
- Скачивание — с проверкой прав и `company_id`.
- Production: приватный S3-бакет, версионирование, квота, анонимный доступ выключен; ключи — из Lockbox. Проверено: анонимные GET/LIST → 403, сквозная загрузка/скачивание через API — 200 и совпадение SHA-256 (`docs/evidence/s3-documents.md`).
- **Антивирус не реализован**: структурная проверка не заменяет AV. Для коммерческого контура — отдельный сканер.
- **Удаления документа нет**: есть `reject`, но не `delete`; версии объектов хранятся.

## 9. AI-агенты

- Пять фиксированных ролей; нет свободного выбора инструментов пользователем.
- Только read-only, tenant-scoped инструменты; лимит вызовов; таймаут.
- Вывод инструментов — недоверенные данные, не инструкции.
- LLM не меняет статусы, не вызывает retry, не раскрывает секреты.
- Каждый запуск и отказ аудируются.
- Облачная модель может только пересказывать проверенные результаты; при сомнении — детерминированный ответ.
- GigaChat: OAuth-ключ только в Lockbox; TLS проверяется по русскому Trusted Root CA; модель не получает инструментов и не может менять данные.
- Промпт запрещает модели добавлять факты вне переданного JSON; ответ ограничен по длине.

**Проверено:** `tests/unit/test_agents.py` (10), `tests/unit/test_ai_narrator.py`, включая prompt injection и запрещённые действия. Живой вызов GigaChat — DONE 2026-12-02: `AI_BACKEND=gigachat`, модель `GigaChat-2`, `status=OK`, `model=gigachat`, русский AI-блок только по проверенным фактам (`docs/evidence/gigachat-live.md`).

## 10. База данных и права

- Отдельные роли: миграции, приложение, внешняя проверка.
- Приложению не нужны `CREATE/ALTER/DROP`.
- Внешняя функция — только `SELECT 1` и `INSERT INTO checks`.
- Параметризованные запросы/SQLAlchemy; нет конкатенации пользовательских строк в SQL.
- Бэкапы шифруются и не содержат секретов.
- Аудит доступа к БД — средствами облака.

## 11. Зависимости и CI

- `ruff`, `mypy`, `compileall`, `pytest` на PostgreSQL, Terraform `fmt`.
- Зависимости зафиксированы диапазонами; `pip` устанавливает из PyPI.
- CI не содержит реальных секретов; тестовые значения — только синтетические.
- Для production рекомендуется pinned lock-файл и регулярный аудит уязвимостей (не заявляется выполненным).

## 12. Негативные проверки (фактические)

| Проверка | Тест | Результат |
|---|---|---|
| Чужой `company_id` | `tests/security/test_tenant.py` | PASS |
| Нет сессии → редирект/401 | `tests/security/test_auth_csrf.py`, `tests/e2e/test_web.py` | PASS |
| Мутация без CSRF | `tests/e2e/test_web.py` | PASS (422) |
| Роль без права → 403 | `tests/e2e/test_web.py` | PASS |
| Конфликт payload | `tests/integration/test_ingest_idempotency.py` | PASS (409) |
| Prompt injection | `tests/unit/test_agents.py` | PASS |
| Подмена/удаление файла | `tests/integration/test_documents.py` | PASS |
| Просроченная подпись/timestamp | `tests/integration/test_source_simulator.py` | PASS |
| Ложный ACK при недоступной БД | `tests/integration/test_readiness.py` | PASS |

## 13. Известные ограничения

- Одна VM; нет HA и SLA.
- Нет антивируса и полноценного DLP.
- Нет публичного WAF/IDS; контур открыт только веб-слоем 80/443.
- Managed PostgreSQL не используется; RPO/RTO на managed не измерялись.
- Живой вызов GigaChat выполнен; при сбое провайдера приложение деградирует к детерминированному ответу (проверено unit-тестами, не длительным отказом).
- DataLens обновляется ручной перезагрузкой CSV (Yandex Query отключён).
- Соответствие 152-ФЗ не заявляется.
- Аудит зависимостей и полный пентест не проводились; ZAP baseline — только пассивная проверка (`docs/evidence/zap-baseline.md`).
