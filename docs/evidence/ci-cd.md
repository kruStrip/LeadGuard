# LeadGuard — протокол публикации на GitHub и CI/CD

**Дата:** 2026-12-01
**Репозиторий:** <https://github.com/kruStrip/LeadGuard> (PUBLIC, default branch `master`)
**Runner:** self-hosted, `fhm2662lthborus1eida`, labels `self-hosted, Linux, X64, leadguard`, status `online`.
**Секреты:** в GitHub хранится только `SMOKE_PASSWORD`; его значение — демонстрационный пароль, уже присутствующий в `backend/app/seed.py`. Токены Telegram, amoCRM, БД и Object Storage в GitHub не добавлялись.

## 1. Публикация

- История переписана: автор `katya.kotel@bk.ru` заменён на `kruStrip@users.noreply.github.com`; коммиты агента сохранили `agent@leadguard.local`.
- После перезаписи обновлены ссылки на ревизии в документации.
- Ветка `master` отправлена в GitHub; локальный bare-репозиторий `/srv/leadguard.git` обновлён force-push и остаётся резервной копией.

Итоговая вершина на момент прогона:

```text
$ git log --oneline -2
d2e4f7e Fix deploy workflow triggers for GitHub validation
2f3a94b Fix analytics row typing for CI on Python 3.12
```

## 2. CI

Run [46718216883](https://github.com/kruStrip/LeadGuard/actions/runs/46718216883), commit `d2e4f7e`, событие `push`:

```text
quality           success
terraform-format  success
docs              success
```

`quality` включает `ruff`, `mypy`, `compileall` и `pytest` на PostgreSQL 17; `terraform-format` — `terraform fmt -check`; `docs` — наличие обязательных документов.

Первый прогон (`46715874586`) упал на `mypy` под Python 3.12: распаковка строк SQLAlchemy типизировалась как `object`. Исправлено явным `cast` в `backend/app/modules/analytics/service.py` (коммит `2f3a94b`), после чего CI зелёный.

Позднее документация о публичном TLS опубликована коммитом `c4f354d`; CI run
[46725310153](https://github.com/kruStrip/LeadGuard/actions/runs/46725310153) —
`success` (quality, docs, terraform-format).

## 3. CD

Run [46718263340](https://github.com/kruStrip/LeadGuard/actions/runs/46718263340), `workflow_dispatch` на `master`:

```text
Describe target                                        success
Deploy, migrate, restart and smoke-test                success
release d2e4f7e deployed and smoke-tested
health/live: 200
health/ready: 200
login: 200
api/leads: 200
web/app: 200
metrics: 200
SMOKE TEST PASSED
```

После деплоя на VM:

```text
$ sudo -u leadguard git -C /opt/leadguard log --oneline -1
d2e4f7e Fix deploy workflow triggers for GitHub validation
$ systemctl is-active leadguard-api leadguard-publisher leadguard-delivery \
    leadguard-reconcile leadguard-checks leadguard-alerts
active (все шесть)
$ curl -fsS http://127.0.0.1:8000/health/ready
{"ok":true,"status":"ready","database":{"ok":true,"server_version":"16.15 ..."},"version":"0.1.0","env":"education"}
```

GitHub не получал SSH-доступа к ВМ: задание выполнил раннер внутри VM, исходящее соединение на 443. Security group по-прежнему пускает 22 только из доверенного CIDR.

### 3.1. Автоматический деплой по тегу

Тег `v0.1.0` (annotated) отправлен в GitHub; сработал триггер `push: tags: ["v*"]`:

```text
run 46718651298
deploy ref: v0.1.0
release 09484b3 deployed and smoke-tested
SMOKE TEST PASSED (health/live, health/ready, login, api/leads, web/app, metrics = 200)
```

После прогона `/opt/leadguard` на VM находится на `09484b3`, все шесть сервисов `active`.

## 4. Исправления по ходу

1. **Workflow не регистрировался.** Причина — контекст `inputs` в workflow, у которого есть триггер `push`; GitHub считал файл невалидным целиком. Убран `inputs`, ручной запуск использует выбранную ветку/тег (`github.ref_name`).
2. **Mypy на Python 3.12.** Явный `cast` вместо неявной распаковки `Row`; локальный mypy на Python 3.14 проходил, CI на 3.12 — нет.
3. **Права деплоя.** Раннер работает под отдельным пользователем `ghrunner`; sudoers разрешает только `/usr/local/sbin/leadguard-deploy.sh` (root-owned копия `scripts/deploy.sh`) с `SETENV` для `SMOKE_PASSWORD`.

## 5. Ограничения

- Self-hosted runner живёт на той же VM: при полном отказе VM недоступны и приложение, и деплой.
- Деплой запускается вручную или по тегу `v*`, а не на каждый push; это снижает риск выполнения произвольного кода на VM.
- Изменение самого `deploy.sh` требует переустановки root-owned копии администратором — автоматический деплой её не перезаписывает.
- На момент прогона публичный TLS ждал A-записи домена; позже в тот же день он был включён и проверен — см. `docs/evidence/public-tls.md`.