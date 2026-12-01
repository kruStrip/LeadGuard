# LeadGuard — резервное копирование и восстановление

## 1. Политика

| Параметр | Значение |
|---|---|
| Целевой RPO | ≤ 1 ч (PostgreSQL) |
| Целевой RTO | ≤ 4 ч |
| Полная копия | ежедневно, `pg_dump --format=custom` |
| WAL/непрерывное архивирование | для managed PostgreSQL — средствами облака; в учебном контуре не подтверждено |
| Хранение | защищённое хранилище вне VM; минимум 7 дней для учебного, больше — по требованию |
| Шифрование | шифрование хранилища и TLS при передаче; ключи вне дампа |
| Проверка | restore drill после изменения схемы и не реже 1 раза в месяц |
| Доступ | только DevOps/DBA, аудит доступа |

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

**Статус:** локальный drill PASS и restore drill на облачной VM PASS (1000 leads, counts + SHA-256, RTO 1 с на 532 KB синтетики). На VM используется локальный PostgreSQL; managed PostgreSQL не создавался. RPO продового объёма и управляемый отказ — **NOT RUN/BLOCKED**.

Во время прогона найден и исправлен дефект: скрипт обращался к таблице `audit_log` вместо фактической `audit_logs`. После исправления проверка проходит.

## 5. Хранение и ротация

- Каждый день — новая копия, минимум 7 дней.
- Отдельно хранить копию перед миграцией/релизом.
- Старые копии удалять по политике, не оставлять в publicly readable bucket.
- Проверять контрольную сумму перед восстановлением.
- Не хранить дампы на той же VM, что и БД, если это единственная копия.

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
