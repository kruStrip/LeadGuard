# Evidence — S3-бэкенд документов

Дата проверки: **2026-12-02**. Назначение: доказать, что документы LeadGuard
хранятся в приватном S3-бакете Yandex Object Storage, что ключи не лежат на
диске и что цикл «загрузка → проверка → скачивание» работает на production.

## 1. Ресурсы

| Ресурс | Значение |
|---|---|
| Бакет | `leadguard-documents-b1g1dkpiqk5a1e82n84t` |
| Сервисный аккаунт | `leadguard-documents` (`aje4kbatmsthnakoiedh`) |
| Роль | `storage.editor` **только на бакете**, без folder-wide доступа |
| Статический ключ | создан Terraform, лежит только в Lockbox |
| Lockbox-секрет | `leadguard-documents-s3` (`e6qmg728e7c0f274qb9v`) |
| Версионирование | включено |
| Квота | 1 ГиБ (`max_size`) |
| Публичный доступ | выключен (`read=false`, `list=false`, `config_read=false`) |
| Lifecycle | прерывать незавершённые multipart-загрузки через 3 дня |

Всё описано в `infrastructure/terraform/main.tf`; применимость подтверждена
`terraform apply` (план: 0 add, 1 change — только egress-правило для OAuth).

## 2. Доставка ключей

1. `leadguard-secrets.service` (root, oneshot, `RemainAfterExit=yes`) запускает
   `/usr/local/sbin/leadguard-fetch-secrets.sh`.
2. Скрипт берёт IAM-токен из metadata, читает Lockbox и пишет
   `/run/leadguard/runtime.env` (tmpfs, `0600 leadguard:leadguard`).
3. API и воркеры получают файл через `EnvironmentFile=-/run/leadguard/runtime.env`.
4. `scripts/deploy.sh` обновляет секреты перед миграцией и рестартом, поэтому
   ротация в Lockbox подхватывается без ручной правки env.

Проверено на VM:

```text
leadguard-secrets.service   active
/run/leadguard/runtime.env  2 строки, 0600 leadguard:leadguard
journalctl -u leadguard-api | grep -iE "secret|access_key|GIGACHAT_AUTH"  → нет совпадений
```

В Git, логи и переписку значения не попадали; в `/etc/leadguard/leadguard.env`
остались пустые плейсхолдеры `S3_ACCESS_KEY_ID=` / `S3_SECRET_ACCESS_KEY=`.

## 3. Миграция существующего документа

```text
$ sudo systemd-run … /opt/leadguard/.venv/bin/python scripts/migrate_documents_to_s3.py
migrated=1 already_present=0 missing_local=0 failed=0
```

Скрипт сверяет SHA-256 локального объекта с записью в БД, загружает в S3,
читает обратно и повторно сверяет хеш; при расхождении прерывается.

## 4. Сквозная проверка через публичный API

Сценарий: вход `owner` → `POST /api/v1/documents` (синтетический PDF 229 байт) →
`GET /api/v1/documents` → `GET /api/v1/documents/{id}/download`.

```text
login: 200
upload: 200
created: True status: ACCEPTED
document_id: 29caa5f7-1f79-4990-8cef-b99169eaa79d
list: 200 count=2
download: 200
sha256_match: True
sha256: 67cad63783601aca23727baf5ac5d73655f3a1befc2769da2c117901e715a887
bytes: 229
```

Скачивание идёт через `S3Storage.get`, то есть байты реально прочитаны из
бакета, а не из локального каталога. `upload_and_scan` сразу перевёл документ в
`ACCEPTED` после структурной проверки (magic bytes PDF, размер, расширение).

## 5. Объекты в бакете

```text
$ yc storage s3api list-objects --bucket leadguard-documents-… --prefix documents/
key_count: 2
documents/b7/b7ba43…274fcf/b7ba43…274c   size 321   2026-12-01T21:19:57Z  (миграция)
documents/67/67cad6…a887/67cad6…5d736     size 229   2026-12-01T21:20:22Z  (сквозная проверка)
```

Анонимный доступ закрыт:

```text
GET объекта без подписи  → 403
LIST бакета без подписи  → 403
```

## 6. Ограничения

| Пункт | Статус | Комментарий |
|---|---|---|
| Удаление документа | **NOT IMPLEMENTED** | в API есть `reject`, но не `delete`; версии объектов хранятся, физическая очистка — ручная операция администратора |
| Антивирус | **NOT RUN** | структурная проверка не заменяет антивирус; зафиксировано в `docs/security-hardening.md` |
| Шифрование at rest | **NOT VERIFIED** | TLS обязателен; собственная KMS-схема не настраивалась, шифрование на стороне провайдера отдельно не проверялось |
| Резервное копирование бакета | PARTIAL | версионирование включено; отдельная реплика документов не настраивалась (в бюджете MVP) |
| Legacy-каталог | OK | локальная копия мигрированного файла оставлена как страховка; после проверки её можно удалить вручную |

**Итог:** production использует `STORAGE_BACKEND=s3`; ключи приходят из Lockbox
на tmpfs; загрузка, проверка, чтение и приватность бакета подтверждены
фактическими запросами.