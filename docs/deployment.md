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
  │           ├── Nginx 0.0.0.0:80/443 (TLS, ACME + redirect)
  │           ├── leadguard-api 127.0.0.1:8000
  │           ├── publisher / delivery / reconcile / checks
  │           ├── локальный PostgreSQL 16.15 127.0.0.1:5432
  │           ├── Prometheus 127.0.0.1:9090 + node/blackbox exporters
  │           ├── leadguard-backup.timer → /var/backups/leadguard
  │           └── bare Git remote /srv/leadguard.git → /opt/leadguard
  └── db-подсеть 10.42.20.0/24
        └── резерв под managed PostgreSQL; сейчас не используется
```

- Публичный IP `84.201.175.109` нужен для SSH, туннеля и демонстрационного веб-домена.
- Security group `leadguard-app` разрешает ingress 22 с доверенного CIDR, 6432 из app-подсети и **80/443 с `0.0.0.0/0`** для публичного демо-домена. 5432, 8000, 9090, 9100 и 9115 наружу не открыты. Публичный веб — осознанное отклонение от N01 (`docs/acceptance.md`).
- Мониторинг слушает только loopback: `9090` (Prometheus), `9100` (node_exporter), `9115` (blackbox_exporter). Alertmanager не устанавливался; `leadguard-alerts.service` опрашивает Prometheus API и отправляет firing/recovery в Telegram. Срабатывания также видны в локальном UI/API. Полный отказ VM дополнительно наблюдает внешняя Cloud Function `leadguard-watchdog` с таймером 5 минут (`docs/evidence/external-watchdog.md`).
- Ежедневный backup — локально (`/var/backups/leadguard`, root-only, 14 дней) плюс off-site копия в приватный bucket Object Storage (`leadguard-offsite-…`, versioning, 30 дней). Ключи S3 выдаёт Lockbox в tmpfs `/run/leadguard/runtime.env`. Восстановление из off-site копии проверено; `pg_receivewal` + ежедневный `pg_basebackup` дают PITR с RPO ≈ 1 мин (`docs/evidence/pitr.md`).
- Egress ограничен 443/TCP, 53/UDP, 123/UDP и TCP 9443 только к OAuth-хосту GigaChat (`185.157.96.243/32`). Поэтому apt на VM переведён на HTTPS-зеркала — это не ослабление, а следствие политики.
- Managed PostgreSQL и Monium не создавались. Object Storage, Lockbox и Cloud Function созданы; документы хранятся в приватном S3-бакете, DataLens подключён по CSV.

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

Код доставляется из GitHub `kruStrip/LeadGuard`; рабочая копия — `/opt/leadguard` (владелец `leadguard`, `safe.directory` настроен), `origin` указывает на публичный репозиторий. Bare-репозиторий `/srv/leadguard.git` остаётся локальной резервной копией истории. Первичная установка:

```bash
sudo adduser --system --group --home /opt/leadguard --shell /bin/bash leadguard
sudo git clone /srv/leadguard.git /opt/leadguard
sudo chown -R leadguard:leadguard /opt/leadguard
sudo -u leadguard git config --global --add safe.directory /opt/leadguard

sudo -u leadguard -H python3 -m venv /opt/leadguard/.venv
sudo -u leadguard -H /opt/leadguard/.venv/bin/pip install -e /opt/leadguard
```

`/opt/leadguard/.git/info/exclude` содержит `.cache/` и `.gitconfig`; `terraform.tfvars`, state, `.env` и приватные ключи в репозиторий не попадают. Дальнейшие релизы — через `scripts/deploy.sh` вручную или workflow `Deploy` на self-hosted runner (см. §10 и `docs/ci-cd.md`).

## 5. Конфигурация

```bash
sudo cp infrastructure/systemd/leadguard.env.example /etc/leadguard/leadguard.env
sudo chown root:leadguard /etc/leadguard/leadguard.env
sudo chmod 0640 /etc/leadguard/leadguard.env
sudo editor /etc/leadguard/leadguard.env
```

Фактический режим — `APP_ENV=production`: с 2026-12-01 публичный веб работает по HTTPS на `leadguard.kotelnikova-ek.ru`, `APP_COOKIE_SECURE=true`. API, PostgreSQL и metrics остаются на loopback. Порядок включения и доказательства — §8.1 и `docs/evidence/public-tls.md`; при необходимости вернуться к закрытому контуру достаточно вернуть `APP_ENV=education` и loopback-конфиг Nginx.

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

Все семь постоянно работающих юнитов `active`; `leadguard-secrets.service` — успешно завершившийся oneshot, который обновляет `/run/leadguard/runtime.env`. Ошибок конфигурации/подключения к БД в журнале нет. `leadguard-alerts` требует `/etc/leadguard/alerting.env` (см. ниже), иначе не стартует.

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
sudo ss -lntp | grep -E ':(80|443|8000|5432)\b'
# 0.0.0.0:80/443 — nginx (TLS), 127.0.0.1:8000 — API, 127.0.0.1:5432 — PostgreSQL
```

Nginx закрывает `/metrics` для внешних адресов (`404`) и добавляет security headers/CSP. Публичный TLS включён 2026-12-01: `leadguard.conf` слушает 80/443, HTTP редиректит на HTTPS, сертификат Let's Encrypt продлевается `certbot.timer`.

### 8.1. Публичный TLS для демо-домена

Публичный веб — осознанное отклонение от буквального N01 (см. `docs/acceptance.md`). API, PostgreSQL и metrics остаются на loopback.

**Статус: выполнено 2026-12-01.** A-запись добавлена, сертификат выпущен (Let's Encrypt, до 2027-03-01), `scripts/public_smoke.sh` — PASS, приложение переведено в `APP_ENV=production`. Протокол — `docs/evidence/public-tls.md`. Ниже — воспроизводимый порядок для повторного развёртывания.

Предпосылки:

- A-запись `leadguard.kotelnikova-ek.ru → 84.201.175.109` в Beget добавляет владелец; проверить `https://dns.google/resolve?name=leadguard.kotelnikova-ek.ru&type=A`;
- security group `leadguard-app` разрешает 80/443 с `0.0.0.0/0`;
- Certbot установлен (`certbot --version` → 2.9.0), каталог `/var/www/certbot` принадлежит `www-data`.

Порядок:

```bash
# 1. Bootstrap: только ACME, всё остальное — 503.
sudo cp infrastructure/nginx/leadguard-bootstrap.conf /etc/nginx/sites-available/leadguard.conf
sudo nginx -t && sudo systemctl restart nginx
curl -fsS http://leadguard.kotelnikova-ek.ru/.well-known/acme-challenge/ping || true

# 2. Сертификат без email (личный адрес не публикуем).
sudo certbot certonly --webroot -w /var/www/certbot \
  -d leadguard.kotelnikova-ek.ru --register-unsafely-without-email --agree-tos

# 3. Финальный конфиг: 80 → 443, HSTS, security headers.
sudo cp infrastructure/nginx/leadguard.conf /etc/nginx/sites-available/leadguard.conf
sudo nginx -t && sudo systemctl restart nginx

# 4. Приложение в production.
sudo sed -i 's/^APP_ENV=.*/APP_ENV=production/' /etc/leadguard/leadguard.env
sudo sed -i 's/^APP_COOKIE_SECURE=.*/APP_COOKIE_SECURE=true/' /etc/leadguard/leadguard.env
sudo systemctl restart 'leadguard-*'

# 5. Внешняя проверка.
SMOKE_PASSWORD='<demo-password>' scripts/public_smoke.sh
```

`scripts/public_smoke.sh` проверяет `https://<домен>/health/live` (200), редирект 80→443, HSTS и security headers, недоступность `/metrics` (404), CN и цепочку сертификата, разрешённые TLS 1.2/1.3 и отказ TLS 1.1. Продление — `certbot.timer` (systemd), проверка — `certbot renew --dry-run`.

Если домен ещё не резолвится, шаги 1–3 не выполняются: сертификат не выпустить. В этом состоянии Nginx остаётся на loopback, публичный вход в веб отсутствует.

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
ssh -i <private-key> -N -L 127.0.0.1:18080:127.0.0.1:8000 <admin>@84.201.175.109
# далее http://127.0.0.1:18080/ в браузере (API/UI напрямую, без Nginx)
```

Проверка закрытого контура:

```bash
sudo ss -lntp | grep -E ':(80|443|6432|8000|5432)\b'
curl -m 3 http://<private-ip>:80/   # должно быть отказано
```

Публичные 80/443 намеренно открыты только для демо-домена и только для веб-слоя; 5432/8000/6432/9090/9100/9115 SG не разрешает.

## 10. Контролируемый релиз

```bash
cd /opt/leadguard
sudo APP_DIR=/opt/leadguard SMOKE_PASSWORD='<demo-admin-password>' \
  SMOKE_BASE_URL='https://leadguard.kotelnikova-ek.ru' \
  bash scripts/deploy.sh master --yes
```

`SMOKE_PASSWORD` обязателен: без него скрипт завершается с ошибкой до любых изменений. Скрипт:

1. печатает текущую ревизию и напоминает снять проверенный backup;
2. при заданных `BACKUP_SOURCE_DSN`/`BACKUP_TARGET_DSN` выполняет restore-check;
3. делает `git fetch --tags --prune origin`; имя ветки резолвится в свежий `origin/<branch>`, а не в устаревший локальный ref;
4. переходит в detached HEAD на целевой commit;
5. переустанавливает пакет в venv;
6. запускает `leadguard-secrets.service`, загружает `/etc/leadguard/leadguard.env`, `/run/leadguard/runtime.env` и `/root/leadguard-migrate.dsn`, применяет миграции ролью `leadguard_migrate`;
7. перезапускает сервисы (`leadguard-api/-publisher/-delivery/-reconcile/-checks/-alerts`), проверяет `is-active`, печатает журнал при падении;
8. запускает smoke test (с `METRICS_TOKEN`, если он есть в env) по `SMOKE_BASE_URL`; по умолчанию это `http://127.0.0.1:8000`, но в production нужен `https://<домен>`, иначе `Secure`-cookie не сохраняется и проверка ложно падает. `/metrics` при заданном `METRICS_TOKEN` проверяется отдельным запросом к `http://127.0.0.1:8000/metrics`, потому что публичный Nginx отдаёт для него `404`.

Фактический прогон 2026-12-01 на ревизии `939603e`:

```text
current release: 3dc8676
target release:  939603e
migrations applied
health/live: 200
health/ready: 200
login: 200
api/leads: 200
web/app: 200
metrics: 200
SMOKE TEST PASSED
release 939603e deployed and smoke-tested
```

Проверка кода перед релизом на VM: `pytest` — **219 passed** локально на текущей ревизии; на VM последний полный прогон — 189 passed на `25cd41f`; исторический прогон на `9e80688` — 174 passed.

Релиз `0bbeb4f` (runtime-секреты перед миграцией и воркерами) развёрнут self-hosted runner'ом 2026-12-01: CI run `46746808008` — success, Deploy run `46747092182` — `release 0bbeb4f deployed and smoke-tested`. Документы переведены на S3, ключи приходят из Lockbox в `/run/leadguard/runtime.env`.

Релиз `21c795e` с amoCRM-адаптером развёрнут тем же `scripts/deploy.sh master --yes` 2026-12-01: миграции применились, smoke-тест — все 200, `SMOKE TEST PASSED`. На ревизии `21c795e` — 174 passed, из них 24 контрактных теста адаптера; на VM выполнены smoke и проверка `check_connection` к реальному аккаунту (HTTP 200). Токен передан только в `/etc/leadguard/leadguard.env`, вне Git и логов.

### AutoSSH и TLS

`infrastructure/client/leadguard-tunnel.service.example` — клиентский systemd/autossh-юнит для удержания туннеля (`18080` → API `127.0.0.1:8000`, `19090` → Prometheus); сам юнит **не включался** (autossh не установлен), но его правила проверены обычным `ssh -N`: health/live, health/ready и Prometheus `/-/ready` вернули `200`, `systemd-analyze verify` не нашёл ошибок синтаксиса. Для публичного веба туннель не нужен. Серверный TLS применён: `infrastructure/nginx/leadguard-bootstrap.conf` использовался для ACME, `infrastructure/nginx/leadguard.conf` — финальный режим; порядок — в §8.1. Контур работает в `APP_ENV=production`, SSH-туннель остаётся резервным способом доступа к loopback-сервисам.

## 11. Rollback

1. Зафиксировать инцидент и не выполнять повторную миграцию «наугад».
2. Переключиться на предыдущий проверенный тег: `scripts/deploy.sh <previous-tag> --yes`.
3. Если миграция несовместима — восстановить БД из проверенной копии по `docs/runbooks/restore.md`; это отдельное согласованное действие.
4. Проверить `/health/ready`, smoke test, метрики, отсутствие новых SEV1.
5. Записать факты, время, commit и результат в `docs/evidence/`.

## 12. Ограничения

- Одна VM — единая точка отказа; HA и SLA не заявляются.
- Локальный PostgreSQL не имеет управляемых backup/HA; ежедневный backup автоматизирован. Off-site копия в Object Storage настроена и проверена восстановлением; `pg_receivewal` + ежедневный `pg_basebackup` дают PITR (RPO ≈ 1 мин, `PITR_VERIFIED`); управляемый отказ managed-БД не проверялся.
- Managed PostgreSQL не создавался; его включение — платное действие и меняет контур. Object Storage используется для off-site backup, WAL/base и документов.
- `APP_ENV=production` с Secure-cookie и публичным TLS включён 2026-12-01; сертификат Let's Encrypt действует до 2027-03-01 и продлевается автоматически. Публичный веб — осознанное отклонение от N01.
- Реальная amoCRM подключена как внешняя интеграция (долгоживущий токен, scope «Доступ к данным аккаунта»). Токен хранится только в `/etc/leadguard/leadguard.env` (`0640 root:leadguard`). Проверена доставка синтетической заявки в воронку `11555110` (сделка `16828203`, `accepted:verified`); см. `docs/evidence/acceptance-run.md` §10.
- В amo-market остаётся одна запись `LeadGuard` — рабочая интеграция ID `77f42f2c-8ae0-4f30-ab31-0bbef3714af7`. Дубликат `19692b11-4435-45ad-8241-01d80a1080dd` удалён вручную через «Редактировать → Удалить интеграцию»; после удаления `check_connection` рабочей интеграции снова вернул HTTP 200. Эмулятор в текущем контуре выключен; интеграции seed-компаний остаются `emulator` и штатно пропускаются сверкой.
- Cloud Function watchdog и DataLens развёрнуты; Monium не подключался. Lockbox хранит ключи off-site backup, документов, Telegram watchdog и GigaChat. Живой вызов GigaChat выполнен 2026-12-02 (`GigaChat-2`, `status=OK`), протокол — `docs/evidence/gigachat-live.md`.
- Prometheus и exporters слушают только loopback; Alertmanager отсутствует, но Telegram-нотификатор доставляет firing/recovery, пока живы VM и сеть. Полный отказ VM снаружи не наблюдается.
- Бюджетный алерт не останавливает ресурсы; контроль ручной.
