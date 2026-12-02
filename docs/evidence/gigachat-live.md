# Evidence — живой вызов GigaChat

Дата прогона: **2026-12-02 08:10 UTC**. Стенд: `leadguard-app-a`
(`84.201.175.109`), API на loopback `127.0.0.1:8000`, `APP_ENV=production`.

Назначение: подтвердить, что облачная модель GigaChat действительно получает
только проверенные результаты инструментов агента и возвращает русский
пересказ, а при сбое приложение деградирует к детерминированному ответу.

## 1. Конфигурация

| Параметр | Значение |
|---|---|
| `AI_BACKEND` | `gigachat` |
| `GIGACHAT_BASE_URL` | `https://api.giga.chat/v1` (по умолчанию) |
| `GIGACHAT_OAUTH_URL` | `https://ngw.devices.sberbank.ru:9443/api/v2/oauth` |
| `GIGACHAT_MODEL` | `GigaChat-2` |
| `GIGACHAT_SCOPE` | `GIGACHAT_API_PERS` |
| `GIGACHAT_CA_BUNDLE` | `/etc/leadguard/russian_trusted_root_ca.pem` |
| Ключ | Lockbox `leadguard-gigachat` (`e6q5pf7avk9o05ki5p4k`), ключ `auth_key`, версия `e6q628ni6gdo0eo00nvo` |

Ключ и OAuth-токен не печатались и не сохранялись в Git, журналах или переписке.
Runtime-файл `/run/leadguard/runtime.env` — `0600 leadguard:leadguard`.

## 2. Проверка модели и endpoint

`GET https://api.giga.chat/v1/models` с OAuth-токеном вернул `200` и список:
`GigaChat-2`, `GigaChat-2-Max`, `GigaChat-2-Pro`, `GigaChat-3-Lightning`,
`GigaChat-3-Pro`, `GigaChat-3-Ultra`, а также Embeddings-модели.

**Найденная и исправленная причина первого сбоя.** При дефолтной модели
`GigaChat` endpoint возвращал `404 Not Found`: в каталоге `api.giga.chat`
такой модели нет. После установки `GIGACHAT_MODEL=GigaChat-2` (и смены дефолта
в `backend/app/core/config.py`) вызов стал успешным.

## 3. Живой прогон агента

Аутентифицированный вызов `POST /api/v1/agents/ask` (cookie-сессия + CSRF,
пользователь `owner`, агент `quality_controller`):

- `run_id`: `ede2a142-9bcb-4275-a152-3563aa98824a`
- `status`: `OK`
- инструменты: `["get_quality_report"]`
- в ответе присутствует отдельный блок `**AI:**` с русским пересказом фактов.

Фрагмент `**AI:**`-блока (без изменений):

> За последнюю неделю обработано 90 заявок и 90 событий источника. Обнаружено
> 11 повторных доставок событий и 4 конфликта payload, требующие ручной проверки
> источника. Различий между журналами, недоставленных без CRM ID и несовпадающих
> полей не выявлено.

Модель только пересказала уже вычисленные детерминированные факты; новых чисел,
имён и рекомендаций не добавила.

**Повторная проверка после деплоя `ebdd105`** (2026-12-02 08:16 UTC): агент
`quality_controller`, `run_id=3b47601a-6202-4da5-8ab2-9de68d81ea48`,
`status=OK`, в ответе присутствует `**AI:**`, в БД `model=gigachat`. Это
подтверждает, что новый дефолт `GigaChat-2` работает из развёрнутого кода, а не
только из временной переменной окружения.

## 4. Подтверждение в БД и журнале

Последние запуски агентов в PostgreSQL (`127.0.0.1:5432`, база `leadguard`):

```text
status | model
-------+--------------
OK     | gigachat
OK     | deterministic
DENIED | deterministic
```

В журнале `leadguard-api.service` за время успешного прогона нет сообщений
`gigachat narration failed`. Единственное предупреждение относится к более
раннему вызову с неверной моделью (`404`) до исправления.

## 5. Ограничения

- Проверен один реальный вызов; устойчивость к длительным сбоям провайдера
  подтверждается только детерминированным fallback и unit-тестами.
- Публичная модель не получает инструментов и не имеет доступа к БД; она
  пересказывает переданный JSON.
- Ключ хранится в Lockbox; ротация — добавлением новой версии секрета и
  перезапуском `leadguard-secrets.service` и `leadguard-api.service`.
