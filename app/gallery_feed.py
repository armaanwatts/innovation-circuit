"""Only already-public media is reused when the curated gallery has no photos."""
import base64,re,json
from fastapi import HTTPException
from fastapi.responses import Response,RedirectResponse
from sqlalchemy import select,or_,and_
from .core import DB
from .models import Event,EventMedia,SiteContent,Audit

def roster():
 # Gallery membership is separate from homepage placement. Only reuse portraits
 # that were already public in the original roster, never private draft fields.
 from .cms import baseline
 sources=baseline();result={};blocked=set()
 with DB() as s:
  rows=s.scalars(select(SiteContent).where(SiteContent.kind.in_(('person','leadership','faculty')))).all()
  for r in rows:
   if r.status=='archived':
    blocked.add(r.slug);blocked.add(json.loads(r.published_json or r.draft_json or '{}').get('name','').lower())
  for detail in s.scalars(select(Audit.detail).where(Audit.action=='community.profile_permanently_deleted')).all():
   try:blocked.add(json.loads(detail).get('slug',''))
   except (ValueError,TypeError):pass
  for section,key in [('leadership','leaders'),('faculty','advisors')]:
   for p in sources[key]:
    slug=re.sub('[^a-z0-9]+','-',p.get('name','').lower()).strip('-')
    if slug in blocked or p.get('name','').lower() in blocked:continue
    result[slug]={**p,'slug':slug,'gallery_category':section,'profile_url':''}
  for r in rows:
   if r.kind!='person' or r.status!='published':continue
   d=json.loads(r.published_json or '{}')
   if not d.get('consent'):continue
   existing=result.get(r.slug,{})
   result[r.slug]={**existing,'id':r.id,'slug':r.slug,'name':d.get('name',''),'position':d.get('position',''),'photo_url':'/community-media/'+r.id+'/'+d['image'] if d.get('image') else d.get('photo_url',existing.get('photo_url','')),'profile_url':'/people/'+r.slug,'gallery_category':'faculty' if d.get('faculty') else 'leadership' if d.get('leadership') else existing.get('gallery_category','people')}
 return list(result.values())

def feed(event='',category=''):
 if category not in ('','all','leadership','faculty','events','projects','photos','people'):raise HTTPException(422,'Unknown gallery category')
 from .community import public_entries
 curated=public_entries(kind='gallery',event=event)
 result=[]
 for item in curated:
  targets=item.get('targets',[]);categories=['photos']
  if item.get('event_slug') or any(t.startswith('event:') for t in targets):categories.append('events')
  if any(t.startswith('project:') for t in targets):categories.append('projects')
  result.append({**item,'categories':categories})
 with DB() as s:
  events=s.scalars(select(Event).where(or_(Event.status=='published',and_(Event.status=='archived',Event.published_at!=None)),Event.visibility=='public',Event.published_at!=None).order_by(Event.start.desc())).all()
  if event:
   events=[e for e in events if e.slug==event]
   if not events:raise HTTPException(404,'Public event not found')
  for e in events:
   media=s.scalars(select(EventMedia).where(EventMedia.event_id==e.id,EventMedia.status=='published',EventMedia.consent_confirmed==True).order_by(EventMedia.created_at.desc())).all()
   if not media:
    result.append({'id':'event-'+e.id,'kind':'event','categories':['events'],'source':'Event','title':e.title,'caption':e.category,'alt':e.title,'image_url':'','page_url':'/events#/event/'+e.slug,'event_slug':e.slug})
   for image in media:
    result.append({'id':image.id,'kind':'event','categories':['events'],'source':'Event poster' if image.kind=='cover' else 'Event photo','title':e.title,'caption':image.caption or e.category,'alt':image.alt_text or e.title,'image_url':'/api/events/'+e.slug+'/media/'+image.id,'page_url':'/events#/event/'+e.slug,'event_slug':e.slug})
  if not event:
   for person in roster():
    slug=person.get('slug') or re.sub('[^a-z0-9]+','-',person.get('name','').lower()).strip('-')
    photo=person.get('photo_url')
    if not photo:continue
    if photo.startswith('data:image/'):photo='/gallery-source/people/'+slug
    result.append({'id':'person-'+str(person.get('id',slug)),'kind':'person','categories':[person.get('gallery_category','people')],'source':'Faculty' if person.get('gallery_category')=='faculty' else 'Leadership' if person.get('gallery_category')=='leadership' else 'Community portrait','title':person['name'],'caption':person.get('position',''),'alt':'Portrait of '+person['name'],'image_url':photo,'page_url':person.get('profile_url') or photo,'link_label':'View profile' if person.get('profile_url') else 'View portrait','event_slug':''})
 if not event:
  for project in public_entries(kind='project'):
   pictures=([{'image_url':project['image_url'],'alt':project['title'],'caption':'Project cover'}] if project.get('image_url') else [])+project.get('project_gallery',[])
   for i,image in enumerate(pictures):
    result.append({'id':project['id']+'-'+str(i),'kind':'project','categories':['projects'],'source':'Project','title':project['title'],'caption':image.get('caption') or project.get('summary',''),'alt':image.get('alt') or project['title'],'image_url':image['image_url'],'page_url':project['page_url'],'event_slug':''})
 # Repeated roles and posters may point at the same photo; show it only once.
 seen=set();unique=[]
 for item in result:
  if category and category!='all' and category not in item.get('categories',[]):continue
  key=item['image_url'] or item['id']
  if key not in seen:unique.append(item);seen.add(key)
 return unique[:200]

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
 image='<img loading="lazy" src="'+E(item['image_url'])+'" alt="'+E(item.get('alt') or item['title'])+'">' if item.get('image_url') else '<div class="initial" aria-hidden="true">✳</div>'
 return '<a class="card" href="'+E(item['page_url'])+'">'+image+'<div><small>'+E(item.get('source',''))+'</small><h2>'+E(item['title'])+'</h2><p>'+E(item.get('caption',''))+'</p><span>'+E(item.get('link_label') or ('View project' if item['kind']=='project' else 'View event'))+' ↗</span></div></a>'
