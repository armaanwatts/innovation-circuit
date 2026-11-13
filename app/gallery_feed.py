"""Only already-public media is reused when the curated gallery has no photos."""
import base64,re
from fastapi import HTTPException
from fastapi.responses import Response,RedirectResponse
from sqlalchemy import select,or_,and_
from .core import DB
from .models import Event,EventMedia

def roster():
 from .cms import members_json,faculty_json
 return members_json()+faculty_json()

def feed(event=''):
 from .community import public_entries
 curated=public_entries(kind='gallery',event=event)
 if curated:return curated
 result=[]
 with DB() as s:
  events=s.scalars(select(Event).where(or_(Event.status=='published',and_(Event.status=='archived',Event.published_at!=None)),Event.visibility=='public',Event.published_at!=None).order_by(Event.start.desc())).all()
  if event:
   events=[e for e in events if e.slug==event]
   if not events:raise HTTPException(404,'Public event not found')
  for e in events:
   media=s.scalars(select(EventMedia).where(EventMedia.event_id==e.id,EventMedia.status=='published',EventMedia.consent_confirmed==True).order_by(EventMedia.created_at.desc())).all()
   if not media:
    result.append({'id':'event-'+e.id,'kind':'event','source':'Event','title':e.title,'caption':e.category,'alt':e.title,'image_url':'','page_url':'/events#/event/'+e.slug,'event_slug':e.slug})
   for image in media:
    result.append({'id':image.id,'kind':'event','source':'Event poster' if image.kind=='cover' else 'Event photo','title':e.title,'caption':image.caption or e.category,'alt':image.alt_text or e.title,'image_url':'/api/events/'+e.slug+'/media/'+image.id,'page_url':'/events#/event/'+e.slug,'event_slug':e.slug})
  if not event:
   for person in roster():
    slug=person.get('slug') or re.sub('[^a-z0-9]+','-',person.get('name','').lower()).strip('-')
    photo=person.get('photo_url')
    if not photo:continue
    if photo.startswith('data:image/'):photo='/gallery-source/people/'+slug
    result.append({'id':'person-'+str(person.get('id',slug)),'kind':'person','source':'Community portrait','title':person['name'],'caption':person.get('position',''),'alt':'Portrait of '+person['name'],'image_url':photo,'page_url':person.get('profile_url') or '/people/'+slug,'event_slug':''})
 # Repeated roles and posters may point at the same photo; show it only once.
 seen=set();unique=[]
 for item in result:
  key=item['image_url'] or item['id']
  if key not in seen:unique.append(item);seen.add(key)
 return unique[:60]

def portrait(slug):
 for person in roster():
  key=person.get('slug') or re.sub('[^a-z0-9]+','-',person.get('name','').lower()).strip('-')
  if key!=slug:continue
  url=person.get('photo_url','')
  if url.startswith('data:image/'):
   match=re.fullmatch(r'data:image/(webp|png|jpeg);base64,([A-Za-z0-9+/=]+)',url)
   if not match:break
   try:raw=base64.b64decode(match[2],validate=True)
   except ValueError:break
   return Response(raw,media_type='image/'+match[1],headers={'Cache-Control':'no-store'})
  if url.startswith(('/community-media/','/media/','https://')):return RedirectResponse(url)
 raise HTTPException(404,'Public portrait not found')

def tile(item):
 from .community import E,card
 if item.get('kind')=='gallery':return card(item)
 image='<img loading="lazy" src="'+E(item['image_url'])+'" alt="'+E(item['alt'])+'">' if item.get('image_url') else '<div class="initial" aria-hidden="true">✳</div>'
 return '<a class="card" href="'+E(item['page_url'])+'">'+image+'<div><small>'+E(item.get('source',''))+'</small><h2>'+E(item['title'])+'</h2><p>'+E(item.get('caption',''))+'</p><span>View '+('profile' if item['kind']=='person' else 'event')+' ↗</span></div></a>'
