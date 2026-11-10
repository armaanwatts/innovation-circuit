"""Stable links between approved profiles and existing event host/speaker records."""
import json
from sqlalchemy import select
from .models import SiteContent,Event,EventPerson
from .core import new_id,permitted,utc

def sync_profile_event_links(s,profile,data,actor_id):
 events=s.scalars(select(Event).where(Event.slug.in_(data.get('events',[])))).all()
 by_id={e.id:e for e in events}
 links=s.scalars(select(SiteContent).where(SiteContent.kind=='event_profile_link')).all()
 mapped={r.slug:r for r in links}
 for link in links:
  old=json.loads(link.draft_json)
  if old.get('profile_id')==profile.id and old.get('event_id') not in by_id:
   link.status='archived';link.updated_at=utc();link.updated_by=actor_id
 for event in events:
  can_link=permitted(s,actor_id,'content.publish') or any(permitted(s,actor_id,'events.publish',kind,ident) for kind,ident in [('society','*'),('division',event.division),('event',event.slug)])
  for person in s.scalars(select(EventPerson).where(EventPerson.event_id==event.id)).all():
   existing=mapped.get(person.id)
   if existing:
    d=json.loads(existing.draft_json)
    if d.get('profile_id')==profile.id:existing.status='published';existing.updated_at=utc()
    continue
   if not can_link or person.name.casefold()!=data.get('name','').casefold():continue
   link=SiteContent(id=new_id(),kind='event_profile_link',slug=person.id,status='published',draft_json=json.dumps({'profile_id':profile.id,'event_id':event.id}),updated_by=actor_id)
   s.add(link);mapped[person.id]=link

def profile_links(s,event):
 if 'published_profile_links' not in s.info:
  profiles={r.id:(r,json.loads(r.published_json)) for r in s.scalars(select(SiteContent).where(SiteContent.kind=='person',SiteContent.status=='published')).all()}
  links={r.slug:json.loads(r.draft_json) for r in s.scalars(select(SiteContent).where(SiteContent.kind=='event_profile_link',SiteContent.status=='published')).all()}
  s.info['published_profile_links']=(profiles,links)
 profiles,links=s.info['published_profile_links']
 return profiles,links
