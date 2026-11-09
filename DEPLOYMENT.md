# Innovation Circuit — free cloud deployment

Prepared stack: GitHub → Render Free (FastAPI website and admin), Neon Free (PostgreSQL), Cloudinary Free (uploads and private certificate files), Resend (HTTPS email).

This package is prepared and locally tested; it is not yet deployed. Real provider connections, PostgreSQL migration, email delivery, DNS and cloud account limits must be verified using your accounts. No original secrets, database, backups or private uploaded files are included.

## 1. Prepare accounts

Use https://github.com/new to create a **private** repository named `innovation-circuit`. Do not initialise it with a README if using the Git commands below.
Create a Neon project at https://console.neon.tech and select a region close to the Render service. Use a new empty database for the first import. Copy the pooled connection string, keeping `sslmode=require` (and any provided channel-binding parameter).
Create a Cloudinary account at https://cloudinary.com/users/register_free. Copy its `CLOUDINARY_URL` into private configuration. Do not enable unsigned uploads. These integrations use signed, authenticated raw assets, including images, so drafts and private files remain behind the app's access checks. If PDF delivery is blocked, inspect Cloudinary's security settings for PDF delivery; keep authenticated delivery enabled.
Keep your existing Resend account and verified sender domain. Use an API key with sending access. `SMTP_FROM` must be an address on a domain verified in Resend; the university contact address should be used as Reply-To unless that university domain is verified by its owner.

Never paste connection strings, API keys or secrets into a GitHub issue, chat or public file.

## 2. Prepare locally in a separate folder

Unzip this package into Downloads. Keep your original Desktop project intact.

```bash
cd ~/Downloads/Innovation_Circuit_Cloud_Deployment
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock.txt
cp .env.example .env
```

Use Python 3.12. Edit the NEW folder's `.env` privately. Enter the Neon URL, Cloudinary URL and Resend key. Set `APP_SECRET` to the **same value as your original project** if migrating data: signed invitations and tickets depend on it. Do not rotate it casually. Set `JOB_SECRET` to a separate random secret. To generate a new secret locally:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
```

Keep `APP_ENV=development` locally. For a fresh installation only, a new APP_SECRET is appropriate. Do not overwrite the original project's .env.

## 3. Preserve existing accounts and events

The default plan is to keep your current data. Stop the old website and worker before the final copy, and keep a private backup of the original folder. Do this **before starting the Render app** against the target database.

First inspect counts without importing:

```bash
python3 scripts/migrate_to_neon.py --source ~/Desktop/Innovation_Circuit_Connected_Website
```

Then apply only after the dry run succeeds:

```bash
python3 scripts/migrate_to_neon.py --source ~/Desktop/Innovation_Circuit_Connected_Website --apply
```

The script takes a consistent SQLite snapshot, refuses unknown schema and non-empty destinations, checks referenced files, uploads assets privately to Cloudinary, imports tables in dependency order in a database transaction, and verifies row counts. Original files remain unchanged. Uploads may remain in Cloudinary if the database transaction subsequently fails; rerunning with the same folder overwrites the same asset keys rather than duplicating them. It does not remove any cloud files.

It expires previous login sessions, OTP challenges, proofs and payment sessions; users log in again. Old pending/failed/sending emails are moved to `review` and will NOT be resent automatically. Review those entries in Neon's SQL editor before any deliberate requeue. New emails are processed normally. Start the cloud app after migration and log in using your existing administrator password and authenticator.

For a deliberately fresh database, skip migration and run `python3 -m app.cli bootstrap` locally against Neon. It prompts privately for your admin account and prints the authenticator enrolment URI once. Do not publish it. Do not bootstrap before a migration: the importer requires an empty target.

## 4. Push the cleaned package to GitHub

Only use the new package folder, never the original project ZIP. After setting the real repository URL:

```bash
git init
git branch -M main
git add .
git status --short
```

Check that `.env`, `data/`, `.venv/`, `static/media/`, databases and backups are absent from the staged list. The supplied .gitignore excludes these. Then:

```bash
git commit -m "Prepare Innovation Circuit for Render, Neon, Cloudinary and Resend"
git remote add origin https://github.com/armaanwatts/innovation-circuit.git
git push -u origin main
```

GitHub Desktop is also suitable for publishing this folder as a private repository. Do not use drag-and-drop if it omits the hidden `.github` workflow folder. Never force-push over an existing repository.

## 5. Create Render Free web service

At https://dashboard.render.com choose New → Web Service, connect the repository, and choose the **Free instance**. The included `render.yaml` is an alternative Blueprint configuration; manual creation is fine.

| Setting | Value |
|---|---|
| Runtime | Python |
| Branch | main |
| Root directory | leave blank |
| Build command | `pip install -r requirements.lock.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers` |
| Health check | `/api/health` |
| Python version env | `PYTHON_VERSION=3.12.8` |

Set these environment variables in Render's private dashboard:

| Variable | Value |
|---|---|
| APP_ENV | `production` |
| DATABASE_URL | Neon pooled PostgreSQL connection string with TLS |
| APP_SECRET | Same value used for the migrated data |
| JOB_SECRET | Your separately generated random secret, at least 32 characters |
| EMAIL_BACKEND | `resend` |
| RESEND_API_KEY | Resend sending key |
| SMTP_FROM | Sender address on your verified domain |
| SMTP_FROM_NAME | `Innovation Circuit` |
| SMTP_REPLY_TO | `innovation.circuit@mumbai.york.ac.uk` |
| STORAGE_BACKEND | `cloudinary` |
| CLOUDINARY_URL | Cloudinary credential URL |
| CLOUDINARY_FOLDER | `innovation-circuit` (must match migration configuration) |
| COOKIE_SECURE | `true` |
| AUTO_DRAIN_OUTBOX | `true` |
| PUBLIC_BASE_URL | Omit initially; app uses Render's supplied `RENDER_EXTERNAL_URL` |

No separate paid worker or Render database is needed. Do not run `worker.sh` on your Mac against Neon while the app is running. The app refuses production startup with SQLite or missing cloud configuration.

After a custom domain is configured and HTTPS works, set PUBLIC_BASE_URL to its complete HTTPS URL and redeploy. Keep the provider URL during initial testing. Custom domain ownership and DNS have not been changed by this package.

## 6. Enable scheduled retries and reminders

Immediate OTPs go through Resend during the request. Successful API mutations trigger a bounded email-queue run after returning the response. For reminders, idle periods and retries, the supplied GitHub Action invokes the authenticated queue endpoint at minute 17 each hour.

In GitHub repository Settings → Secrets and variables → Actions, add:

- `SITE_URL`: complete HTTPS Render/custom-domain URL, no trailing path.
- `JOB_SECRET`: exactly the same secret as Render.

Enable Actions and run **Process email queue → Run workflow** once to verify. The workflow must be on the default branch. It sends only an authenticated POST to your own endpoint; no database/provider keys are stored in GitHub. It logs only processed/failed counts. Queue jobs are bounded to 10 messages and roughly 25–35 seconds per run and use a PostgreSQL transaction lock to prevent overlapping workers. Resend idempotency keys protect retries within its 24-hour window. Very old uncertain sends are held for review rather than automatically repeated.

GitHub schedules can be delayed and consume included Actions minutes. An hourly job was chosen instead of frequent polling. Reminders can be late by an hour or more; this is not a precise-time delivery service. Large bulk invitation/certificate batches may take multiple runs. For a launch deadline, inspect the outbox and run the workflow manually as needed, within Resend limits.

## 7. Verify before sharing the URL

- `/` and `/events` load; `/api/health` returns OK.
- Log in at `/admin` using your existing password and authenticator (or new bootstrap account).
- Verify migrated event counts and staff roles.
- Upload and publish a test image, restart/redeploy Render, then confirm the image remains accessible.
- Confirm a draft/private image is unavailable without permission.
- Register a test attendee you control; verify the OTP, QR ticket and confirmation email.
- Check that the email uses Aurora styling and its inline GIF logo.
- Check in the test attendee and generate, approve and download a certificate.
- Redeploy and confirm certificate downloads still work; revoked certificates must remain inaccessible.
- Run the GitHub email workflow; check its status and Resend delivery logs.
- Check the first request after the app sleeps, including iPhone HTTPS camera access.

Local automated validation: existing event, invitation, permission, check-in, media and certificate tests plus new email/storage/queue tests. Tests are also run with mocked Cloudinary and an erased local file after every upload to simulate restarts. Foreign keys are enabled in the SQLite tests. Live Neon/PostgreSQL, Cloudinary and Resend calls remain to be verified; mocked tests do not prove account configuration or deliverability.

## Free-tier limits and maintenance

Render Free sleeps after 15 idle minutes and can take about a minute to wake. Its local filesystem is disposable. Render does not recommend free instances for production-critical workloads. This configuration avoids treating local disk as durable, but it cannot guarantee uptime for event-day admissions.

Watch Neon storage/compute, Cloudinary storage/bandwidth, GitHub Actions minutes and Resend daily/monthly email quotas. Existing Resend account limits apply; OTP requests and invitations share the allowance. Back up Neon data and retain your private original project. Cloudinary is not a substitute for independent backups. The free setup has no automated off-site backup provisioned.

All mutable images and PDFs are uploaded as authenticated raw Cloudinary assets. The app proxies authorised reads and caches immutable filenames temporarily; this preserves access rules but consumes Render and Cloudinary bandwidth. Keep storage prefixes consistent. Deleted/replaced content may need deliberate retention cleanup later.

Official references:
- https://render.com/docs/free
- https://render.com/docs/deploy-fastapi
- https://neon.com/docs/connect/connect-from-any-app
- https://cloudinary.com/documentation/control_access_to_media
- https://resend.com/docs/api-reference/emails/send-email
- https://resend.com/changelog/embed-images-using-cid
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
