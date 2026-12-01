# Independent database check function

This Cloud Function runs outside the application VM and records a `checks` row
with `check_type = database_external`. It proves that a VM failure does not hide
database availability.

Deployment is **not** performed automatically and creates a paid resource.
Obtain explicit approval first, then configure:

- runtime: Python 3.12
- entrypoint: `handler.handler`
- memory: 128 MB, timeout: 15 s
- environment: `DATABASE_URL` from Lockbox (least-privilege role)
- trigger: timer every 5 minutes
- service account: only the rights required by the trigger and secret access

The SQL role must be allowed to `SELECT 1` and `INSERT INTO checks` only. Do not
reuse the application or migration role.

Local syntax check:

```bash
python -m py_compile functions/db_check/handler.py
```
