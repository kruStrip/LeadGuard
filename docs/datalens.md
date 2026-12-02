# LeadGuard — DataLens и BI-снимок

## 1. Что уже есть

BI-слой считается в приложении и доступен тремя способами:

| Способ | Что даёт | Доступ |
|---|---|---|
| SQL-представления/агрегаты в коде | формулы доставки, серии по дням, ошибки, источники, качество | `backend/app/modules/analytics/service.py` |
| HTTP API | `/api/v1/analytics/{summary,series,quality,security}`, `/api/v1/leads/export.csv` | сессия с `analytics.read` / `reports.write` / `audit.read` |
| UI `/app/analytics` | те же числа на дашборде | роль `owner`/`admin` |

Проверено тестами (`tests/integration/test_analytics.py`, `tests/integration/test_leads_api.py`) и в приёмке (F09): числа API/UI совпадают, CSV-экспорт аудитируется.

Поверх этого собран рабочий BI-контур в DataLens: подключение CSV, четыре датасета, три чарта и дашборд. Артефакты и сверка чисел — в [`docs/evidence/datalens-workbook.md`](evidence/datalens-workbook.md).

## 2. Почему CSV, а не живое подключение к БД

DataLens мог бы подключиться к PostgreSQL как к источнику, но:

- PostgreSQL слушает только `127.0.0.1:5432`; публикация порта нарушает закрытый контур (N01/N02) и не согласована;
- DataLens в Yandex Cloud работает из своего облачного контура, поэтому loopback-адрес ему недоступен;
- managed PostgreSQL, доступный из DataLens, стоит дороже бюджета (см. `docs/costs.md`);
- Yandex Query, через который раньше можно было строить коннектор к Object Storage, отключён 1 декабря 2026 года;
- бесплатный тариф DataLens — одно индивидуальное место без совместного доступа.

Поэтому источник DataLens — подключение типа **«Файлы» (CSV)**: аналитик загружает снимок, собранный скриптом. Это не поток и не живой коннект; ограничение зафиксировано в §5.

## 3. CSV-снимок одной командой

```bash
LEADGUARD_PASSWORD='…' scripts/datalens_snapshot.py \
  --base-url https://leadguard.kotelnikova-ek.ru --days 30
```

Скрипт:

1. логинится как `--login` (по умолчанию `owner`), пароль берёт из `--password` или `LEADGUARD_PASSWORD`, никогда не печатает его и не пишет в файлы;
2. запрашивает `/api/v1/analytics/{summary,series,quality,security}` за `--days` (1–90);
3. скачивает `/api/v1/leads/export.csv` за тот же период;
4. пишет файлы в `datalens-snapshot/<UTC-штамп>/` и `manifest.json` с числом строк и SHA-256 каждого файла.

| Файл | Содержимое | Колонки |
|---|---|---|
| `summary.csv` | сводка периода | `metric,value` (`total`, `delivered`, `failed`, `unknown`, `manual_review`, `delivery_rate`, `p95_latency_seconds`, `open_incidents`, `estimated_at_risk_rub`, `cpl_rub`, `by_status.*`) |
| `daily_series.csv` | динамика по дням | `date,total,delivered,problem` |
| `errors.csv` | причины сбоев | `code,outcome,count` |
| `sources.csv` | разрез по источникам | `source_id,name,total,delivered,problem` |
| `quality.csv` | качество данных | `metric,value` |
| `security.csv` | аудит-сводка | `metric,value` (только при `audit.read`; иначе блок пропускается и попадает в `skipped`) |
| `leads.csv` | сырые заявки (до 2000 строк) | `lead_id,trace_id,status,received_at,delivered_at,crm_id,failure_code,attempt_count,verification_status` |
| `manifest.json` | метаданные снимка | период, число строк, размеры и SHA-256 |

Скрипт не отправляет заявки, не меняет данные и не требует прав записи: только чтение и аудит-безопасный экспорт.

## 4. Что собрано в DataLens

Организация `organization-typhoon-375`, воркбук **«LeadGuard BI»** (`6mc0mzde5m0yp`).

| Объект | Тип | Идентификатор / ссылка |
|---|---|---|
| «LeadGuard CSV snapshots» | подключение «Файлы» (CSV) | `9pf4vqznpqv0s` |
| LeadGuard daily delivery | датасет по `daily_series.csv` | `m2shfpcptbg25` |
| LeadGuard errors | датасет по `errors.csv` | `dtj8nmdis32gw` |
| LeadGuard sources | датасет по `sources.csv` | `ua0qfky2enhad` |
| LeadGuard summary | датасет по `summary.csv` (сырые `metric/value`) | `gwmcjeip4zbmz` |
| «LeadGuard — доставка по дням» | линейный чарт | `csi7h78tsnpav` |
| «LeadGuard — ошибки доставки» | столбчатый чарт | `2i8xjzeus69ul` |
| «LeadGuard — источники» | таблица | `q6wmmz0uq0t29` |
| «LeadGuard — доставка лидов» | дашборд (3 чарта + KPI-текст) | `aqg78lgimfa6t` |

Прямая ссылка на дашборд: <https://datalens.ru/aqg78lgimfa6t-leadguard-dostavka-lidov>.

### Порядок ручного обновления

1. Запустить `scripts/datalens_snapshot.py` и получить свежий каталог `datalens-snapshot/<UTC-штамп>/`.
2. DataLens → подключение «LeadGuard CSV snapshots». Для каждого из пяти файлов
   (`summary.csv`, `daily_series.csv`, `errors.csv`, `sources.csv`, `leads.csv`)
   открыть меню **…** у строки файла → **Заменить** → выбрать одноимённый файл
   из свежего каталога.
3. Дождаться окончания загрузки (исчезнет «Загрузка...») и нажать
   **Сохранить изменения**. Кнопка станет неактивной — это признак успеха.
4. Открыть дашборд: чарты пересчитываются по новым файлам. KPI-текст —
   статический виджет, его нужно обновить вручную: **Редактировать** → выбрать
   текст → изменить период, число лидов/доставленных и `Delivery rate` →
   **Сохранить** в диалоге, затем **Сохранить** дашборд.
5. Сверить `delivery_rate = delivered / total`,
   `problem = failed + unknown + manual_review`,
   `total = sum(daily_series.total)`.

Важно: кнопка **Загрузить файлы** добавляет файл с тем же именем как новый.
Сохранение такого набора падает с ошибкой `Data source title conflicts with
another source`. Для планового обновления используйте именно **Заменить** у
существующей строки.

Сверка обязательна: если DataLens показывает другие числа, ошибка в загрузке датасета, а не в BI-формулах.

### Выполненное обновление 2026-12-02

Снимок `20261202T083204Z` загружен в подключение `9pf4vqznpqv0s` способом
**Заменить** для пяти файлов; дашборд сохранён. Контрольные числа:

```text
period 2026-11-02 … 2026-12-02
total=394  delivered=306  failed=22  unknown=56  manual_review=10
delivery_rate=0.7766 (77,7%)  leads.csv=396 rows
```

Числа дашборда совпали с API и `summary.csv`; скриншот —
[`docs/evidence/datalens-dashboard-2026-12-02.png`](evidence/datalens-dashboard-2026-12-02.png).

### Замечание о `summary.csv`

DataLens не распознал заголовок `metric,value` и создал поля `field1`/`field2`; первая строка данных осталась `metric/value`. Датасет сохранён как сырой справочник и **не используется в чартах** — KPI на дашборде выведены текстом из проверенного `summary.csv`. Пересоздание датасета с явным заголовком — улучшение, не блокер.

## 5. Ограничения (честно)

- **Нет живого обновления.** Снимок статичен на момент запуска; обновление = ручная замена CSV через **Заменить** (проверено 2026-12-02, см. §4). Планового обновления нет: Yandex Query отключён, а платный коннектор/место аналитика выходит за бюджет.
- **Одно место.** После 15-дневного триала DataLens автоматически переходит на бесплатный тариф с одним индивидуальным местом; совместная работа и публичная ссылка без авторизации недоступны.
- **Триал активирован без платёжного аккаунта**, поэтому автоматического списания нет; по окончании триала функциональность урезается, а не тарифицируется.
- `summary.csv` — сырой `metric/value`, заголовок не распознан (см. §4).
- `security.csv` доступен не всем ролям: у `owner` нет `audit.read`, поэтому блок пропускается (в evidence зафиксировано).
- `leads.csv` содержит только технические поля, без имён/телефонов/почты, и ограничен 2000 строками экспорта.
- Данные учебного контура синтетические; реальные ПДн загружать в DataLens нельзя.

**Статус F09:** **DONE (с ограничением)** — BI-формулы, API/UI, CSV-снимок и дашборд DataLens собраны и сверены; живое/плановое обновление заменено ручной перезагрузкой снимка.