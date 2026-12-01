# LeadGuard — развёртывание

Документ описывает **фактически развёрнутый** учебный контур в Yandex Cloud (2026-12-01) и порядок контролируемого релиза. Создание платных ресурсов — только после явного согласования бюджета; текущий потолок — 3 999 ₽/мес (см. `docs/costs.md`).

## 1. Фактическая схема

```text
Администратор
  │ SSH (только 144.31.166.32/32) + локальный порт-форвард
  ▼
Yandex Cloud VPC 10.42.0.0/16
  ├── app-подсеть 10.42.10.0/24
  │     └── VM leadguard-app-a (fhm2662lthborus1eida)
  │           Ubuntu 24.04 LTS, 2 vCPU / 4 GB / 20 GB HDD
  │           ├── Nginx 127.0.0.1:80
  │           ├── leadguard-api 127.0.0.1:8000
  │           ├── publisher / delivery / reconcile / checks
  │           └── локальный PostgreSQL 16.15 127.0.0.1:5432
  └── db-подсеть 10.42.20.0/24
        └── резерв под managed PostgreSQL; сейчас не используется
```

- Публичный IP `84.201.175.109` нужен только для SSH и туннеля.
- Порты 80/443/8000/5432 наружу не открыты; security group разрешает ingress только 22 с доверенного CIDR и 6432 из app-подсети.
- Egress ограничен 443/TCP, 53/UDP, 123/UDP. Поэтому apt на VM переведён на HTTPS-зеркала — это не ослабление, а следствие политики.
- Managed PostgreSQL, Object Storage, Cloud Function, Lockbox, Monium, DataLens не создавались.

## 2. Предварительные условия

- Согласованный бюджет и период жизни ресурсов (сейчас 3 999 ₽/мес).
- `yc` CLI с доступом к folder, Terraform ≥ 1.7, провайдер `yandex-cloud/yandex`.
- Пара SSH-ключей; приватный ключ вне репозитория.
- Понимание, что бюджетное уведомление — алерт, а не hard cap.

## 3. Terraform

```bash
cd infrastructure/terraform
cp terraform.tfvars.example terraform.tfvars   # заполнить локально, не коммитить
terraform init
terraform fmt -check
terraform validate
terraform plan -out=plan.tfplan
# СТОП: apply только после явного согласования
terraform apply plan.tfplan
```

Фактические параметры (`terraform.tfvars`, не в Git):

- `cloud_id`, `folder_id`, `zone = "ru-central1-a"`;
- `allowed_ssh_cidrs = ["<trusted-ip>/32"]`;
- `ssh_public_key` — публичный ключ администратора;
- `vm_cores = 2`, `vm_memory_gb = 4`;
- `vm_disk_gb = 20`, `vm_disk_type = "network-hdd"`;
- `vm_image_family = "ubuntu-2404-lts"`;
- `vm_ssh_user = "ubuntu"`;
- `enable_managed_postgres = false`, `enable_object_storage = false`.

Квоты folder по умолчанию: 2 ядра в зоне, 10 GiB SSD, 20 GiB HDD. Поэтому 30 GB SSD не создаётся; HDD 20 GB дешевле и достаточен. Если нужен SSD, сначала уменьшить диск до ≤10 GB или запросить квоту.

### Что проверить после apply

```bash
terraform output app_public_ip
terraform output app_private_ip
terraform output postgres_cluster_id   # null
terraform output documents_bucket      # null
```

Фактические значения записывать в защищённый операционный журнал, не в Git. State и plan-файлы остаются локальными.

## 4. Подготовка VM

Фактически использованы Ubuntu 24.04 LTS (Python 3.12) и системный пользователь `ubuntu`. Отдельный пользователь `leadguard` создан для приложения.

```bash
sudo adduser --system --group --home /opt/leadguard --shell /bin/bash leadguard
sudo mkdir -p /opt/leadguard /etc/leadguard /var/lib/leadguard/storage /var/log/leadguard
sudo chown -R leadguard:leadguard /opt/leadguard /var/lib/leadguard /var/log/leadguard
sudo chown root:leadguard /etc/leadguard
sudo chmod 0750 /etc/leadguard
```

Пакеты:

```bash
sudo sed -i 's|http://|https://|g' /etc/apt/sources.list.d/ubuntu.sources
sudo apt-get update
sudo apt-get install -y postgresql nginx python3.12-venv python3-pip git rsync curl ca-certificates
```

Код на VM в этой поставке скопирован через `rsync`/`tar` с локальной машины, потому что удалённый Git-remote не настраивался:

```bash
tar -czf - --exclude=.venv --exclude='*.tfstate*' --exclude=.terraform \
  --exclude=var --exclude=__pycache__ --exclude=.env -C <repo> . \
  | ssh <admin>@<public-ip> 'sudo tar -xz -C /opt/leadguard'
sudo chown -R leadguard:leadguard /opt/leadguard

sudo -u leadguard -H python3 -m venv /opt/leadguard/.venv
sudo -u leadguard -H /opt/leadguard/.venv/bin/pip install -e /opt/leadguard
```

`terraform.tfvars`, state, `.env` и приватные ключи в архив не попадают.

## 5. Конфигурация

```bash
sudo cp infrastructure/systemd/leadguard.env.example /etc/leadguard/leadguard.env
sudo chown root:leadguard /etc/leadguard/leadguard.env
sudo chmod 0640 /etc/leadguard/leadguard.env
sudo editor /etc/leadguard/leadguard.env
```

Фактический режим — `APP_ENV=education`, потому что доступ идёт по HTTP через SSH-туннель на loopback. `APP_ENV=production` требует `APP_COOKIE_SECURE=true`, а Secure-cookie не работает по `http://127.0.0.1`; публичный TLS-контур не разворачивался и не заявляется.

Обязательные условия текущего контура:

- `APP_SECRET_KEY` — 64 случайных символа, не dev-значение;
- `APP_ENABLE_DOCS=false`;
- `DEMO_LAB_ENABLED=false`;
- `CRM_EMULATOR_ENABLED=false`;
- `METRICS_TOKEN` — длинный случайный, не dev-значение;
- `DATABASE_URL` — DSN роли `leadguard_app` на `127.0.0.1:5432`;
- `STORAGE_BACKEND=local`, `STORAGE_LOCAL_PATH=/var/lib/leadguard/storage`;
- `AI_BACKEND=deterministic`, без внешних AI-ключей.

Секреты генерируются на VM (`openssl rand -hex 32`) и не попадают в Git, логи и скриншоты.

Проверка конфигурации:

```bash
sudo -u leadguard -H bash -c 'set -a; . /etc/leadguard/leadguard.env; set +a;
  cd /opt/leadguard && .venv/bin/python -c "from app.core.config import get_settings; get_settings().validate_runtime(); print(\"config ok\")"'
```

## 6. База данных

Локальный PostgreSQL 16 слушает только `127.0.0.1:5432`. Роли и БД создаются на VM; пароли — случайные, хранятся только в `/etc/leadguard/leadguard.env` и `/root/leadguard-migrate.dsn` (0600).

```sql
CREATE ROLE leadguard_migrate LOGIN PASSWORD '<generated>';
CREATE ROLE leadguard_app LOGIN PASSWORD '<generated>';
CREATE ROLE leadguard_check LOGIN PASSWORD '<generated>';
CREATE DATABASE leadguard OWNER leadguard_migrate;

GRANT CONNECT ON DATABASE leadguard TO leadguard_app, leadguard_check;
ALTER SCHEMA public OWNER TO leadguard_migrate;
GRANT USAGE ON SCHEMA public TO leadguard_app, leadguard_check;
ALTER DEFAULT PRIVILEGES FOR ROLE leadguard_migrate IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO leadguard_app;
ALTER DEFAULT PRIVILEGES FOR ROLE leadguard_migrate IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO leadguard_app;
ALTER DEFAULT PRIVILEGES FOR ROLE leadguard_migrate IN SCHEMA public
  GRANT SELECT ON TABLES TO leadguard_check;
```

Миграции выполняются отдельной ролью и DSN, который не попадает в systemd-окружение:

```bash
sudo bash -c 'set -a; . /etc/leadguard/leadguard.env; set +a;
  ALEMBIC_DATABASE_URL="$(cat /root/leadguard-migrate.dsn)" \
  /opt/leadguard/.venv/bin/python -m app.cli migrate'
```

Демо-данные (синтетика, 1000 заявок):

```bash
sudo -u leadguard -H bash -c 'set -a; . /etc/leadguard/leadguard.env; set +a;
  cd /opt/leadguard && .venv/bin/python -m app.cli seed --force'
```

Перед миграцией в общем случае нужен backup и проверка restore (см. `docs/backup-restore.md`). Автоматический downgrade в `deploy.sh` отсутствует.

## 7. systemd

```bash
sudo cp infrastructure/systemd/leadguard-*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now leadguard-api leadguard-publisher leadguard-delivery \
  leadguard-reconcile leadguard-checks
```

Проверка:

```bash
systemctl is-active leadguard-api leadguard-publisher leadguard-delivery \
  leadguard-reconcile leadguard-checks
journalctl -u leadguard-api -n 100 --no-pager
```

Все пять юнитов `active`; ошибок конфигурации/подключения к БД в журнале нет.

## 8. Nginx

```bash
sudo rm -f /etc/nginx/sites-enabled/default
sudo cp infrastructure/nginx/leadguard.conf /etc/nginx/sites-available/leadguard.conf
sudo ln -s /etc/nginx/sites-available/leadguard.conf /etc/nginx/sites-enabled/leadguard.conf
sudo nginx -t
sudo systemctl restart nginx
```

Важно: после замены конфигурации нужен **restart**, а не только reload, если старый master уже слушал `0.0.0.0:80`. Проверять фактический bind:

```bash
sudo ss -lntp | grep -E ':(80|8000|5432)\b'
# 127.0.0.1:80, 127.0.0.1:8000, 127.0.0.1:5432
```

Nginx закрывает `/metrics` для внешних адресов и добавляет security headers/CSP. Публичный TLS не включён.

## 9. Проверка после развёртывания

На VM:

```bash
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
sudo -u leadguard -H bash -c 'set -a; . /etc/leadguard/leadguard.env; set +a;
  cd /opt/leadguard && .venv/bin/python scripts/smoke_test.py \
  --base-url http://127.0.0.1:8000 --login admin \
  --password "<demo-password>" --metrics-token "$METRICS_TOKEN"'
```

Фактический результат:

```text
health/live: 200
health/ready: 200
login: 200
api/leads: 200
web/app: 200
metrics: 200
SMOKE TEST PASSED
```

Доступ администратора — через туннель:

```bash
ssh -i <private-key> -N -L 18080:127.0.0.1:80 <admin>@84.201.175.109
# далее http://127.0.0.1:18080/ в браузере
```

Проверка закрытого контура:

```bash
sudo ss -lntp | grep -E ':(80|443|6432|8000|5432)\b'
curl -m 3 http://<private-ip>:80/   # должно быть отказано
```

Публичные 80/443/5432/8000 недоступны: ingress security group их не разрешает.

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

Для работы `deploy.sh` нужен Git-remote на VM. В текущей поставке его нет: код доставлен копированием, поэтому повторный релиз требует либо настроить remote, либо повторить rsync и вручную выполнить шаги миграции/рестарта.

## 11. Rollback

1. Зафиксировать инцидент и не выполнять повторную миграцию «наугад».
2. Переключиться на предыдущий проверенный тег: `scripts/deploy.sh <previous-tag> --yes`.
3. Если миграция несовместима — восстановить БД из проверенной копии по `docs/runbooks/restore.md`; это отдельное согласованное действие.
4. Проверить `/health/ready`, smoke test, метрики, отсутствие новых SEV1.
5. Записать факты, время, commit и результат в `docs/evidence/`.

## 12. Ограничения

- Одна VM — единая точка отказа; HA и SLA не заявляются.
- Локальный PostgreSQL не имеет управляемых backup/HA; облачный restore drill и RPO/RTO не подтверждены.
- Managed PostgreSQL и Object Storage выключены; их включение — платное действие и меняет контур.
- `APP_ENV=education` из-за loopback-HTTP; production-режим с Secure-cookie и публичным TLS не развёрнут.
- Реальная amoCRM не подключена; эмулятор в текущем контуре выключен.
- Cloud Function, DataLens, Monium, Lockbox не развёрнуты.
- Бюджетный алерт не останавливает ресурсы; контроль ручной.