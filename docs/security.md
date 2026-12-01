# LeadGuard — безопасность, RBAC и модель угроз

**Статус:** прикладные меры реализованы и проверены; облачные меры проверены частично (security group, loopback-bind, systemd-hardening, Lockbox для ключей backup, off-site копия). Audit Trails, TLS БД и Cloud Backup не настроены; публичный TLS веб-слоя выпущен и проверен 2026-12-01 (`docs/evidence/public-tls.md`). Документ не является юридическим заключением.

## 1. Принципы

1. Tenant isolation на уровне приложения + составные FK в БД. `company_id` из запроса не доверенный.
2. RBAC проверяется в backend для каждого объекта и каждого AI-инструмента.
3. Секреты не хранятся в Git/логах/скриншотах/фикстурах; в БД — только ссылки.
4. Периметр: публично открыт только SSH из доверенного CIDR и веб-порты 80/443 для демонстрационного домена; PostgreSQL, API и metrics остаются на loopback. Публичный веб — осознанное отклонение от буквального N01, зафиксированное в `docs/acceptance.md`.
5. Ошибки API не раскрывают stack trace, SQL и сырые ответы CRM.
6. LLM и внешние ответы считаются недоверенными данными.

## 2. Матрица ролей

Ч — чтение, И — изменение, П — повтор после проверки, А — агрегаты (без PII-строк), М — метаданные.
`*` — только назначенные компании и минимально необходимые поля.

| Возможность | Владелец | Сопровождение | Техник | Аналитик | ИБ | Админ платформы |
|---|---|---|---|---|---|---|
| Заявки: список/карточка | Ч | Ч* | Ч* | А | М | — |
| Заявки: retry/verify | — | — | П* | — | — | — |
| Интеграции | Ч/И | Ч/И* | Ч/И* | Ч* | М | — |
| Источники | Ч/И | Ч/И* | Ч/И* | Ч* | М | — |
| Инциденты | Ч | Ч* | Ч/И/П* | Ч* | Ч/И* | — |
| Отчёты | Ч/И | Ч/И* | Ч* | Ч/И* | М | — |
| Документы | Ч/И | Ч/И* | Ч* | Ч* | Ч* | — |
| Участники/роли | Ч/И | — | — | — | — | — |
| Аудит | — | — | — | — | Ч | Ч |
| Мониторинг | Ч | — | Ч | Ч | Ч | Ч |
| Демо-лаборатория | И | И | И | — | — | И |
| AI-ассистент | И | И | И | И | И | — |
| Платформенная админка | — | — | — | — | — | Ч |

Ограничения:
- Владелец управляет участниками своей компании, но не облачным IAM.
- Администратор ВМ не имеет доступа к клиентским данным по умолчанию; IAM/ОС отделены от RBAC сайта.
- AI-агент действует с полномочиями пользователя и своей роли; критических операций нет.
- Аналитик не получает строки с персональными данными, только агрегаты.

## 3. Аутентификация и сессии

- Argon2id (`argon2-cffi`), уникальная соль на пароль.
- Сессия: случайный 256-битный токен, в БД — SHA-256; cookie `HttpOnly`, `SameSite=Lax`, `Secure` в production, TTL по умолчанию 12 ч, отзыв и истечение.
- CSRF: double-submit токен, привязанный к сессии; обязателен для всех небезопасных методов cookie-auth.
- Ограничение попыток: окно 15 минут, 5 неудач на логин+IP, временная блокировка; события в аудите.
- Источник: HMAC-SHA256 по `timestamp + "\n" + body`, окно ±300 с, защита от повторов через `source_event_id` и журнал.
- Сравнение секретов — `hmac.compare_digest`.

## 4. Модель угроз

| Угроза | Меры | Остаточный риск | Тест |
|---|---|---|---|
| Кража source key | HMAC, allowlist источника, ротация, минимальные права, аудит | Ключ на стороне клиента | contract/security: bad signature, stale timestamp |
| Повтор запроса | Уникальный `source_event_id`, payload hash, идемпотентный ответ | Долгое хранение ID | integration: replay |
| Подмена tenant (`company_id`) | company из membership/сессии, составные FK, 404 | Ошибка в новом запросе | security: cross-tenant |
| Утечка токенов CRM | secret_ref, Lockbox, маскирование, нет токенов в логах | Оператор с доступом к среде | unit: logging scrub |
| Конкурентный retry | lease, SKIP LOCKED, state machine, предусловия | Ошибка внешней CRM | integration: concurrency |
| Недоступность БД/очереди | нет ложного ACK, outbox, независимые проверки | Простой | resilience |
| Недоверенный payload / prompt injection | валидация, лимиты, экранирование, инструменты read-only | Модель может ошибиться в тексте | AI tests |
| Злоупотребление экспортом | RBAC, лимиты строк, аудит | Инсайдер | security |
| Публичный бакет/S3 | приватный бакет, backend-выдача, краткоживущие ссылки | Ошибка IAM | review/IaC |
| Неверные IAM | минимальные роли, MFA, отдельные SA | Человеческий фактор | cloud review |
| Несанкционированное изменение статуса | RBAC + аудит + доменные предусловия | — | unit/integration |
| SQL injection | параметризованные запросы ORM, отсутствие raw SQL из ввода | — | security |
| XSS | автоэкранирование Jinja, CSP, `textContent` в JS | Нулевой при соблюдении | security |
| SSRF | CRM URL только из конфигурации, allowlist хостов, таймауты | Компрометация конфигурации | unit |
| Загрузка активных файлов | allowlist типов, magic bytes, размер, SHA-256, карантин | AV не входит в учебный контур | unit |

## 5. Прикладные меры в коде

- `core/security.py`: пароли, токены, CSRF, HMAC, маскирование.
- `api/deps.py`: `get_current_user`, `get_membership`, `require_permission`, `get_verified_company`.
- `modules/audit`: запись действий; безопасные детали без payload.
- `core/logging.py`: JSON-логи, request/trace ID, scrub секретов.
- Rate limiting: логин и ingest через `core/ratelimit.py` (in-memory для одного процесса; для нескольких процессов — Redis/БД, PLANNED).
- CSP, X-Frame-Options, nosniff, Referrer-Policy в middleware.

## 6. Облачные меры (фактически проверено / не настроено)

- Security Groups `leadguard-app`: ingress 22 из доверенного CIDR, 6432 из app-подсети, **80/443 с `0.0.0.0/0`** для публичного демо-домена (правила подписаны ACME/HTTPS); 5432/8000/9090/9100/9115 наружу не открыты. Egress: 443/53/123 и TCP 9443 только к OAuth-хосту GigaChat. Публичный веб — отклонение от N01, см. `docs/acceptance.md`.
- OS: Ubuntu 24.04 LTS, отдельный системный пользователь `leadguard`, systemd-hardening. Nginx слушает публичные 80/443 (TLS 1.2/1.3, HSTS, ACME + redirect), API и PostgreSQL остаются на loopback. Сертификат Let's Encrypt действителен до 2027-03-01, продление — `certbot.timer`.
- IAM: сервисный аккаунт `leadguard-vm` (`ajeh58occpjh24kg49s`) привязан к ВМ; роли на folder: `storage.editor`, `lockbox.payloadViewer`, `viewer`. Ключи Object Storage не лежат на диске — читаются из Lockbox в tmpfs `/run/leadguard/runtime.env` (`0600 leadguard:leadguard`) и удаляются при остановке.
- Object Storage: приватные бакеты `leadguard-offsite-…` (off-site backup/WAL/base) и `leadguard-documents-…` (документы, versioning, квота 1 ГиБ, lifecycle 3 дня). Анонимные GET/LIST → 403.
- Lockbox: секреты `leadguard-backup-s3` (off-site ключи), `leadguard-documents-s3` (ключи документов) и `leadguard-watchdog` (Telegram). Payload читает только соответствующий SA; версии в журналы и Git не попадают. Прочие секреты приложения по-прежнему в `/etc/leadguard/leadguard.env` (root:leadguard 0640), `/etc/leadguard/alerting.env` (0640) и `/root/leadguard-migrate.dsn` (0600).
- Audit Trails, Security Deck: **не подключены**.
- TLS БД: **не настроен** — локальный PostgreSQL слушает loopback без TLS; порт 6432 зарезервирован под будущий managed-контур.
- Cloud Backup: managed-сервис **не настроен**; работает ежедневный локальный `pg_dump` (`/var/backups/leadguard`, root-only, 14 дней) + off-site копия в приватный bucket Object Storage (`leadguard-offsite-b1g1dkpiqk5a1e82n84t`, versioning, 30 дней). Restore drill из off-site копии пройден (`OFFSITE_RESTORE_VERIFIED`). Дополнительно `pg_receivewal` непрерывно архивирует WAL, ежедневный `pg_basebackup` снимает базу; PITR проверен (`PITR_VERIFIED`, RPO ≈ 1 мин).
- Мониторинг: Prometheus `127.0.0.1:9090`, node_exporter `127.0.0.1:9100`, blackbox_exporter `127.0.0.1:9115`. Наружу не публикуются, доступ — через SSH-туннель. Alertmanager не устанавливался: `leadguard-alerts.service` опрашивает локальный Prometheus API и отправляет одно сообщение на переход firing/recovery в Telegram (`api.telegram.org`). Это внешний канал, поэтому в сообщения уходят только имена алертов, severity и текст аннотаций; секреты и данные заявок не отправляются. Недоставленное сообщение повторяется на следующем опросе; состояние — `/var/lib/leadguard/telegram-alerts.json` (0600). Токен бота лежит только в `/etc/leadguard/alerting.env` (0640 root:leadguard), в Git и журнал не попадает. Полный отказ VM/сети дополнительно наблюдает внешняя Cloud Function `leadguard-watchdog` с таймером 5 минут (`docs/evidence/external-watchdog.md`).
- Релизы: только `scripts/deploy.sh` из `/srv/leadguard.git`; `SMOKE_PASSWORD` обязателен, миграции идут отдельной ролью `leadguard_migrate`, приложение DDL не имеет.
- UFW/Fail2ban: **не настраивались**; входящий доступ ограничен security group.

## 7. 152-ФЗ и коммерческий контур

До работы с реальными данными требуется: определить роли оператора/обработчика, правовые основания, цели, сроки, порядок удаления, локализацию, договоры поручения, уведомление РКН, порядок реагирования на инциденты, оценку передачи данных в AI и третьим лицам. Размещение в РФ само по себе не доказывает соответствие. Учебные данные — только синтетические.

## 8. Политика хранения

| Данные | Срок (учебный) | Механизм |
|---|---|---|
| События/логи приложения | 30 дней | ротация, JSON-логи |
| Audit logs | 180 дней | БД, экспорт |
| Документы | по политике клиента; версии сохраняются | Object Storage versioning |
| Сессии | 12 ч | очистка scheduler |
| Синтетический seed | до пересоздания | идемпотентный seed |
