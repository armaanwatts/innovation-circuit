# Innovation Circuit — Cloud deployment

FastAPI website and admin dashboard, prepared for Render Free, Neon PostgreSQL, Cloudinary and Resend. GitHub stores source and runs hourly queue retries/reminders.

Start with **[DEPLOYMENT.md](DEPLOYMENT.md)**. This is a clean replacement source package for deployment, not an installer patch. Extract into a separate folder. Your original local app and database remain unchanged.

## Included changes
- Resend HTTPS email transport with the Aurora templates and inline animated GIF.
- Cloudinary authenticated storage for CMS images, event galleries, host/speaker photos, certificate templates and issued PDFs.
- Bounded email queue with PostgreSQL locking, retry handling and provider idempotency keys.
- Authenticated scheduled-job endpoint and hourly GitHub Actions workflow.
- Production configuration checks, Render configuration and locked dependencies.
- Dry-run-first migration of the original SQLite database and uploaded assets into empty cloud storage/database targets. Old unsent emails held for review.
- Fixes for role assignment, explicit parent-before-child database inserts and certificate download links.

## Local validation

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt
.venv/bin/python -m pytest -q
IC_TEST_CLOUD_STORAGE=1 .venv/bin/python -m pytest -q
```

Cloud tests mock external providers. No real email is sent by the tests. Provider accounts, migration, DNS and a live deployment still require setup and validation.
