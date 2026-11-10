"""Separate ordered hosts and speakers, legacy migration and private photo management.

No alteration of existing Event speaker/speaker_role columns is required.
"""
from . import storage
import io, os, json, re, html
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request, UploadFile, File
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from .core import ROOT, DB, new_id, audit
from .models import Event, EventPerson, EventPeopleMigration, SiteContent
from .public import event_or_404
from .admin import event_access

router = APIRouter(tags=['event-people'])
PHOTO_DIR = ROOT / 'data' / 'people_private'
MAX_PHOTO_BYTES = 5 * 1024 * 1024

def ordered(s, event, kind):
    return s.scalars(select(EventPerson).where(EventPerson.event_id == event.id, EventPerson.kind == kind).order_by(EventPerson.position, EventPerson.id)).all()

def serialize(p, slug, public=False):
    return {
        'id':p.id, 'name':p.name, 'designation':p.designation,
        'organisation':p.organisation, 'bio':p.bio, 'position':p.position,
        'photo_url':f'/api/events/{slug}/people/{p.id}/photo' if p.photo_path else None,
        'preview_url':f'/api/admin/events/{slug}/people/{p.id}/photo' if p.photo_path and not public else None,
    }

def all_people(s, event, public=False):
    from .relationships import profile_links
    profiles,links=profile_links(s,event)
    def entry(p):
        result=serialize(p,event.slug,public)
        link=links.get(p.id,{})
        match=profiles.get(link.get('profile_id'))
        matches=([match] if match and event.slug in match[1].get('events',[]) else []) if link else [(r,d) for r,d in profiles.values() if event.slug in d.get('events',[]) and d.get('name','').casefold()==p.name.casefold()]
        if len(matches)==1:
            r,d=matches[0];result.update(name=d['name'],designation=d.get('position') or p.designation,profile_url='/people/'+r.slug)
            if d.get('image'):result['photo_url']='/community-media/'+r.id+'/'+d['image']
            if d.get('bio'):result['bio']=html.unescape(re.sub('<[^>]*>','',d['bio'].removeprefix('ICRICH1:')))
        return result
    return {kind+'s':[entry(p) for p in ordered(s,event,kind)] for kind in ('host','speaker')}


def sync_people(s, event, data, actor_id):
    """Replace only collections explicitly present; do not touch existing media."""
    for kind in ('host', 'speaker'):
        key=kind+'s'
        if data.get(key) is None: continue
        items=data[key]
        if len(items)>100: raise HTTPException(400,'Maximum 100 entries per group')
        existing={p.id:p for p in ordered(s,event,kind)}
        seen=set()
        for idx,item in enumerate(items):
            item=dict(item)
            pid=item.pop('id',None)
            if not (item.get('name') or '').strip(): raise HTTPException(400, 'Every host and speaker needs a name')
            if pid:
                if pid not in existing or pid in seen: raise HTTPException(400,'Invalid or duplicated '+kind+' identifier')
                p=existing[pid]
                if (item.get('name') or '').strip().casefold()!=p.name.casefold():
                    link=s.scalar(select(SiteContent).where(SiteContent.kind=='event_profile_link',SiteContent.slug==pid,SiteContent.status=='published'))
                    if link:
                        linked=s.get(SiteContent,json.loads(link.draft_json).get('profile_id'))
                        canonical=json.loads(linked.published_json).get('name','') if linked else ''
                        if (item.get('name') or '').strip().casefold()!=canonical.casefold():
                            link.status='archived';audit(s,actor_id,'event.profile_link_removed',pid,{})
            else:
                pid=new_id()
                p=EventPerson(id=pid,event_id=event.id,kind=kind)
                s.add(p)
            seen.add(pid)
            p.position=idx
            for field in ('name','designation','organisation','bio'):
                setattr(p,field,(item.get(field) or '').strip())
        for old_id,p in existing.items():
            if old_id not in seen: s.delete(p)
    audit(s,actor_id,'event.people.updated',event.slug,{'hosts':len(data.get('hosts') or []),'speakers':len(data.get('speakers') or [])})

def migrate_legacy_people():
    """Idempotent additive migration. A marker prevents deleted entries from returning."""
    with DB() as s:
        events=s.scalars(select(Event)).all()
        for e in events:
            if s.get(EventPeopleMigration,e.id): continue
            # If code was introduced after an earlier manual insertion, preserve those entries.
            has_people=s.scalar(select(EventPerson.id).where(EventPerson.event_id==e.id).limit(1))
            if not has_people:
                if 'domaiyn labs' in (e.title or '').casefold():
                    entries=[('host','The Innovation Circuit','', 'University of York Mumbai'),
                             ('speaker','Parth Varshney','Founder & CEO','DomAiyn Labs'),
                             ('speaker','Pragat Pagariya','Co-Founder & CTO','DomAiyn Labs')]
                    for kind in ('host','speaker'):
                        index=0
                        for item in entries:
                            if item[0]!=kind:continue
                            s.add(EventPerson(id=new_id(),event_id=e.id,kind=kind,position=index,name=item[1],designation=item[2],organisation=item[3]));index+=1
                elif (e.speaker or '').strip():
                    # Preserve original combined text verbatim: never guess at speaker splitting.
                    s.add(EventPerson(id=new_id(),event_id=e.id,kind='speaker',position=0,
                                      name=e.speaker.strip(),designation=(e.speaker_role or '').strip(),organisation=''))
            s.add(EventPeopleMigration(event_id=e.id))
        s.commit()

@router.post('/api/admin/events/{slug}/people/{person_id}/photo')
def upload_photo(slug:str,person_id:str,req:Request,file:UploadFile=File(...)):
    with DB() as s:
        event=event_or_404(s,slug,False)
        actor=event_access(req,s,event,'events.edit')
        p=s.get(EventPerson,person_id)
        if not p or p.event_id!=event.id:raise HTTPException(404,'Host or speaker not found')
        if event.status=='deleted':raise HTTPException(409,'Restore event before editing people')
        raw=file.file.read(MAX_PHOTO_BYTES+1)
        file.file.close()
        if len(raw)>MAX_PHOTO_BYTES:raise HTTPException(413,'Photo exceeds 5 MB')
        try:
            with Image.open(io.BytesIO(raw)) as source:
                if source.format not in ('JPEG','PNG','WEBP'):raise HTTPException(415,'Only JPG, PNG or WebP images are supported')
                if source.width<60 or source.height<60 or source.width*source.height>18_000_000:raise HTTPException(400,'Invalid photo resolution')
                source.load()
                img=ImageOps.exif_transpose(source).convert('RGB')
                img.thumbnail((1000,1000),Image.Resampling.LANCZOS)
                b=io.BytesIO();img.save(b,'JPEG',quality=86,optimize=True)
        except HTTPException: raise
        except (UnidentifiedImageError,ValueError,OSError,Image.DecompressionBombError):raise HTTPException(415,'Invalid image upload')
        directory=PHOTO_DIR / event.id
        directory.mkdir(parents=True,exist_ok=True)
        path=directory / (new_id()+'.jpg')
        temp=directory / (p.id+'.tmp')
        try:
            temp.write_bytes(b.getvalue());temp.replace(path)
            storage.persist(path)
            p.photo_path=str(path)
            audit(s,actor.id,'event.person.photo',p.id,{'event':event.slug,'kind':p.kind})
            s.commit()
        finally:
            temp.unlink(missing_ok=True)
        return serialize(p,event.slug)

@router.get('/api/admin/events/{slug}/people/{person_id}/photo')
def admin_photo(slug:str,person_id:str,req:Request):
    with DB() as s:
        event=event_or_404(s,slug,False)
        event_access(req,s,event,'events.edit')
        p=s.get(EventPerson,person_id)
        if not p or p.event_id!=event.id or not p.photo_path or not storage.exists(p.photo_path):raise HTTPException(404,'Photo unavailable')
        return FileResponse(storage.local_path(p.photo_path),media_type='image/jpeg',headers={'Cache-Control':'private, no-store'})

@router.get('/api/events/{slug}/people/{person_id}/photo')
def public_photo(slug:str,person_id:str):
    with DB() as s:
        event=event_or_404(s,slug,False)
        if event.visibility=='private' or not (event.status=='published' or (event.status=='archived' and event.published_at)):
            raise HTTPException(404,'Photo unavailable')
        p=s.get(EventPerson,person_id)
        if not p or p.event_id!=event.id or not p.photo_path or not storage.exists(p.photo_path):raise HTTPException(404,'Photo unavailable')
        return FileResponse(storage.local_path(p.photo_path),media_type='image/jpeg',headers={'Cache-Control':'public, max-age=120'})
