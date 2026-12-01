# LeadGuard — DataLens и BI-снимок

## 1. Что уже есть

BI-слой считается в приложении и доступен тремя способами:

| Способ | Что даёт | Доступ |
|---|---|---|
| SQL-представления/агрегаты в коде | формулы доставки, серии по дням, ошибки, источники, качество | `backend/app/modules/analytics/service.py` |
| HTTP API | `/api/v1/analytics/{summary,series,quality,security}`, `/api/v1/leads/export.csv` | сессия с `analytics.read` / `reports.write` / `audit.read` |
| UI `/app/analytics` | те же числа на дашборде | роль `owner`/`admin` |

Проверено тестами (`tests/integration/test_analytics.py`, `tests/integration/test_leads_api.py`) и в приёмке (F09): числа API/UI совпадают, CSV-экспорт аудитируется.

## 2. Почему нет живого подключения DataLens к БД

DataLens мог бы подключиться к PostgreSQL как к источнику, но:

- PostgreSQL слушает только `127.0.0.1:5432`; публикация порта нарушает закрытый контур (N01/N02) и не согласована;
- DataLens в Yandex Cloud работает из своего облачного контура, поэтому loopback-адрес ему недоступен;
- managed PostgreSQL, доступный из DataLens, стоит дороже бюджета (см. `docs/costs.md`);
- бесплатный тариф DataLens — одно индивидуальное место без совместного доступа.

Поэтому честный статус F09 — **PARTIAL**: BI-формулы и API/UI готовы, DataLens как сервис **не подключён**, а вместо живого коннекта снимается CSV-снимок, который аналитик загружает в DataLens вручную.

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

## 4. Загрузка в DataLens (ручной шаг)

1. DataLens → **Создать → Подключение → Файлы** (CSV), загрузить `summary.csv`, `daily_series.csv`, `errors.csv`, `sources.csv`, `leads.csv`.
2. Для каждого файла создать датасет; `date` в `daily_series.csv` — тип «Дата», `count`/`total` — «Целое число», `delivery_rate` — «Дробное число».
3. Собрать чарты: линия `total/delivered/problem` по `date`; столбцы `count` по `code`; таблица по `sources`; KPI из `summary`.
4. Сверить KPI с UI: `delivery_rate = delivered / total`, `problem = failed + unknown + manual_review`, `total = sum(daily_series.total)`.

Проверка сходимости обязательна: если DataLens показывает другие числа, ошибка в загрузке датасета, а не в BI-формулах. Фактический снимок и сверка — в [`docs/evidence/datalens-snapshot.md`](evidence/datalens-snapshot.md).

## 5. Ограничения (честно)

- **DataLens не подключён**: нет живого коннекта, датасеты не создавались (нет доступа к месту аналитика).
- Снимок — на момент запуска, не поток; обновление = повторный запуск скрипта.
- `security.csv` доступен не всем ролям: у `owner` нет `audit.read`, поэтому блок пропускается (в evidence зафиксировано).
- `leads.csv` содержит только технические поля, без имён/телефонов/почты, и ограничен 2000 строками экспорта.
- Данные учебного контура синтетические; реальные ПДн загружать в DataLens нельзя.