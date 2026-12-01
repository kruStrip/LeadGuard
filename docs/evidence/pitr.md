# Evidence — WAL-архивирование и PITR

Дата: **2026-12-01**. Назначение: доказать, что непрерывное WAL-архивирование и
point-in-time recovery реально работают, а RPO снижен с ≈ 24 ч (ежедневный
`pg_dump`) до ≈ 1 минуты (интервал выгрузки WAL).

Связанные документы: [`docs/backup-restore.md`](../backup-restore.md),
[`docs/operations.md`](../operations.md),
[`infrastructure/backup/`](../../infrastructure/backup/).

## 1. Схема

| Компонент | Что делает | Расписание |
|---|---|---|
| `leadguard-wal-receive.service` | `pg_receivewal` стримит WAL в `/var/lib/leadguard/wal` | постоянно |
| `leadguard-wal-upload.timer` | выгружает завершённые сегменты в Object Storage, проверяет размер, чистит локально | каждую минуту |
| `leadguard-basebackup.timer` | `pg_basebackup` (tar+gzip, поток WAL) + off-site | ежедневно 03:00 UTC |

Off-site — существующий bucket `leadguard-offsite-b1g1dkpiqk5a1e82n84t`
(префиксы `wal/` и `base/`). Ключи S3 берутся из Lockbox по metadata-токену ВМ
и на диск не попадают. Новых платных ресурсов не создавалось.

## 2. Состояние (2026-12-01 ~19:48 UTC)

```text
leadguard-wal-receive.service   active
leadguard-wal-upload.timer      active   (next 19:49, last 19:48)
leadguard-basebackup.timer      active   (next Wed 2026-12-02 03:02:51 UTC)

replication slot leadguard_wal  active  retained=122 kB
max_slot_wal_keep_size = 2GB
wal_level = replica
```

Slot активен (`active=t`), значит `pg_receivewal` подключён и получает поток.
`retained=122 kB` — слот не копит WAL и не угрожает диску.

## 3. Первый base backup

```text
dir=/var/backups/postgres-base/20261201T193835Z
base.tar.gz      5 487 098 B
pg_wal.tar.gz       17 068 B
backup_manifest    199 743 B
SHA256SUMS            240 B
```

Off-site (4 объекта под `base/20261201T193835Z/`):

```text
2026-12-01 19:38:39   base.tar.gz       5 487 098
2026-12-01 19:38:40   pg_wal.tar.gz        17 068
2026-12-01 19:38:41   backup_manifest      199 743
2026-12-01 19:38:43   SHA256SUMS               240
```

## 4. WAL off-site

Выгружено 8 сегментов `wal/0000000100000000000000{0F..16}` по 16 МиБ
(≈ 128 МиБ, в пределах free tier 1 ГБ). В спуле остаётся только текущий
`*.partial`, он не выгружается.

## 5. PITR-учение (главное доказательство)

Скрипт: [`infrastructure/backup/leadguard-pitr-rehearsal.sh`](../../infrastructure/backup/leadguard-pitr-rehearsal.sh).
Каждый прогон: скачивает последний off-site base + весь WAL, проверяет
`sha256sum -c`, разворачивает throwaway-кластер на порту `55432`, восстанавливает
до заданного времени, выполняет проверочный SQL, гасит кластер. Живой кластер не
затрагивается.

Маркер в БД `leadguard`: таблица `pitr_probe`, строка
`note='pitr-marker-lg-20261201'`, вставлена `2026-12-01 19:43:58.714522+00`.
Позже добавлена вторая строка `note='pitr-after-target-20261201'`
(`19:47:19.924036+00`), чтобы у точки восстановления была WAL-запись **после**
цели.

| Цель восстановления | Проверочный SQL | Ожидание | Результат |
|---|---|---|---|
| `2026-12-01 19:43:50+00` (до маркера) | `count(*) … note='pitr-marker-lg-20261201'` | `0` | **`result=0`** ✅ |
| `2026-12-01 19:45:00+00` (после маркера, до второй строки) | `count(*) … note='pitr-marker-lg-20261201'` | `1` | **`result=1`** ✅ |
| `2026-12-01 19:45:00+00` | `count(*) … note='pitr-after-target-20261201'` | `0` | **`result=0`** ✅ |

Итог: восстановление останавливается ровно на заданной точке — данные после неё
отсутствуют, данные до неё присутствуют. Это и есть PITR, а не «кнопка в
консоли».

### Замечание по методике

Первый прогон на `19:44:05` дал
`FATAL: recovery ended before configured recovery target was reached`:
после маркера не было транзакций, поэтому в WAL не было записи позже цели.
Это корректное поведение PostgreSQL, а не сбой бэкапа — восстановление
дошло до последней доступной транзакции (`19:43:58.714782+00`). Чтобы проверить
цель «после маркера» чисто, добавлена вторая транзакция позже цели (см. таблицу).

## 6. Найденный и исправленный дефект

Скрипт выгрузки WAL при создании маркера вызывал `install -d -m 0700` на
родительском каталоге `/var/lib/leadguard`, что меняло его права и ломало
`pg_receivewal` (`could not open directory … Permission denied`). Исправлено:
маркер перенесён в `/var/lib/leadguard-wal-prune.last`, каталог возвращён в
`leadguard:leadguard 0755`; `pg_receivewal` перезапущен и снова стримит.

## 7. Очистка после учения

- `leadguard.pitr_probe` — удалена;
- случайно созданные `postgres.pitr_probe` и `postgres.pitr_probe2` — удалены;
- рабочие каталоги `/var/backups/postgres-pitr/*` — удаляются по `trap` при
  успехе/ошибке (проверено: 0 каталогов).

## 8. Что не покрыто

- PITR проверен на синтетическом объёме ~13 МБ; на большом объёме время
  восстановления будет больше (RTO зависит от размера base + WAL).
- Off-site в том же облаке/аккаунте: потеря аккаунта не покрыта.
- `pg_receivewal` — не `archive_command`; при долгом падении VM WAL копится в
  слоте до `max_slot_wal_keep_size=2GB`, после чего PostgreSQL освобождает место
  (риск потери части WAL — осознанный компромисс бюджета).