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

## 5. Что сделано и что осталось

| Пункт | Статус | Комментарий |
|---|---|---|
| CSV-снимок | **DONE** | `20261201T205254Z`, манифест с числом строк и SHA-256 |
| Датасеты/чарты/дашборд DataLens | **DONE** | см. [`datalens-workbook.md`](datalens-workbook.md) |
| Живое подключение DataLens к PostgreSQL | **BLOCKED** | БД слушает loopback; публикация порта нарушает закрытый контур; managed PostgreSQL не в бюджете |
| `security.csv` для роли `owner` | **PARTIAL** | Нужен `audit.read`; скрипт честно пропускает блок и пишет причину в манифест |
| Автоматическое/плановое обновление | **NOT RUN** | Yandex Query отключён; обновление — ручная перезагрузка CSV, расписания нет |

**Итог:** F09 — **DONE (с ограничением)**: BI-формулы, API/UI, CSV-снимок и
дашборд DataLens собраны и сверены; живое обновление заменено ручной
перезагрузкой снимка.