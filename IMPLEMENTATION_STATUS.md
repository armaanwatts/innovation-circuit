# CMS and media release status

This release extends the existing FastAPI/SQLAlchemy application. Existing accounts, roles, events and published records are retained. New records use the existing `site_content` store; no destructive database migration is required.

## Implemented

- Dedicated people and project directories/pages, ownership and designated editors, scoped editing/publication, optional public contact details, project teams and event links, portraits/logos, galleries, saved-version history and authenticated draft previews.
- Independent people-placement controls, leadership/faculty feeds, homepage featuring, active/former profiles, and an import of genuine existing people into drafts. Approved profile identities can propagate changes to linked event hosts/speakers.
- Website/event galleries with batch upload, per-file status/retry/removal, consent and alternative text, ordering, private draft files, reusable page assignments, WebP conversion, responsive derivatives and optional cropping.
- Dashboard controls for the existing event poster/gallery APIs. Published covers replace the previous cover; unpublishing blocks public access.
- Reusable video library for YouTube/Shorts, Vimeo, Instagram, approved direct URLs and MP4/WebM uploads to authenticated Cloudinary storage. Includes page assignments, previews, generated/custom posters, captions, transcripts, progress, featured ordering, staff visibility and byte-range playback. Third-party players load on user request; autoplay is off.
- Rich-text editing and server sanitisation, content/page/division/story/announcement management, homepage text/visibility settings, manual Instagram/LinkedIn management and preview cards.
- Shared review inbox with feedback, publisher checks and stale-version protection. Event-form progress can be saved privately and resumed. Long forms have navigation/review controls, duplicate-request protection, success handling and discard warnings.
- Email configuration/domain diagnostics, actionable provider errors, bounded outbox retries, admin retry controls, password recovery requiring email proof plus the existing authenticator, and signed Resend delivery/bounce receipts.
- Render reuses an existing Resend SMTP API-key password for HTTPS when appropriate, and defaults to Resend, Cloudinary and automatic outbox draining at startup and after mutations when those settings were omitted. Provider credentials and a verified sender are still required. Explicit configuration overrides are retained.

## Verification

22 backend tests pass, including remote-storage simulation, ownership/privacy, stale publication versions, review, recovery, webhook forgery/replay rejection and stable profile/event links. Dashboard DOM/API tests pass. Real Chromium desktop/mobile workflows pass for profiles, rich text, cropping/upload, batch galleries, projects, embedded-player placement, responsive layout and native video playback. These tests use disposable local databases and fixtures, never production data.

## Live checks and deferred work

- Live inbox delivery, sender verification and Cloudinary upload/playback must be checked against the actual configured provider accounts. Mocked provider tests do not prove production delivery.
- Configure the Resend webhook URL `/api/webhooks/resend` and its signing secret as `RESEND_WEBHOOK_SECRET` to receive delivered/bounced/failed receipts. A provider acceptance record alone is not proof of inbox delivery.
- Configure GitHub Actions `SITE_URL` and `JOB_SECRET` for scheduled mail draining/reminders while Render is asleep. Mutation-triggered draining works while the app is running.
- HLS/DASH adaptive streaming, automatic captions, automatic Meta syncing, complete consolidation of legacy event assets and unused-asset cleanup are deferred. Existing asset APIs are preserved for compatibility.
- Video defaults: 50 MB, 600 seconds, direct hosts restricted to `res.cloudinary.com`. Change `VIDEO_MAX_MB`, `VIDEO_MAX_SECONDS`, and `VIDEO_DIRECT_HOSTS` in hosting settings as needed. Cloudinary quotas still apply.

## Running checks

Install Python requirements, then run `python -m pytest tests -q` and repeat with `IC_TEST_CLOUD_STORAGE=1`. `npm install` enables `npm run test:dashboard`. For real browser checks, set `BROWSER_EXECUTABLE` to a Chrome/Chromium executable and run `npm run test:browser`; FFmpeg enables the native-playback fixture. JavaScript syntax can be checked with `node --check`.

Never point destructive test fixtures at production. The pytest configuration forces a disposable SQLite database and disables real provider credentials. Use a separate database and Cloudinary folder for staging.
