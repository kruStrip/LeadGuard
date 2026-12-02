# Evidence — CSV-снимок для DataLens

Дата снимка: **2026-12-01 20:52 UTC** (`20261201T205254Z`). Назначение:
доказать, что BI-числа выгружаются в DataLens бюджетно и воспроизводимо, и
честно зафиксировать, что живого подключения DataLens к БД нет.

Связанные документы: [`docs/datalens.md`](../datalens.md),
[`docs/evidence/datalens-workbook.md`](datalens-workbook.md),
[`scripts/datalens_snapshot.py`](../../scripts/datalens_snapshot.py),
[`docs/costs.md`](../costs.md).

## 1. Команда

```bash
LEADGUARD_PASSWORD='…' scripts/datalens_snapshot.py \
  --base-url https://leadguard.kotelnikova-ek.ru --days 30 \
  --out datalens-snapshot
```

Пароль передан через переменную окружения и не попал ни в вывод, ни в файлы,
ни в историю shell. Логин — `owner` (синтетическая демонстрационная учётка).

## 2. Результат

```text
snapshot: datalens-snapshot/20261201T205254Z
  summary.csv: 19 rows
  daily_series.csv: 30 rows
  errors.csv: 5 rows
  sources.csv: 2 rows
  quality.csv: 8 rows
  leads.csv: 400 rows
  skipped security: HTTP 403
  manifest.json
```

`security.csv` пропущен осознанно: у роли `owner` нет `audit.read`
(`missing permission: audit.read`), и скрипт не подменяет данные, а фиксирует
пропуск в `manifest.json → skipped`. Отчёт по аудиту доступен роли с этим правом.

## 3. Манифест (фрагмент)

```json
{
  "generated_at": "2026-12-01T20:52:55+00:00",
  "base_url": "https://leadguard.kotelnikova-ek.ru",
  "days": 30,
  "row_counts": {"summary.csv": 19, "daily_series.csv": 30, "errors.csv": 5,
                 "sources.csv": 2, "quality.csv": 8, "leads.csv": 400},
  "skipped": {"security": "HTTP 403"},
  "files": {
    "summary.csv":       {"bytes": 426,   "sha256": "0e1c695e812c8183f180c279021e6dc91da95e44a0653079276799a066fc80a8"},
    "daily_series.csv":  {"bytes": 579,   "sha256": "ad07c5315a10fbf4f78e82dc6f12d591cb85e53b5706a09b8c6346b025e93fb5"},
    "errors.csv":        {"bytes": 166,   "sha256": "10631071ff8d7767e08dead06ec4d6d667aaf392e7f866aa8399e7784809f521"},
    "sources.csv":       {"bytes": 219,   "sha256": "363b38f1518890cfc7b2c20bae336c4a0705bf9f7f554133328c93e1dbabc079"},
    "quality.csv":       {"bytes": 250,   "sha256": "8442a7709a8869078ecf48de91ecad4e5aa2d0fcd54dbb69db3e38355fc4b8f6"},
    "leads.csv":         {"bytes": 68691, "sha256": "d63880bb2ad54f67c5c6f61cbe20c1d34efa1e9eedc325881f2980a959eeff1b"}
  }
}
```

Сами CSV в Git не коммитятся (`.gitignore → datalens-snapshot/`): это
синтетические данные стенда, их место — локальный каталог или загрузка в
DataLens, а не репозиторий. Повторный запуск даёт другой `summary.csv` только
при изменении данных стенда; `daily_series.csv`, `errors.csv`, `sources.csv`,
`quality.csv`, `leads.csv` совпали с предыдущим прогоном байт-в-байт.

## 4. Сходимость BI-чисел

`summary.csv` (период 30 дней, 2026-11-01 → 2026-12-01):

```text
total=396  delivered=308  failed=22  unknown=56  manual_review=10
delivery_rate=0.7778  p95_latency_seconds=175.0  open_incidents=2
estimated_at_risk_rub=162800.0  cpl_rub=1850.0
by_status: DELIVERED=308  FAILED=22  UNKNOWN=56  MANUAL_REVIEW=10
```

Проверки формул:

- `delivered / total = 308 / 396 = 0.7778` — совпадает с `delivery_rate`;
- `failed + unknown + manual_review = 22 + 56 + 10 = 88`, а `396 − 308 = 88` —
  все недоставленные заявки учтены;
- `sum(daily_series.total)` за 30 дней = 396, `sum(delivered) = 308`,
  `sum(problem) = 88` — серия сходится со сводкой;
- `sources`: 198 + 198 = 396, 154 + 154 = 308, 44 + 44 = 88 — разрез сходится;
- `leads.csv` — 400 строк: экспорт ограничен 2000, в периоде 400 заявок,
  из них 396 попали в 30-дневное окно аналитики (4 — за его границей).

Это те же числа, что отдают UI `/app/analytics` и API, поэтому загруженный в
DataLens датасет даёт идентичные KPI.

## 5. Повторный снимок и ручное обновление 2026-12-02

Повторный прогон того же скрипта: `20261202T083204Z`, период
2026-11-02 → 2026-12-02.

```text
snapshot: datalens-snapshot/20261202T083204Z
  summary.csv: 19 rows
  daily_series.csv: 30 rows
  errors.csv: 5 rows
  sources.csv: 2 rows
  quality.csv: 8 rows
  leads.csv: 396 rows
  skipped security: HTTP 403
```

```text
total=394  delivered=306  failed=22  unknown=56  manual_review=10
delivery_rate=0.7766497461928934 (77,7%)
sources: 197 + 197 = 394; delivered 153 + 153 = 306; problem 44 + 44 = 88
```

SHA-256 снимка:

```text
summary.csv       4e8f6812dc64bb4fd846b0cbb7403025c2e61d963c7c000cfaebbf27f23a7516
daily_series.csv  0b9ddbf778bd5dd7ab14e2be7175102dbe56907b0d33de4782e6f539e900f355
errors.csv        10631071ff8d7767e08dead06ec4d6d667aaf392e7f866aa8399e7784809f521
sources.csv       2fb79c90d2402e90c3513a50a6d90a6741d4e0e55ad8d5315921803a1cf955ca
leads.csv         5ca612c562d5c642a1bd9afe0837ab033c0d2d1387741d4231d185a2dcc5a7a4
```

Пять файлов заменены в подключении `9pf4vqznpqv0s` через меню **Заменить**
(не через «Загрузить файлы»: добавление одноимённого файла даёт
`Data source title conflicts with another source`). После **Сохранить
изменения** дашборд показал 02.11.2026 → 02.12.2026, 394 лида, 306
доставленных, 77,7%; KPI-текст обновлён вручную и дашборд сохранён.
Скриншот — [`datalens-dashboard-2026-12-02.png`](datalens-dashboard-2026-12-02.png).

### Снимок с `security.csv` — `20261202T085607Z`

Скрипт запущен с отдельной ролью `security` (`--security-login security`,
пароль через `LEADGUARD_SECURITY_PASSWORD`). Результат:

```text
snapshot: datalens-snapshot/20261202T085607Z
  summary.csv: 19 rows
  daily_series.csv: 30 rows
  errors.csv: 5 rows
  sources.csv: 2 rows
  quality.csv: 8 rows
  leads.csv: 396 rows
  security.csv: 10 rows
  skipped: (пусто)
```

`manifest.json` фиксирует `security_login: security`. `security.csv` содержит
`metric,value` со строками вида `actions.leads.exported.success=4`,
`actions.auth.login.success=2`, `denied_or_error=1` — только имена действий и
результатов, без ПДн. Файл добавлен в подключение шестым; по нему создан
датасет `LeadGuard security` (`4kdl1rgu15yun`) и чарт «LeadGuard —
безопасность» (`iyrzmhcvsygy1`). Скриншот —
[`datalens-security-2026-12-02.png`](datalens-security-2026-12-02.png).

## 6. Что сделано и что осталось

| Пункт | Статус | Комментарий |
|---|---|---|
| CSV-снимок | **DONE** | `20261201T205254Z`, `20261202T083204Z` и `20261202T085607Z` (с `security.csv`), манифесты с числом строк и SHA-256 |
| Датасеты/чарты/дашборд DataLens | **DONE** | 5 датасетов, 4 чарта, дашборд — см. [`datalens-workbook.md`](datalens-workbook.md) |
| Живое подключение DataLens к PostgreSQL | **BLOCKED** | БД слушает loopback; публикация порта нарушает закрытый контур; managed PostgreSQL не в бюджете |
| `security.csv` для роли `owner` | **N/A** | У `owner` нет `audit.read` by design; блок снимается ролью `security` через `--security-login`, `skipped` пуст |
| Автоматическое/плановое обновление | **NOT RUN** | Yandex Query отключён; обновление — ручная перезагрузка CSV, расписания нет |

**Итог:** F09 — **DONE (с ограничением)**: BI-формулы, API/UI, CSV-снимок и
дашборд DataLens собраны и сверены; живое обновление заменено ручной
перезагрузкой снимка.