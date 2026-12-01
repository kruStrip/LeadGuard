# LeadGuard — CI/CD

**Статус:** CI на GitHub-hosted runner; CD — на self-hosted runner внутри демо-VM. Публичный репозиторий: <https://github.com/kruStrip/LeadGuard>.

## 1. Схема

```text
push / pull request
        │
        ▼
GitHub Actions, workflow `CI` (ubuntu-latest)
  ├── quality: ruff, mypy, compileall, pytest на PostgreSQL 17
  ├── terraform-format: terraform fmt -check
  └── docs: обязательные документы на месте

tag v* / workflow_dispatch
        │
        ▼
GitHub Actions, workflow `Deploy`
        │  задание маршрутизируется по меткам
        ▼
self-hosted runner в VM leadguard-app-a
        │  sudo -n SMOKE_PASSWORD=… SMOKE_BASE_URL=… /usr/local/sbin/leadguard-deploy.sh <ref> --yes
        ▼
scripts/deploy.sh: fetch → checkout --detach → pip install -e .
        → alembic migrate → restart leadguard-* → smoke_test.py
```

GitHub **не** подключается к ВМ по SSH: задание забирает раннер, который сам открывает исходящее соединение на 443. Поэтому приватный SSH-ключ не хранится в секретах, а security group по-прежнему пускает 22 только из доверенного CIDR.

## 2. CI

`.github/workflows/ci.yml` запускается на push в `main`/`master` и на pull request:

| Job | Что проверяет |
|---|---|
| `quality` | `ruff check`, `mypy backend`, `compileall`, `pytest` на сервисном PostgreSQL 17 с реальными миграциями |
| `terraform-format` | `terraform fmt -check -recursive infrastructure/terraform` (Terraform 1.9.8) |
| `docs` | наличие README и ключевых документов |

Секреты в CI не нужны: тесты используют синтетические значения и сервисный контейнер БД.

## 3. CD

`.github/workflows/deploy.yml`:

- ручной запуск `workflow_dispatch`: ветка или тег выбирается в диалоге «Run workflow» (`github.ref_name`);
- автоматический запуск на push тега `v*` — деплоится тот же тег;
- `concurrency: deploy-leadguard` не даёт двум деплоям идти одновременно;
- секрет `SMOKE_PASSWORD` передаётся только в окружение шага и не печатается;
- `SMOKE_BASE_URL=https://leadguard.kotelnikova-ek.ru`: в production cookie имеют флаг `Secure`, поэтому smoke через `http://127.0.0.1:8000` теряет сессию и ложно падает на `api/leads`/`web/app`. Проверяется тот же путь, что у пользователя — через Nginx и TLS. `/metrics` при этом проверяется отдельно по loopback: публичный сайт намеренно отдаёт для него `404`.

### 3.1. Раннер

Раннер установлен в `/opt/actions-runner` под отдельным непривилегированным пользователем `ghrunner` с метками `self-hosted, linux, x64, leadguard`. Служба:

```bash
sudo /opt/actions-runner/svc.sh install ghrunner
sudo /opt/actions-runner/svc.sh start
sudo /opt/actions-runner/svc.sh status
```

Регистрация — одноразовым токеном, который не хранится в репозитории:

```bash
gh api -X POST repos/kruStrip/LeadGuard/actions/runners/registration-token --jq .token
# токен передать в ./config.sh и не сохранять
```

### 3.2. Права на деплой

Раннер не имеет root и не может править файлы приложения. Ему разрешён ровно один root-owned скрипт:

```text
# /etc/sudoers.d/leadguard-deploy
ghrunner ALL=(root) NOPASSWD:SETENV: /usr/local/sbin/leadguard-deploy.sh
```

`/usr/local/sbin/leadguard-deploy.sh` — установленная вручную root-owned копия `scripts/deploy.sh` (`root:root 0755`). Она не перезаписывается деплоем: изменение самого деплой-скрипта требует осознанной переустановки администратором. Так приложение и его рабочая копия под пользователем `leadguard` не могут подменить код, который выполняется от root.

`SETENV` нужен, чтобы передать `SMOKE_PASSWORD` в `sudo`; пароль не попадает в argv, только в окружение процесса.

### 3.3. Рабочая копия на VM

`/opt/leadguard` — обычный checkout, у которого `origin` указывает на публичный GitHub:

```bash
sudo -u leadguard git -C /opt/leadguard remote set-url origin https://github.com/kruStrip/LeadGuard.git
sudo -u leadguard git -C /opt/leadguard fetch --tags --prune origin
```

Публичный репозиторий читается анонимно; токен GitHub на VM не нужен. Bare-репозиторий `/srv/leadguard.git` остаётся локальной резервной копией истории и больше не является источником релизов.

### 3.4. Запуск и проверка

```bash
gh workflow run deploy.yml --ref master
gh run watch
```

Успех — зелёный job `Deploy` и строка `release <sha> deployed and smoke-tested` в логе. Проверены оба пути: ручной запуск на `master` (run `46718263340`) и push тега `v0.1.0` (run `46718651298`). Дополнительно на VM:

```bash
systemctl is-active leadguard-api leadguard-publisher leadguard-delivery leadguard-reconcile leadguard-checks
curl -fsS http://127.0.0.1:8000/health/ready
```

### 3.5. Откат

Деплой неразрушающий, схема БД назад автоматически не откатывается. Откат кода:

```bash
gh workflow run deploy.yml --ref <предыдущий-тег>
```

Если релиз содержал миграцию, сначала принимается отдельное решение о схеме и восстановлении из backup (`docs/backup-restore.md`), затем деплоится предыдущий коммит.

## 4. Ограничения

- Self-hosted runner выполняет код из репозитория на VM. Поэтому workflow деплоя запускается только вручную или по тегу, а не на каждый push; pull request из форков не получает доступ к раннеру без approve.
- Раннер живёт на той же VM, что и приложение: при полном отказе VM деплой недоступен, как и мониторинг.
- Секрет `SMOKE_PASSWORD` — единственный секрет GitHub. Токены Telegram, amoCRM, БД и S3 в GitHub не хранятся: они лежат только на VM (`/etc/leadguard/*.env`, Lockbox, `/root/*.dsn`).
- Публичный веб (80/443) — осознанное отклонение от N01; см. `docs/acceptance.md` и `docs/deployment.md` §8.1.