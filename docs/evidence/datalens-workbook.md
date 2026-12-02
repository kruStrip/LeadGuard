# Evidence — DataLens: подключение, датасеты, чарты, дашборд

Дата сборки: **2026-12-02** (актуальный снимок — `2026-12-02T08:56:07Z`,
снимок для загрузки в DataLens — `2026-12-02T08:32:05Z`, первый снимок —
`2026-12-01T20:52:54Z`).
Назначение: доказать, что BI-снимок LeadGuard загружен в DataLens и на нём
собраны рабочие датасеты, чарты и дашборд, а числа сходятся с API/UI.

Связанные документы: [`docs/datalens.md`](../datalens.md),
[`docs/evidence/datalens-snapshot.md`](datalens-snapshot.md),
[`scripts/datalens_snapshot.py`](../../scripts/datalens_snapshot.py).

## 1. Организация и воркбук

| Параметр | Значение |
|---|---|
| Организация | `organization-typhoon-375` |
| Воркбук | **LeadGuard BI** (`6mc0mzde5m0yp`) |
| Тариф | пробный период 15 дней без привязки платёжного аккаунта; далее бесплатное место (1 пользователь) |

## 2. Созданные объекты

| Объект | Тип | ID | Ссылка |
|---|---|---|---|
| LeadGuard CSV snapshots | подключение «Файлы» (CSV) | `9pf4vqznpqv0s` | <https://datalens.ru/connections/9pf4vqznpqv0s-leadguard-csv-snapshots> |
| LeadGuard daily delivery | датасет (`daily_series.csv`) | `m2shfpcptbg25` | <https://datalens.ru/datasets/m2shfpcptbg25-leadguard-daily-delivery> |
| LeadGuard errors | датасет (`errors.csv`) | `dtj8nmdis32gw` | <https://datalens.ru/datasets/dtj8nmdis32gw-leadguard-errors> |
| LeadGuard sources | датасет (`sources.csv`) | `ua0qfky2enhad` | <https://datalens.ru/datasets/ua0qfky2enhad-leadguard-sources> |
| LeadGuard summary | датасет (`summary.csv`, поля `metric`/`value`) | `gwmcjeip4zbmz` | <https://datalens.ru/datasets/gwmcjeip4zbmz-leadguard-summary> |
| LeadGuard security | датасет (`security.csv`) | `4kdl1rgu15yun` | <https://datalens.ru/datasets/4kdl1rgu15yun-leadguard-security> |
| LeadGuard — доставка по дням | линейный чарт | `csi7h78tsnpav` | <https://datalens.ru/wizard/csi7h78tsnpav-leadguard-dostavka-po-dnyam> |
| LeadGuard — ошибки доставки | столбчатый чарт | `2i8xjzeus69ul` | <https://datalens.ru/wizard/2i8xjzeus69ul-leadguard-oshibki-dostavki> |
| LeadGuard — источники | таблица | `q6wmmz0uq0t29` | <https://datalens.ru/wizard/q6wmmz0uq0t29-leadguard-istochniki> |
| LeadGuard — безопасность | столбчатый чарт | `iyrzmhcvsygy1` | <https://datalens.ru/wizard/iyrzmhcvsygy1-leadguard-bezopasnost> |
| **LeadGuard — доставка лидов** | дашборд | `aqg78lgimfa6t` | <https://datalens.ru/aqg78lgimfa6t-leadguard-dostavka-lidov> |

Скриншоты: дашборд — [`datalens-dashboard.png`](datalens-dashboard.png)
(первая сборка) и [`datalens-dashboard-2026-12-02.png`](datalens-dashboard-2026-12-02.png)
(после ручного обновления; на обоих три чарта и KPI-текст); чарт безопасности —
[`datalens-security-2026-12-02.png`](datalens-security-2026-12-02.png).

## 3. Загруженный снимок

Каталог `datalens-snapshot/20261201T205254Z/`, `manifest.json`:

```text
summary.csv:       19 rows
daily_series.csv:  30 rows
errors.csv:         5 rows
sources.csv:        2 rows
quality.csv:        8 rows
leads.csv:        400 rows
skipped security: HTTP 403 (у роли owner нет audit.read)
```

Позже (2026-12-02) снимок `20261202T085607Z` собран с отдельной ролью
`security` (`--security-login`) и содержит все шесть CSV, включая
`security.csv` (10 строк); `skipped` пуст, `manifest.json` фиксирует
`security_login: security`. Именно этот файл публикуется в подключение
`9pf4vqznpqv0s` (см. §5).

SHA-256 `summary.csv` — `0e1c695e…66fc80a8`, `daily_series.csv` —
`ad07c531…25e93fb5` (полностью в `manifest.json`; CSV в Git не коммитятся).

## 4. Сходимость чисел

`summary.csv` (30 дней, 2026-11-01 → 2026-12-01):

```text
total=396  delivered=308  failed=22  unknown=56  manual_review=10
delivery_rate=0.7778  p95_latency_seconds=175.0  open_incidents=2
estimated_at_risk_rub=162800.0  cpl_rub=1850.0
```

Проверки:

- `308 / 396 = 0.7778` — совпадает с `delivery_rate`;
- `22 + 56 + 10 = 88`, `396 − 308 = 88` — недоставленные учтены полностью;
- `sum(daily_series.total) = 396`, `sum(delivered) = 308`, `sum(problem) = 88`
  — серия по дням сходится со сводкой;
- `sources`: 198 + 198 = 396, 154 + 154 = 308, 44 + 44 = 88 — разрез сходится;
- `errors`: 5 кодов, сумма 52 — это **попытки**, а не заявки: у части заявок
  несколько неудачных попыток, поэтому 52 ≠ `failed=22`. Это ожидаемо и
  отражено в подписи чарта (счётчик по коду ошибки).

На дашборде KPI-текст повторяет проверенную сводку; линейный чарт показывает
`total/delivered/problem` по дням, столбчатый — попытки по кодам, таблица —
источники. Числа совпадают с `/api/v1/analytics/summary` и `/app/analytics`
на момент снимка.

## 5. Ручное обновление 2026-12-02

Снимок `20261202T083204Z` (период 2026-11-02 → 2026-12-02) загружен в то же
подключение. Использовался путь **… → Заменить** для каждого из файлов,
затем **Сохранить изменения**; кнопка стала неактивной. Попытка добавить файлы
через **Загрузить файлы** ожидаемо завершилась ошибкой
`Data source title conflicts with another source` — этот путь для планового
обновления не используется. Снимок `20261202T085607Z` добавил `security.csv`;
после этого в подключении шесть файлов. По `security.csv` создан датасет
`LeadGuard security` (`4kdl1rgu15yun`) и чарт «LeadGuard — безопасность»
(`iyrzmhcvsygy1`).

```text
total=394  delivered=306  failed=22  unknown=56  manual_review=10
delivery_rate=0.7766 (77,7%)  leads.csv=396 rows
sources: 197 + 197 = 394; delivered 153 + 153 = 306
```

После сохранения линейный чарт начинается с 02.11.2026, таблица источников
показывает по 197 лидов, KPI-текст обновлён на 394/306/77,7%. Скриншот —
[`datalens-dashboard-2026-12-02.png`](datalens-dashboard-2026-12-02.png).

## 6. Ограничения и честный статус

| Пункт | Статус | Комментарий |
|---|---|---|
| Живое подключение к PostgreSQL | **BLOCKED** | БД слушает loopback; публикация порта нарушает N01/N02; managed PostgreSQL не в бюджете |
| Автоматическое обновление | **NOT RUN** | Yandex Query отключён 01.12.2026; официальный Files-коннектор не имеет API/расписания; планового обновления нет |
| Ручное обновление CSV | **DONE** | 2026-12-02 заменены все файлы (6, включая `security.csv`) через **Заменить**, дашборд пересчитан и сохранён; числа сверены с API |
| Совместный доступ | **BLOCKED** | Бесплатный тариф — одно место; публичной ссылки без авторизации нет |
| `summary.csv` как датасет | **DONE** | Поля отображаются как `metric`/`value`; фильтр по умолчанию `metric NE (metric)` отбрасывает заголовок; сохранено и проверено перезагрузкой |
| `security.csv` | **DONE** | Снимается ролью `security` (`audit.read`), датасет `4kdl1rgu15yun` и чарт `iyrzmhcvsygy1` созданы |
| ПДн | OK | Данные синтетические; в `leads.csv` только технические поля |

**Итог:** DataLens подключён и дашборд собран; ограничение — ручное обновление
снимка и одно рабочее место. Это осознанный бюджетный компромисс, а не
«живой» коннект к БД.