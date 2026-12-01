# LeadGuard — развёртывание

Документ описывает целевой учебный контур в Yandex Cloud и порядок контролируемого релиза. **Ни один шаг, создающий платные ресурсы, не выполняется автоматически.** `terraform apply`, создание кластера PostgreSQL, bucket, Cloud Function и VM требуют явного согласования бюджета.

## 1. Целевая схема

```text
Администратор
  │ SSH / AutoSSH (только доверенные CIDR)
  ▼
Yandex Cloud VPC 10.42.0.0/16
  ├── app-подсеть 10.42.10.0/24
  │     └── VM Ubuntu 22.04, 2 vCPU / 4 GB / 30 GB SSD
  │           ├── Nginx 127.0.0.1:80
  │           ├── leadguard-api 127.0.0.1:8000
  │           ├── publisher / delivery / reconcile / checks
  │           └── локальный агент метрик
  └── db-подсеть 10.42.20.0/24
        └── Managed PostgreSQL 17 (PRIVATE), TLS 6432
              └── при необходимости private Object Storage bucket
```

Публичных портов 80/443/6432 нет. Доступ к кабинету — через SSH/AutoSSH-туннель на loopback. Для публичного коммерческого контура потребуется отдельный TLS-контур и правовая оценка; в учебном он не заявляется.

## 2. Предварительные условия

- Согласованный бюджет и период жизни ресурсов.
- `yc` CLI с доступом к folder, Terraform 1.9.x.
- Доменное имя или согласованный loopback-сценарий; TLS-сертификат для публичного контура.
- Пара SSH-ключей; приватный ключ хранится вне репозитория.
- Секреты (БД, S3, metrics, AI) — в Lockbox или `/etc/leadguard/leadguard.env` с правами `0640 root:leadguard`.
- Отдельные SQL-роли: миграции, приложение, внешняя проверка. Не использовать суперпользователя.

## 3. Terraform

```bash
cd infrastructure/terraform
cp terraform.tfvars.example terraform.tfvars
# заполнить cloud_id, folder_id, allowed_ssh_cidrs, ssh_public_key
terraform init
terraform fmt -check
terraform validate
terraform plan -out=plan.tfplan
# СТОП: apply только после явного согласования
# terraform apply plan.tfplan
```

По умолчанию:

- `enable_managed_postgres = false`;
- `enable_object_storage = false`;
- SSH открыт только на указанные CIDR, `0.0.0.0/0` запрещён validation;
- PostgreSQL принимает 6432 только из app-подсети;
- bucket private, версионирование включено, `max_size = 1 GiB`;
- ко всем ресурсам применяются FinOps-метки.

`terraform.tfvars`, state, plan-файлы и приватные ключи исключены `.gitignore`. Реальный `apply` в этом репозитории **не выполнялся**.

### Что проверить после apply

```bash
terraform output app_public_ip
terraform output app_private_ip
terraform output postgres_cluster_id
terraform output documents_bucket
```

Записать фактические значения в защищённый операционный журнал, не в Git.

## 4. Подготовка VM

```bash
sudo adduser --system --group --home /opt/leadguard leadguard
sudo mkdir -p /opt/leadguard /etc/leadguard /var/lib/leadguard/storage /var/log/leadguard
sudo chown -R leadguard:leadguard /opt/leadguard /var/lib/leadguard /var/log/leadguard
sudo chmod 0750 /etc/leadguard
```

Установить Python 3.12+, PostgreSQL client (`pg_dump`, `pg_restore`, `psql`), Nginx, git.

```bash
sudo -u leadguard git clone <repo-url> /opt/leadguard
cd /opt/leadguard
sudo -u leadguard python3 -m venv .venv
sudo -u leadguard .venv/bin/pip install -e .
```

## 5. Конфигурация

```bash
sudo cp infrastructure/systemd/leadguard.env.example /etc/leadguard/leadguard.env
sudo chown root:leadguard /etc/leadguard/leadguard.env
sudo chmod 0640 /etc/leadguard/leadguard.env
sudo editor /etc/leadguard/leadguard.env
```

Обязательные production-условия (проверяются приложением при старте):

- `APP_ENV=production`;
- `APP_SECRET_KEY` — не менее 32 символов, не dev-значение;
- `APP_COOKIE_SECURE=true`;
- `APP_ENABLE_DOCS=false`;
- `DEMO_LAB_ENABLED=false`;
- `CRM_EMULATOR_ENABLED=false`;
- `METRICS_TOKEN` — длинный случайный, не dev-значение;
- `DATABASE_URL` — PostgreSQL DSN с `sslmode=verify-full` и CA;
- `STORAGE_BACKEND=s3` для облачных документов либо `local` с защищённым путём.

Секреты не попадают в Git, логи, fixtures и скриншоты. Для Lockbox используйте `lockbox:`-ссылки, поддерживаемые резолвером; для systemd — `env:`-ссылки.

Проверка конфигурации:

```bash
sudo -u leadguard env $(grep -v '^#' /etc/leadguard/leadguard.env | xargs) \
  /opt/leadguard/.venv/bin/python -c 'from app.core.config import get_settings; get_settings().validate_runtime(); print("config ok")'
```

## 6. База данных

Создать БД и роли (пример; пароли — из Lockbox, не из репозитория):

```sql
CREATE ROLE leadguard_migrate LOGIN PASSWORD '<from-lockbox>';
CREATE ROLE leadguard_app LOGIN PASSWORD '<from-lockbox>';
CREATE ROLE leadguard_check LOGIN PASSWORD '<from-lockbox>';
CREATE DATABASE leadguard OWNER leadguard_migrate;
GRANT CONNECT ON DATABASE leadguard TO leadguard_app, leadguard_check;
```

Приложению — `SELECT/INSERT/UPDATE/DELETE` на схему `public`; миграционной роли — владение схемой; проверке — только `SELECT 1` и `INSERT INTO checks`. Проверить, что DSN приложения не позволяет менять схему.

Миграции:

```bash
cd /opt/leadguard
sudo -u leadguard env $(grep -v '^#' /etc/leadguard/leadguard.env | xargs) \
  ALEMBIC_DATABASE_URL='<migration-dsn>' .venv/bin/python -m app.cli migrate
```

Перед миграцией — backup и проверка restore (см. `docs/backup-restore.md`). Откат схемы — отдельное ручное решение; автоматический downgrade в `deploy.sh` отсутствует.

## 7. systemd

```bash
sudo cp infrastructure/systemd/leadguard-*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now leadguard-api leadguard-publisher leadguard-delivery \
  leadguard-reconcile leadguard-checks
sudo systemctl status leadguard-api --no-pager
```

Проверить, что каждый юнит `active`, а в журнале нет ошибок конфигурации/подключения к БД:

```bash
journalctl -u leadguard-api -n 100 --no-pager
journalctl -u leadguard-delivery -n 100 --no-pager
```

## 8. Nginx

```bash
sudo cp infrastructure/nginx/leadguard.conf /etc/nginx/sites-available/leadguard.conf
sudo ln -s /etc/nginx/sites-available/leadguard.conf /etc/nginx/sites-enabled/leadguard.conf
sudo nginx -t
sudo systemctl reload nginx
```

Nginx слушает только `127.0.0.1:80`, проксирует API, закрывает `/metrics` для внешних адресов и добавляет security headers/CSP. Публичный TLS-контур в учебной конфигурации не включён; для него нужен отдельный сертификат и проверка.

## 9. Проверка после развёртывания

```bash
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
.venv/bin/python scripts/smoke_test.py --base-url http://127.0.0.1:8000 \
  --login admin --password '<demo-password>' --metrics-token '<metrics-token>'
```

Ожидается: `health/live` 200, `health/ready` 200, login 200, `api/leads` 200, `web/app` 200, `metrics` 200. Smoke test намеренно не отправляет ingest-трафик и не печатает секреты.

Проверка закрытого контура:

```bash
ss -lntp | grep -E ':(80|443|6432|8000)\b'
# 80/8000 — только 127.0.0.1; 6432 снаружи недоступен
```

## 10. Контролируемый релиз

```bash
sudo APP_DIR=/opt/leadguard scripts/deploy.sh <git-ref> --yes
```

Скрипт:

1. печатает текущую/целевую ревизию;
2. при заданных `BACKUP_SOURCE_DSN`/`BACKUP_TARGET_DSN` выполняет restore-check;
3. делает `git fetch`, checkout в detached HEAD;
4. переустанавливает пакет и применяет миграции;
5. перезапускает пять сервисов и проверяет `is-active`;
6. запускает smoke test.

При падении сервиса печатается журнал и релиз считается неуспешным.

## 11. Rollback

1. Зафиксировать инцидент и не выполнять повторную миграцию «наугад».
2. Переключиться на предыдущий проверенный тег: `scripts/deploy.sh <previous-tag> --yes`.
3. Если миграция несовместима — восстановить БД из проверенной копии по `docs/runbooks/restore.md`; это отдельное согласованное действие.
4. Проверить `/health/ready`, smoke test, метрики, отсутствие новых SEV1.
5. Записать факты, время, commit и результат в `docs/evidence/`.

## 12. Ограничения

- Одна VM — единая точка отказа; HA и SLA не заявляются.
- Managed PostgreSQL и Object Storage по умолчанию выключены; их включение — платное действие.
- Реальная amoCRM не подключена; production-конфигурация не должна указывать на эмулятор.
- Terraform `apply`, Cloud Function, DataLens, Monium и Lockbox не выполнялись в этом окружении. Их статус — `BLOCKED`, а не «готово».
