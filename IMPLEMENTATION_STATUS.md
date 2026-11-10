# Website and dashboard update — implementation and acceptance status

This branch extends the existing FastAPI/SQLAlchemy app. It does not reset data, alter existing role assignments, or replace authentication. Production schema changes are not required: new content uses the existing `site_content` store. Keep a database backup before any release.

## Implemented in this branch

- Public people directory and individual profiles; separate public information and staff accounts; owner/designated editor access; society/division edit capabilities; publisher checks; draft, publish, unpublish, order, optional contact links and consent.
- Leadership/faculty placement controls, managed carousel feeds, matching-name links to profiles, and homepage people/gallery highlights.
- Website/event photo galleries with sequential batch upload, per-file preview/status/retry/removal, captions, alt text, publication, private draft files, Cloudinary persistence, image conversion and EXIF removal.
- Dedicated project directory/pages, editable details, team-profile links, owners/editors, drafts and publishing; saved-version history and authenticated draft preview.
- Event poster/gallery dashboard connected to existing scoped media APIs, including upload/preview/publish/hide/delete-draft actions. New covers replace the public cover on publication.
- Optional image crop/position tool before upload; image validation remains server-side.
- Reusable video records with multi-page assignments, YouTube/Shorts/Vimeo/Instagram provider parsing, allowlisted direct MP4/WebM URLs, click-to-load responsive players, transcript/caption support, draft preview, publish/unpublish, and staff-only visibility.
- Validated MP4/WebM uploads to authenticated Cloudinary video storage, metadata/duration validation, generated/custom posters, upload progress, byte-range proxy playback and draft deletion. Autoplay is off.
- Shared rich-text toolbar, safe server sanitisation, event-form section navigation/review, duplicate in-flight mutation protection, leave-page warnings, and preservation of form values on API errors.
- Explicit homepage social cards using the existing published Instagram/LinkedIn CMS feed.
- Non-secret email configuration diagnostics, actionable provider error categories, bounded queue retries, explicit admin retry controls, and provider-acceptance wording.
- Staff password recovery using email proof **and** the existing authenticator. OTP consumption is row-locked on PostgreSQL. Recovery failures are logged without codes or credentials.

## Configuration

Existing production variables remain required. New optional settings:

- `VIDEO_MAX_MB=50` (server caps this at 500 MB).
- `VIDEO_MAX_SECONDS=600`.
- `VIDEO_DIRECT_HOSTS=res.cloudinary.com` (comma-separated exact HTTPS host allowlist; URLs are loaded by the browser, not fetched server-side).

Cloudinary must permit authenticated video uploads and eager JPEG thumbnail generation. Video uploads can consume paid-plan quotas. The branch does not change plans or purchase capacity.

## Not yet accepted / remaining work

The following are intentionally not marked complete:

1. **Production email delivery:** no Render/Resend account settings or DNS changes have been made. Actual sending credentials, sender verification, SPF/DKIM/DMARC and inbox/bounce outcomes still require live verification. The provider `sent` queue state means accepted, not delivered. OTP success and reset email delivery need a controlled live test. There is no webhook-backed delivery/bounce ledger yet.
2. **Browser QA:** backend and DOM/API workflow tests are separate from a real browser. The DOM/API test creates, reopens and publishes profiles, projects and embedded videos through the actual dashboard JavaScript and verifies the public API/pages. Desktop/mobile layout, crop canvas, file-selection UX, fullscreen, video decoding, provider playback and keyboard/focus behaviour need browser verification. The local browser endpoint was inaccessible; a Playwright browser download failed.
3. **Production Cloudinary:** mocks verify integration control flow but cannot establish actual account permissions, limits, generated thumbnail transformations or live MP4/WebM playback.
4. **Video delivery optimisation:** progressive byte ranges are implemented. HLS/DASH adaptive streaming, multi-resolution video transcoding and automatic caption generation are not implemented. Other embed providers require explicit parsers; arbitrary embed HTML is rejected.
5. **Full CMS architecture:** general About/division/announcement/story page management, full hero/section visibility controls, automatic Meta API sync, richer social taxonomy/featured controls and comprehensive relationship propagation across existing event speaker records are not complete.
6. **Media architecture:** existing event media and new website galleries retain separate records to preserve compatibility. Full cross-section image reuse/assignments, responsive image derivatives, a unified asset picker and automatic unused-asset cleanup remain to be added. Old uploaded versions are retained for published/draft isolation.
7. **Editorial workflow:** current drafts and publisher approval remain; a formal review inbox, per-field minor/major change rules and comprehensive content history for every legacy CMS kind are not complete. New project/profile histories are view-only. Event forms still require minimum valid event details to save; partial server-side form autosave is not implemented.
8. **Relationships and profiles:** project/team and event links work for published targets; dedicated division pages and automatic bidirectional propagation to all legacy people/event records need further implementation. Full profile active/former status controls and separate placement editor UX need refinement.

## Release validation

Validation completed: 15 backend tests pass; dashboard DOM/API tests pass for profile/project/embedded-video create, save, reopen, publish and public rendering. JavaScript syntax checks pass.

Run `npm install` and `npm run test:dashboard` for the DOM workflow suite (using a Python environment with requirements installed). Run `python -m pytest tests -q`, then repeat with `IC_TEST_CLOUD_STORAGE=1`. Run `node --check` on all CMS JavaScript. Test the real dashboard at desktop and mobile sizes before merging. Confirm profile/gallery/project drafts remain private, scoped users cannot access other records, replacing media preserves the published version until approval, and unpublishing blocks media access.

Use a separate staging database and Cloudinary folder for live tests. Never point destructive test fixtures at production. Existing records should not be re-imported or reset to test a release.
