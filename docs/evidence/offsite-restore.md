# LeadGuard — протокол off-site backup и восстановления

**Дата:** 2026-12-01
**Окружение:** облачная VM `leadguard-app-a` (`84.201.175.109`), PostgreSQL 16.15, awscli 1.46.3, Object Storage `ru-central1`.
**Ревизия кода:** скрипт `infrastructure/backup/leadguard-backup.sh` (off-site шаг), unit `infrastructure/systemd/leadguard-backup.service`.
**Секреты:** в отчёт не включены; ключи S3 получены из Lockbox в память процесса и не выводились.

## 1. Что проверялось

1. Ночной backup создаёт локальный дамп, проверяет его `pg_restore --list` и `.sha256`.
2. Дамп и контрольная сумма загружаются в приватный bucket Object Storage.
3. Размер загруженного объекта совпадает с локальным.
4. Копия из облака скачивается, проходит `sha256sum -c` и восстанавливается в отдельную БД.
5. Контрольные count совпадают с рабочей БД.

## 2. Прогон backup-сервиса

```text
$ sudo systemctl start leadguard-backup.service
$ journalctl -u leadguard-backup -n 20 --no-pager
dumping to /var/backups/leadguard/leadguard-20261201T181906Z.dump
backup ok: file=/var/backups/leadguard/leadguard-20261201T181906Z.dump size_bytes=629368 sha256=1109bac45a19c6bae2941d89df6305f0795f7f8b7c6059b0f003b1a3fc2ff84a retention_days=14
offsite upload: s3://leadguard-offsite-b1g1dkpiqk5a1e82n84t/postgres/leadguard-20261201T181906Z.dump
offsite ok: bucket=leadguard-offsite-b1g1dkpiqk5a1e82n84t key=postgres/leadguard-20261201T181906Z.dump bytes=629368 sha256=1109bac45a19c6bae2941d89df6305f0795f7f8b7c6059b0f003b1a3fc2ff84a pruned=0 retention_days=30
Finished leadguard-backup.service - LeadGuard PostgreSQL logical backup.
```

## 3. Восстановление из облачной копии

```text
latest off-site dump: s3://leadguard-offsite-b1g1dkpiqk5a1e82n84t/postgres/leadguard-20261201T181906Z.dump
/tmp/offsite-drill/offsite.dump: OK
live:     audit_logs,4  companies,4  delivery_attempts,895  documents,1  leads,1001  outbox,1001  checks=2368
offsite:  audit_logs,4  companies,4  delivery_attempts,895  documents,1  leads,1001  outbox,1001  checks=2350
OFFSITE_RESTORE_VERIFIED sha256=1109bac45a19c6bae2941d89df6305f0795f7f8b7c6059b0f003b1a3fc2ff84a key=postgres/leadguard-20261201T181906Z.dump checks_restored=2350 checks_live=2368
```

`checks` — append-only поток проверок, который пополняется каждую минуту, поэтому его count в копии закономерно меньше живого. Остальные таблицы совпали точно. Временная БД `leadguard_offsite_drill` удалена после сверки.

## 4. Ограничения

- Off-site копия в том же облаке и платёжном аккаунте, что и ВМ: защищает от потери диска/VM, но не от потери аккаунта.
- Ротация off-site (30 дней) проверена логикой и dry-прогоном списка объектов; реальное удаление произойдёт, когда появятся копии старше 30 дней.
- Дампы не шифруются на клиенте; bucket приватный, доступ — только по ключу из Lockbox.
- Bucket имеет лимит 1 GiB; при 30 копиях по ~0,6 МБ занято менее 20 МБ.