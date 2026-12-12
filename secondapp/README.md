# Второе приложение на ВМ LeadGuard

Учебное задание: развернуть второе приложение на уже существующей виртуальной машине
LeadGuard и приложить скриншоты настройки.

## Что это

Отдельный Python-сервис `secondapp.service` на ВМ `leadguard-app-a`
(Yandex Cloud, Ubuntu 24.04 LTS). Приложение не зависит от LeadGuard, слушает только
loopback `127.0.0.1:8001` и публикуется через Nginx по адресу:

- https://leadguard.kotelnikova-ek.ru/second/ — страница приложения
- https://leadguard.kotelnikova-ek.ru/second/api/health — проверка состояния

## Состав

| Путь | Назначение |
| --- | --- |
| `app.py` | HTTP-сервис на стандартной библиотеке Python (`http.server`) |
| `static/style.css` | оформление страницы |
| `deploy/secondapp.service` | systemd-юнит, запуск от пользователя `secondapp` |
| `deploy/secondapp-location.conf` | фрагмент Nginx для `/second/` |
| `deploy/install.sh` | установка на ВМ |
| `screenshots/` | скриншоты настройки (6 шт.) |
| `secondapp-proof.pdf` | отчёт со скриншотами и пояснениями |

## Параметры развёртывания

- ВМ: `leadguard-app-a`, ID `fhm2662lthborus1eida`, зона `ru-central1-a`;
- ОС: Ubuntu 24.04 LTS, Python 3.12.3;
- сервис: `secondapp.service` (enabled, active), пользователь `secondapp` (uid 999);
- файлы: `/opt/secondapp/app.py`, `/opt/secondapp/static/style.css`;
- Nginx: `include /etc/nginx/snippets/secondapp-location.conf;` в HTTPS-блоке
  `leadguard.kotelnikova-ek.ru` (строка 87);
- наружу открыт только 443 (Nginx), порт 8001 доступен только с loopback.

## Установка

На ВМ, из корня репозитория:

```bash
sudo bash secondapp/deploy/install.sh
```

Скрипт создаёт системного пользователя, раскладывает файлы, включает юнит,
добавляет include в конфиг Nginx (с резервной копией), проверяет `nginx -t`,
перезапускает Nginx и выполняет проверки.

## Проверки

```bash
systemctl status secondapp.service --no-pager
ss -lntp | grep 8001
curl -fsS http://127.0.0.1:8001/api/health
curl -fsS -o /dev/null -w '%{http_code}\n' https://leadguard.kotelnikova-ek.ru/second/
curl -fsS -o /dev/null -w '%{http_code}\n' https://leadguard.kotelnikova-ek.ru/app/login
```

## Скриншоты

1. `secondapp-01-service-status.png` — `systemctl status`, пользователь, loopback-сокет, enabled;
2. `secondapp-02-systemd-unit.png` — полный юнит `secondapp.service`;
3. `secondapp-03-nginx-config.png` — фрагмент Nginx, строка include, `nginx -t`;
4. `secondapp-04-checks.png` — локальный API, публичные коды 200 и проверка LeadGuard;
5. `secondapp-05-files.png` — файлы, диск, Python, слушающий сокет;
6. `secondapp-06-browser.png` — страница приложения в браузере.

## Ограничения

Приложение учебное: состояние хранится в памяти процесса, отдельной БД нет,
промышленная эксплуатация не предполагается. Основные сервисы LeadGuard
(Nginx, FastAPI, PostgreSQL, Prometheus) не изменялись.
