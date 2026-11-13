"""Event media uploads, organiser moderation and approved public galleries.

Private originals are re-encoded to standard JPEG in data/media_private; no arbitrary
user-supplied bytes are directly served. Backend enforces event-scoped privileges.
"""
from __future__ import annotations
from . import storage
import io, os, secrets
from pathlib import Path
from datetime import datetime
from fastapi import APIRouter, Request, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select, func
from .core import DB, ROOT, utc, new_id, audit, is_superadmin
from .models import Event, EventMedia
from .public import event_or_404
from .admin import event_access

router = APIRouter(tags=['event-media'])
FILES = ROOT / 'data' / 'media_private'
MAX_UPLOAD = 8 * 1024 * 1024
MAX_IMAGES_PER_EVENT = 160


def serialize(m: EventMedia, slug: str):
    return {
        'id': m.id, 'kind': m.kind, 'caption': m.caption, 'alt_text': m.alt_text,
        'status': m.status, 'uploaded_at': m.created_at.isoformat() if m.created_at else None,
        'approved_at': m.published_at.isoformat() if m.published_at else None,
        'preview_url': f'/api/admin/events/{slug}/media/{m.id}/file',
        'public_url': f'/api/events/{slug}/media/{m.id}' if m.status == 'published' else None,
    }


def ensure_active(event):
    if event.status == 'deleted':
        raise HTTPException(409, 'Restore this event before editing its gallery')


def can_view_media(req, s, e):
    for cap in ('events.edit', 'events.publish'):
        try:
            return event_access(req, s, e, cap)
        except HTTPException as ex:
            if ex.status_code not in (403,): raise
    raise HTTPException(403, 'Not authorised to view this event media')


@router.get('/api/admin/events/{slug}/media')
def admin_list(slug: str, req: Request):
    with DB() as s:
        e = event_or_404(s, slug, False)
        can_view_media(req, s, e)
        rows = s.scalars(select(EventMedia).where(EventMedia.event_id == e.id,
                                EventMedia.status != 'deleted').order_by(EventMedia.created_at.desc())).all()
        return {'event': e.title, 'status': e.status, 'items': [serialize(m, slug) for m in rows]}


@router.post('/api/admin/events/{slug}/media')
def upload_media(slug: str, req: Request, file: UploadFile = File(...),
                       kind: str = Form('gallery'), caption: str = Form(''),
                       alt_text: str = Form(''), consent_confirmed: bool = Form(False)):
    if kind not in ('cover', 'gallery'):
        raise HTTPException(400, 'Select cover image or gallery photo')
    with DB() as s:
        e = event_or_404(s, slug, False)
        ensure_active(e)
        actor = event_access(req, s, e, 'events.edit')
        if not consent_confirmed and not is_superadmin(s, actor.id):
            raise HTTPException(400, 'Confirm you have publication rights and necessary photo consent')
    if len(caption) > 300 or len(alt_text) > 300:
        raise HTTPException(400, 'Caption and description must each be under 300 characters')
    raw = file.file.read(MAX_UPLOAD + 1)
    file.file.close()
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, 'Maximum photo size is 8 MB')
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in ('JPEG', 'PNG', 'WEBP'):
                raise HTTPException(415, 'Only JPG, PNG and WebP photos are supported')
            if source.width < 120 or source.height < 120 or source.width * source.height > 24_000_000:
                raise HTTPException(400, 'Photo resolution is too small or too large')
            source.load()
            im = ImageOps.exif_transpose(source).convert('RGB')
            im.thumbnail((2600, 2600), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            im.save(buffer, format='JPEG', quality=86, optimize=True)
            content = buffer.getvalue()
    except HTTPException: raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(415, 'This file is not a valid supported photo')
    with DB() as s:
        e = event_or_404(s, slug, False)
        ensure_active(e)
        actor = event_access(req, s, e, 'events.edit')
        automatic_approval = is_superadmin(s, actor.id)
        if not consent_confirmed and not automatic_approval:
            raise HTTPException(400, 'Confirm you have publication rights and necessary photo consent')
        total = s.scalar(select(func.count(EventMedia.id)).where(EventMedia.event_id == e.id,
                        EventMedia.status != 'deleted')) or 0
        if total >= MAX_IMAGES_PER_EVENT:
            raise HTTPException(409, 'Gallery limit reached; remove unused photos first')
        media_id = new_id()
        directory = FILES / e.id
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (media_id + '.jpg')
        try:
            with path.open('xb') as out:
                out.write(content)
            storage.persist(path)
            record = EventMedia(id=media_id, event_id=e.id, kind=kind,
                                caption=caption.strip(), alt_text=alt_text.strip(),
                                file_path=str(path), status='draft', uploaded_by=actor.id,
                                consent_confirmed=True)
            s.add(record)
            audit(s, actor.id, 'event_media.uploaded', media_id, {'event': slug, 'kind': kind, 'approval': 'superadmin_upload_action' if automatic_approval else 'confirmed'})
            s.commit()
        except Exception:
            storage.remove(path)
            raise
        return serialize(record, slug)


def get_media(s, slug, media_id):
    e = event_or_404(s, slug, False)
    media = s.get(EventMedia, media_id)
    if not media or media.event_id != e.id or media.status == 'deleted':
        raise HTTPException(404, 'Photo not found')
    return e, media


@router.get('/api/admin/events/{slug}/media/{media_id}/file')
def admin_media_file(slug: str, media_id: str, req: Request):
    with DB() as s:
        e, m = get_media(s, slug, media_id)
        can_view_media(req, s, e)
        if not storage.exists(m.file_path): raise HTTPException(404, 'Photo file unavailable')
        return FileResponse(storage.local_path(m.file_path), media_type='image/jpeg', headers={'Cache-Control': 'private, no-store'})


@router.post('/api/admin/events/{slug}/media/{media_id}/publish')
def publish_media(slug: str, media_id: str, req: Request):
    with DB() as s:
        e, m = get_media(s, slug, media_id)
        ensure_active(e)
        actor = event_access(req, s, e, 'events.publish')
        if is_superadmin(s, actor.id):
            m.consent_confirmed = True
            audit(s, actor.id, 'content.superadmin_approval', m.id, {'approval': 'explicit_publish_action', 'field': 'consent_confirmed'})
        if not m.consent_confirmed: raise HTTPException(409, 'Publication consent missing')
        if m.kind == 'cover':
            others = s.scalars(select(EventMedia).where(EventMedia.event_id == e.id,
                                   EventMedia.kind == 'cover', EventMedia.status == 'published',
                                   EventMedia.id != media_id)).all()
            for item in others: item.status = 'hidden'
        m.status = 'published'
        m.published_at = utc()
        audit(s, actor.id, 'event_media.published', m.id, {'event': slug, 'kind': m.kind})
        s.commit()
        return serialize(m, slug)


@router.post('/api/admin/events/{slug}/media/{media_id}/hide')
def hide_media(slug: str, media_id: str, req: Request):
    with DB() as s:
        e, m = get_media(s, slug, media_id)
        actor = event_access(req, s, e, 'events.publish')
        m.status = 'hidden'
        audit(s, actor.id, 'event_media.hidden', m.id, {'event': slug})
        s.commit()
        return serialize(m, slug)


@router.delete('/api/admin/events/{slug}/media/{media_id}')
def delete_unpublished(slug: str, media_id: str, req: Request):
    with DB() as s:
        e, m = get_media(s, slug, media_id)
        actor = event_access(req, s, e, 'events.edit')
        if m.status == 'published' or m.published_at is not None:
            raise HTTPException(409, 'This photo was published. Unpublish it instead to preserve moderation history.')
        path = Path(m.file_path)
        m.status = 'deleted'
        audit(s, actor.id, 'event_media.deleted_draft', m.id, {'event': slug})
        s.commit()
        storage.remove(path)
        return {'ok': True}


@router.get('/api/events/{slug}/media/{media_id}')
def public_media_file(slug: str, media_id: str):
    with DB() as s:
        e, m = get_media(s, slug, media_id)
        if e.status not in ('published', 'archived') or not e.published_at or e.visibility == 'private' or m.status != 'published':
            raise HTTPException(404, 'Photo not available')
        if not storage.exists(m.file_path): raise HTTPException(404, 'Photo file unavailable')
        return FileResponse(storage.local_path(m.file_path), media_type='image/jpeg', headers={'Cache-Control': 'public, max-age=300', 'X-Content-Type-Options':'nosniff'})

from pydantic import BaseModel, Field
class CaptionChange(BaseModel):
    caption: str = Field(default='', max_length=300)
    alt_text: str = Field(default='', max_length=300)

@router.put('/api/admin/events/{slug}/media/{media_id}')
def update_photo(slug: str, media_id: str, p: CaptionChange, req: Request):
    with DB() as s:
        e, m = get_media(s, slug, media_id)
        actor = event_access(req, s, e, 'events.publish' if m.status=='published' else 'events.edit')
        m.caption = p.caption.strip()
        m.alt_text = p.alt_text.strip()
        audit(s, actor.id, 'event_media.caption_updated', m.id, {'event': slug})
        s.commit()
        return serialize(m, slug)
