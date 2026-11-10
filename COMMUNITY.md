# Profiles and galleries

After deploying, refresh `/admin` and open **Profiles & gallery**. This update reuses `site_content`; no database migration or data reset is needed.

## People

A website manager creates a draft with a permanent page address, name, role, biography, degree, division, skills, projects, achievements and optional public contact links. Upload a portrait and optionally link public events. A profile does not require a login account.

Managers can assign an existing staff account as owner and select additional designated editors. Those accounts can edit only their assigned profiles, including portraits, without receiving account-management privileges. The existing permissions editor also supports `profiles.edit` at society or division scope. A publisher needs `content.publish` at the applicable scope. Owners and editors cannot grant themselves publishing rights or change assignments.

Confirm publication consent and publish the saved draft. Public pages are `/people` and `/people/<slug>`. Draft edits do not replace the published version until approved. Homepage leadership/faculty cards link to a published profile with the same full name. A separate homepage highlights section displays entries explicitly marked **Feature on homepage**.

The optional public email is intentionally separate from the staff login email. Blank contact fields are omitted. No roles, editor assignments, password information or login email are exposed by the public profile API.

## Gallery

Upload up to 30 JPEG, PNG or WebP files per batch, maximum 6 MB and 16 megapixels per image. Choose website-only or an event. Uploads run sequentially with individual previews, status, retry and draft removal. Images are re-encoded to WebP with orientation corrected and metadata removed.

Each image is a draft. Open it to add a title, caption, alternative text, display order and publication consent. Publish each approved image. A website manager can mark it for the homepage. Event-specific photos are visible at `/gallery?event=<event-slug>` and linked from event details. Photos for private, unlisted or unpublished events are not publicly exposed, even if their gallery records were published.

Use `gallery.edit` with society scope for all galleries or event scope (event slug as the scope ID) for one event. `content.publish` separately controls publication. Managers may move photos between events. **Unpublish** removes an entry from public pages and blocks its media route; it retains the record for editorial history. Draft images also require authorized staff access. Public images use no-store responses so application caches do not retain them after withdrawal; copies already downloaded cannot be recalled.

## Storage and limits

Production requires the existing Cloudinary configuration. The app uses authenticated Cloudinary storage and checks publication/permissions before serving each image. Render disk is a cache. Old image versions remain in storage to preserve a published version while its replacement is being edited; automatic unused-asset cleanup is not included.

Display order controls public ordering. Batch publishing, drag-to-reorder, and user-managed email changes are not included. Existing profile information is not automatically published or invented; create approved profiles through the dashboard.
