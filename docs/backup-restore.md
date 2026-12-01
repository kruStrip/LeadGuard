# LeadGuard — резервное копирование и восстановление

## 1. Политика

| Параметр | Значение |
|---|---|
| Целевой RPO | ≤ 1 ч (PostgreSQL) — цель; фактический RPO учебного контура равен интервалу дампа (24 ч) |
| Целевой RTO | ≤ 4 ч |
| Полная копия | ежедневно, `pg_dump --format=custom`; на VM — таймер `leadguard-backup.timer` |
| WAL/непрерывное архивирование | не настроено: локальный PostgreSQL без WAL-архивации; для managed — средствами облака |
| Хранение | `/var/backups/leadguard` на той же VM, root-only, 14 дней; **off-site копия** в Object Storage, 30 дней |
| Шифрование | дампы не шифруются отдельно; ключи/секреты в дамп не входят; шифрование хранилища не заявляется |
| Проверка | restore drill после изменения схемы и не реже 1 раза в месяц |
| Доступ | только root на VM; аудит доступа — журнал systemd |

Копии не содержат секретов приложения/CRM, но могут содержать синтетические персональные поля. В учебном контуре реальные данные запрещены.

## 2. Что считается резервной копией

- `pg_dump` custom-формат + SHA-256.
- Отчёт о restore drill (`report.json`) с временем, hash, контрольными count.
- Конфигурация (Terraform/state — отдельно и защищённо), `.env.example` (без секретов).
- Документы при `STORAGE_BACKEND=local` — отдельная копия каталога; при S3 — версионирование bucket.
- Не считается копией: SQLite-файл, `pg_dump` без проверки восстановления, дамп в репозитории.

## 3. Создание копии

```bash
umask 077
stamp=$(date -u +%Y%m%dT%H%M%SZ)
pg_dump --format=custom --no-owner --no-privileges \
  --file="/secure/backups/leadguard-$stamp.dump" "$SOURCE_DSN"
sha256sum "/secure/backups/leadguard-$stamp.dump" | tee "/secure/backups/leadguard-$stamp.sha256"
```

Для managed PostgreSQL использовать также встроенные backup-политики и PITR, если они согласованы и оплачены. Наличие кнопки в консоли не доказывает восстановимость: нужен drill.

### Автоматический backup на VM (установлен 2026-12-01)

```bash
# один раз, root
sudo install -m 0755 infrastructure/backup/leadguard-backup.sh /usr/local/sbin/leadguard-backup.sh
sudo install -m 0644 infrastructure/systemd/leadguard-backup.{service,timer} /etc/systemd/system/
sudo install -m 0644 infrastructure/systemd/leadguard-backup.tmpfiles.conf /etc/tmpfiles.d/leadguard-backup.conf
sudo systemd-tmpfiles --create /etc/tmpfiles.d/leadguard-backup.conf
sudo systemctl daemon-reload && sudo systemctl enable --now leadguard-backup.timer
```

- Расписание: `03:30 UTC`, `Persistent=true`, `RandomizedDelaySec=600`; retention `BACKUP_RETENTION_DAYS=14`.
- DSN: `/root/leadguard-migrate.dsn` (0600). Скрипт переводит SQLAlchemy-схему `postgresql+psycopg://` в `postgresql://`, проверяет формат и удаляет частичный дамп при любой ошибке.
- Целостность: `pg_restore --list` до записи `.sha256`; битый архив не считается успешным.
- Каталог `/var/backups/leadguard` — `0700 root:root`; пользователь приложения не может перезаписать или удалить копии.
- Проверка: `systemctl list-timers leadguard-backup.timer`, затем `journalctl -u leadguard-backup -n 20`.

Первый прогон: dump 549 995 B, SHA-256 `a666d4bb5fa1e67e299b3ef1d24235cda8cc2695cae1bf69f03172b7f22fabe7`. Артефакт восстановлен во временную БД и сверен с источником: 1000 заявок совпали, `BACKUP_ARTIFACT_VERIFIED`.

### Off-site копия в Object Storage (настроена 2026-12-01)

- Bucket `leadguard-offsite-b1g1dkpiqk5a1e82n84t`, приватный, versioning включён, лимит 1 GiB (free tier — 1 ГБ).
- Скрипт после локального дампа загружает `<prefix>/leadguard-<stamp>.dump` и `.dump.sha256` через `aws s3` (awscli 1.46.3 в `/opt/awscli`), проверяет `ContentLength` у загруженного объекта и удаляет копии старше `BACKUP_S3_RETENTION_DAYS=30`.
- Статические ключи S3 **не лежат на диске**: скрипт получает их из Lockbox-секрета `leadguard-backup-s3` (`lockbox.payloadViewer` у SA ВМ), авторизуясь metadata-токеном ВМ. Ключи живут только в переменных процесса.
- Версия снимка: `postgres/leadguard-20261201T181906Z.dump`, 629 368 B, SHA-256 `1109bac45a19c6bae2941d89df6305f0795f7f8b7c6059b0f003b1a3fc2ff84a`.
- Restore drill **из Object Storage** (скачивание → `sha256sum -c` → `pg_restore` во временную БД → сверка counts): PASS; `OFFSITE_RESTORE_VERIFIED`. Подробности — [`docs/evidence/offsite-restore.md`](evidence/offsite-restore.md).

**Остаточное ограничение:** off-site копия лежит в том же облаке и том же платёжном аккаунте, что и ВМ. Это защищает от потери диска/ВМ, но не от потери аккаунта; второй регион/провайдер не настраивался (бюджет). Шифрование на клиенте не выполняется: дампы не содержат секретов, но могут содержать синтетические персональные данные.

## 4. Проверка восстановлением

Скрипт `scripts/backup_check.sh`:

```bash
SOURCE_DSN='postgresql://.../leadguard' \
TARGET_DSN='postgresql://.../leadguard_restore' \
BACKUP_WORKDIR=/secure/backups/drill \
scripts/backup_check.sh
```

Требования:

- target — отдельная **пустая** БД;
- source ≠ target (скрипт отказывается);
- роль имеет права на restore, но не является суперпользователем без необходимости;
- после проверки target удаляется/пересоздаётся.

Скрипт сравнивает `leads`, `outbox`, `delivery_attempts`, `documents`, `checks`, `audit_logs`, `companies`, печатает SHA-256 и пишет `report.json`. Расхождение — exit 1.

### Фактический локальный прогон 2026-12-01

Окружение: Docker PostgreSQL 17.12, dev-БД `leadguard`, пустая `leadguard_restore_check`, локальный `pg_dump`/`pg_restore`.

```text
dumping schema and data to /tmp/opencode/leadguard-backup/leadguard.dump
1bbbfb565ef8fed61e42da8573c2321473f4229ce44d858cb11e9fb2f8248526  leadguard.dump
restoring into the prepared empty target
source counts:
audit_logs,6
checks,9
companies,3
delivery_attempts,894
documents,1
leads,1000
outbox,1000
restored counts: (совпадают)
RESTORE VERIFIED: critical row counts match
```

**Статус:** локальный drill PASS и restore drill на облачной VM PASS (1000 leads, counts + SHA-256, RTO 1 с на 532 KB синтетики). Дополнительно проверен артефакт автоматического backup: 1000 заявок совпали, `BACKUP_ARTIFACT_VERIFIED`. Off-site артефакт из Object Storage также скачан, проверен по SHA-256 и восстановлен во временную БД: `OFFSITE_RESTORE_VERIFIED`. На VM используется локальный PostgreSQL; managed PostgreSQL не создавался. Отказ локального PostgreSQL проверен учением (readiness 503, алерт `firing`); управляемый отказ managed-кластера и RPO near-zero — **BLOCKED** (managed не оплачивается).

Во время прогона найден и исправлен дефект: скрипт обращался к таблице `audit_log` вместо фактической `audit_logs`. После исправления проверка проходит.

## 5. Хранение и ротация

- Каждый день — новая копия; на VM retention 14 дней.
- Отдельно хранить копию перед миграцией/релизом.
- Старые копии удалять по политике, не оставлять в publicly readable bucket.
- Проверять контрольную сумму перед восстановлением.
- Off-site копия хранится 30 дней; bucket приватный, versioning включён, лимит 1 GiB; статические ключи S3 выдаются из Lockbox только на время прогона.

## 6. Восстановление

Полный порядок — в [`docs/runbooks/restore.md`](runbooks/restore.md). Кратко:

1. Остановить приём и воркеры.
2. Выбрать проверенную копию.
3. Восстановить в отдельную БД.
4. Сверить count/связи/версию Alembic.
5. Переключить DSN, запустить API и воркеры.
6. Smoke test, сверка, проверка новых заявок.
7. Зафиксировать фактические RPO/RTO и evidence.

## 7. Критерии готовности

- Есть копия за последние 24 ч (или согласованный период).
- Есть успешный restore drill с совпадением контрольных данных.
- Восстановление укладывается в RTO либо ограничение честно зафиксировано.
- Секреты не входят в копию и не попадают в отчёты.
- Ответственные и контакты эскалации известны.
