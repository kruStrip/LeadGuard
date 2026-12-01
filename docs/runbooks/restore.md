# Runbook — восстановление после потери/повреждения PostgreSQL

**Сценарии:** БД недоступна, повреждена, требуется откат после неудачной миграции, нужно восстановить усечённые данные.
**Цель:** вернуть согласованный источник истины, не создать ложных ACK и дублей, подтвердить целостность.
**Ориентир:** RPO ≤ 1 ч, RTO ≤ 4 ч для PostgreSQL (цель, не подтверждена в облаке).

## 1. Немедленные действия

1. Объявить инцидент; назначить ответственного.
2. **Остановить приём, если БД реально недоступна**: источник не должен получать ложный ACK. Проверить `/health/ready` и алерт.
3. Остановить воркеры, чтобы не выполнялись вызовы CRM на неполных данных:

```bash
sudo systemctl stop leadguard-publisher leadguard-delivery leadguard-reconcile leadguard-checks
# API можно оставить для диагностики, но не для записи; при сомнении остановить и его
sudo systemctl stop leadguard-api
```

4. Зафиксировать время, симптомы, последние релизы/миграции, request_id, алерты. Не перезаписывать улики.
5. Не выполнять `DROP`, `TRUNCATE`, повторный `initdb` и автоматический downgrade «наугад».

## 2. Выбор копии

- Последняя проверенная копия перед инцидентом.
- Для отката миграции — копия до релиза.
- Проверить: дата, SHA-256, размер, журнал предыдущего restore drill.
- Убедиться, что копия не содержит реальных данных, если она будет использована в учебном контуре.

## 3. Подготовка цели

Восстановление выполняется в **отдельную пустую БД**, а не поверх источника.

```bash
export TARGET_DSN='postgresql://leadguard_restore:<secret>@<host>:6432/leadguard_restore?sslmode=verify-full'
psql "$TARGET_DSN" -c 'SELECT 1'
```

Проверить, что target ≠ source и БД пуста (кроме системных объектов). Права роли — минимально необходимые.

## 4. Восстановление

```bash
pg_restore --clean --if-exists --no-owner --no-privileges \
  --dbname="$TARGET_DSN" /secure/backups/leadguard-<stamp>.dump
```

Если используется plain SQL:

```bash
psql "$TARGET_DSN" -v ON_ERROR_STOP=1 -f /secure/backups/leadguard-<stamp>.sql
```

Ошибки не игнорировать. `--clean` допустим только для подготовленной пустой цели.

## 5. Проверка целостности

```sql
-- контрольные количества
SELECT 'companies', count(*) FROM companies
UNION ALL SELECT 'users', count(*) FROM users
UNION ALL SELECT 'sources', count(*) FROM sources
UNION ALL SELECT 'leads', count(*) FROM leads
UNION ALL SELECT 'outbox', count(*) FROM outbox
UNION ALL SELECT 'delivery_attempts', count(*) FROM delivery_attempts
UNION ALL SELECT 'documents', count(*) FROM documents
UNION ALL SELECT 'checks', count(*) FROM checks
UNION ALL SELECT 'audit_log', count(*) FROM audit_log;

-- нет осиротевших заявок
SELECT count(*) FROM leads l
LEFT JOIN companies c ON c.id = l.company_id
WHERE c.id IS NULL;

-- нет заданий без заявки
SELECT count(*) FROM outbox o
LEFT JOIN leads l ON l.id = o.lead_id AND l.company_id = o.company_id
WHERE l.id IS NULL;

-- статусы не противоречат подтверждению
SELECT status, count(*) FROM leads GROUP BY status ORDER BY 1;
```

Сравнить с эталоном из `scripts/backup_check.sh`/отчёта drill. Расхождение — стоп, не переключать трафик.

Дополнительно:

```bash
.venv/bin/python -m alembic current
.venv/bin/python -m alembic check
```

Версия схемы должна совпадать с ожидаемой для релиза.

## 6. Переключение

1. Обновить DSN приложения/воркеров на восстановленную БД (Lockbox/env).
2. Запустить API: `systemctl start leadguard-api`; проверить `/health/ready`.
3. Запустить воркеры: publisher, delivery, reconcile, checks.
4. Smoke test:

```bash
.venv/bin/python scripts/smoke_test.py --base-url http://127.0.0.1:8000 \
  --login admin --password '<demo-password>' --metrics-token '<token>'
```

5. Проверить очередь: не должно быть массы «просроченных» lease; при необходимости дождаться истечения lease, не удалять задания вручную.
6. Запустить сверку и убедиться, что неопределённые исходы не стали `DELIVERED` без доказательства.
7. Проверить, что новые заявки принимаются, доставляются и подтверждаются.

## 7. После восстановления

- Включить приём только после успешной проверки.
- Сообщить пользователям о возможном разрыве данных (RPO).
- Разобрать причину: миграция, диск, сеть, человеческая ошибка.
- Обновить `docs/evidence/` фактическим временем, копией, результатом; без секретов.
- Проверить необходимость ротации секретов, если копия/доступ могли быть скомпрометированы.
- Запланировать повторный drill.

## 8. Критерии успеха

- `health/ready` = 200.
- Контрольные count совпадают с эталоном (или расхождение объяснено и принято).
- Нет осиротевших строк и нарушений tenant-связей.
- Smoke test пройден.
- Очередь обрабатывается, новые заявки доставляются.
- RPO/RTO зафиксированы фактически, а не предположены.

## 9. Запрещено

- Восстанавливать поверх работающей БД без отключения приложения.
- Игнорировать ошибки `pg_restore`.
- Включать приём до проверки целостности.
- Выполнять слепой массовый retry после восстановления.
- Прикладывать дампы, DSN и секреты к тикетам/скриншотам.
