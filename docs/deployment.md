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
  │           ├── локальный PostgreSQL 16.15 127.0.0.1:5432
  │           ├── Prometheus 127.0.0.1:9090 + node/blackbox exporters
  │           ├── leadguard-backup.timer → /var/backups/leadguard
  │           └── bare Git remote /srv/leadguard.git → /opt/leadguard
  └── db-подсеть 10.42.20.0/24
        └── резерв под managed PostgreSQL; сейчас не используется
```

- Публичный IP `84.201.175.109` нужен только для SSH и туннеля.
- Порты 80/443/8000/5432 наружу не открыты; security group разрешает ingress только 22 с доверенного CIDR и 6432 из app-подсети.
- Мониторинг слушает только loopback: `9090` (Prometheus), `9100` (node_exporter), `9115` (blackbox_exporter). Alertmanager не устанавливался; `leadguard-alerts.service` опрашивает Prometheus API и отправляет firing/recovery в Telegram. Срабатывания также видны в локальном UI/API. При полном отказе VM уведомление не уйдёт — внешнего наблюдателя нет.
- Ежедневный backup — на той же VM (`/var/backups/leadguard`, root-only). Это защита от ошибки оператора, а не от потери диска; off-site копия не настроена.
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

Код доставляется через bare Git-репозиторий на VM: `ubuntu@84.201.175.109:/srv/leadguard.git`, рабочая копия — `/opt/leadguard` (владелец `leadguard`, `safe.directory` настроен). Первичная установка:

```bash
sudo adduser --system --group --home /opt/leadguard --shell /bin/bash leadguard
sudo git clone /srv/leadguard.git /opt/leadguard
sudo chown -R leadguard:leadguard /opt/leadguard
sudo -u leadguard git config --global --add safe.directory /opt/leadguard

sudo -u leadguard -H python3 -m venv /opt/leadguard/.venv
sudo -u leadguard -H /opt/leadguard/.venv/bin/pip install -e /opt/leadguard
```

`/opt/leadguard/.git/info/exclude` содержит `.cache/` и `.gitconfig`; `terraform.tfvars`, state, `.env` и приватные ключи в репозиторий не попадают. Дальнейшие релизы — только через `scripts/deploy.sh` (см. §10).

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
  leadguard-reconcile leadguard-checks leadguard-alerts
```

Проверка:

```bash
systemctl is-active leadguard-api leadguard-publisher leadguard-delivery \
  leadguard-reconcile leadguard-checks leadguard-alerts
journalctl -u leadguard-api -n 100 --no-pager
```

Все шесть юнитов `active`; ошибок конфигурации/подключения к БД в журнале нет. `leadguard-alerts` требует `/etc/leadguard/alerting.env` (см. ниже), иначе не стартует.

Ежедневный backup ставится отдельно (root, `oneshot`):

```bash
sudo install -m 0755 infrastructure/backup/leadguard-backup.sh /usr/local/sbin/leadguard-backup.sh
sudo install -m 0644 infrastructure/systemd/leadguard-backup.service \
  infrastructure/systemd/leadguard-backup.timer /etc/systemd/system/
sudo install -m 0644 infrastructure/systemd/leadguard-backup.tmpfiles.conf \
  /etc/tmpfiles.d/leadguard-backup.conf
sudo systemd-tmpfiles --create /etc/tmpfiles.d/leadguard-backup.conf
sudo systemctl daemon-reload
sudo systemctl enable --now leadguard-backup.timer
systemctl list-timers leadguard-backup.timer
```

Таймер: `03:30 UTC`, `Persistent=true`, `RandomizedDelaySec=600`, retention 14 дней. Скрипт читает DSN из `/root/leadguard-migrate.dsn` (0600), переводит `postgresql+psycopg://` в `postgresql://`, проверяет `pg_restore --list`, удаляет частичный дамп при ошибке. Подробности — `docs/backup-restore.md`.

Мониторинг ставится скриптом, который сам прибивает все listener'ы к loopback:

```bash
sudo ENV_FILE=/etc/leadguard/leadguard.env infrastructure/monitoring/install.sh
systemctl is-active prometheus prometheus-node-exporter prometheus-blackbox-exporter
sudo ss -lntp | grep -E ':(9090|9100|9115)\b'
```

Доступ к Prometheus — только через туннель: `ssh -N -L 19090:127.0.0.1:9090 ubuntu@84.201.175.109`, затем <http://127.0.0.1:19090>. Alertmanager не устанавливался.

Telegram-уведомления ставятся отдельно. Создать `/etc/leadguard/alerting.env` из шаблона (в Git только placeholder, реальный токен не коммитится):

```bash
sudo install -m 0640 -o root -g leadguard \
  infrastructure/systemd/leadguard-alerts.env.example /etc/leadguard/alerting.env
sudoedit /etc/leadguard/alerting.env   # токен, chat_id, при необходимости TELEGRAM_API_IP
sudo systemctl daemon-reload
sudo systemctl enable --now leadguard-alerts
sudo -u leadguard /opt/leadguard/.venv/bin/python \
  -m app.modules.notifications.telegram --test-message
```

Шаблон лежит в `infrastructure/systemd/leadguard-alerts.env.example`; реальный файл в Git не попадает. `TELEGRAM_API_IP` нужен только там, где DNS-адрес Telegram недоступен: клиент соединяется с этим IP, но проверяет TLS и отправляет `Host`/SNI для `api.telegram.org`. На текущей VM закреплён `149.154.167.220`; это edge-адрес Telegram и может измениться.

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
cd /opt/leadguard
sudo APP_DIR=/opt/leadguard SMOKE_PASSWORD='<demo-admin-password>' \
  bash scripts/deploy.sh master --yes
```

`SMOKE_PASSWORD` обязателен: без него скрипт завершается с ошибкой до любых изменений. Скрипт:

1. печатает текущую ревизию и напоминает снять проверенный backup;
2. при заданных `BACKUP_SOURCE_DSN`/`BACKUP_TARGET_DSN` выполняет restore-check;
3. делает `git fetch --tags --prune origin`; имя ветки резолвится в свежий `origin/<branch>`, а не в устаревший локальный ref;
4. переходит в detached HEAD на целевой commit;
5. переустанавливает пакет в venv;
6. загружает `/etc/leadguard/leadguard.env` и `/root/leadguard-migrate.dsn`, применяет миграции ролью `leadguard_migrate`;
7. перезапускает шесть сервисов (если `leadguard-alerts` установлен), проверяет `is-active`, печатает журнал при падении;
8. запускает smoke test (с `METRICS_TOKEN`, если он есть в env).

Фактический прогон 2026-12-01 на ревизии `85ac036`:

```text
current release: 05448a6
target release:  85ac036
migrations applied
health/live: 200
health/ready: 200
login: 200
api/leads: 200
web/app: 200
metrics: 200
SMOKE TEST PASSED
release 85ac036 deployed and smoke-tested
```

Проверка кода перед релизом на VM: `pytest` — **189 passed** на ревизии с Telegram-нотификатором (см. `docs/evidence/acceptance-run.md`); исторический прогон на `62a6674` — 174 passed.

Релиз `b09fb7d` с amoCRM-адаптером развёрнут тем же `scripts/deploy.sh master --yes` 2026-12-01: миграции применились, smoke-тест — все 200, `SMOKE TEST PASSED`. На ревизии `b09fb7d` — 174 passed, из них 24 контрактных теста адаптера; на VM выполнены smoke и проверка `check_connection` к реальному аккаунту (HTTP 200). Токен передан только в `/etc/leadguard/leadguard.env`, вне Git и логов.

### AutoSSH и TLS — только шаблоны

`infrastructure/client/leadguard-tunnel.service.example` — клиентский systemd/autossh-юнит для удержания туннеля (сайт `18080`, Prometheus `19090`). `infrastructure/nginx/leadguard-tls.conf.example` — серверный TLS-блок с редиректом и HSTS. Оба файла **не применялись и не проверялись**: нужны рабочая станция пользователя, домен, сертификат и расширение security group на 443. Пока они не применены, контур остаётся `APP_ENV=education` с доступом по SSH-туннелю.

## 11. Rollback

1. Зафиксировать инцидент и не выполнять повторную миграцию «наугад».
2. Переключиться на предыдущий проверенный тег: `scripts/deploy.sh <previous-tag> --yes`.
3. Если миграция несовместима — восстановить БД из проверенной копии по `docs/runbooks/restore.md`; это отдельное согласованное действие.
4. Проверить `/health/ready`, smoke test, метрики, отсутствие новых SEV1.
5. Записать факты, время, commit и результат в `docs/evidence/`.

## 12. Ограничения

- Одна VM — единая точка отказа; HA и SLA не заявляются.
- Локальный PostgreSQL не имеет управляемых backup/HA; ежедневный backup автоматизирован, но лежит на той же VM. Off-site копия, WAL/PITR и управляемый отказ БД не настроены; RPO/RTO продового объёма не подтверждены.
- Managed PostgreSQL и Object Storage выключены; их включение — платное действие и меняет контур.
- `APP_ENV=education` из-за loopback-HTTP; production-режим с Secure-cookie и публичным TLS не развёрнут.
- Реальная amoCRM подключена как внешняя интеграция (долгоживущий токен, scope «Доступ к данным аккаунта»). Токен хранится только в `/etc/leadguard/leadguard.env` (`0640 root:leadguard`). Проверена доставка синтетической заявки в воронку `11555110` (сделка `16828203`, `accepted:verified`); см. `docs/evidence/acceptance-run.md` §10.
- В amo-market остаётся одна запись `LeadGuard` — рабочая интеграция ID `77f42f2c-8ae0-4f30-ab31-0bbef3714af7`. Дубликат `19692b11-4435-45ad-8241-01d80a1080dd` удалён вручную через «Редактировать → Удалить интеграцию»; после удаления `check_connection` рабочей интеграции снова вернул HTTP 200. Эмулятор в текущем контуре выключен; интеграции seed-компаний остаются `emulator` и штатно пропускаются сверкой.
- Cloud Function, DataLens, Monium, Lockbox не развёрнуты.
- Prometheus и exporters слушают только loopback; Alertmanager отсутствует, но Telegram-нотификатор доставляет firing/recovery, пока живы VM и сеть. Полный отказ VM снаружи не наблюдается.
- Бюджетный алерт не останавливает ресурсы; контроль ручной.
