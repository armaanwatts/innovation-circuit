"""Public profiles and moderated galleries, using the existing CMS draft store."""
import io,json,re,uuid,html
from pathlib import Path
from fastapi import APIRouter,Request,HTTPException,UploadFile,File
from fastapi.responses import HTMLResponse,FileResponse
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import select,or_,and_
from sqlalchemy.exc import IntegrityError
from PIL import Image,ImageOps,UnidentifiedImageError
from .core import DB,ROOT,new_id,request_session,require_csrf,permitted,audit,aware
from .models import SiteContent,User,Event,PersonIdentity,utc
from .cms import secure_url,record
from . import storage
from .richtext import clean_story,render_story
router=APIRouter(tags=['profiles and galleries'])
KINDS=('person','gallery','project')
class Entry(BaseModel):
 model_config=ConfigDict(extra='forbid')
 kind:str
 slug:str=Field(pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$',min_length=2,max_length=150)
 data:dict

def actor(req,s):
 u,t=request_session(req,s)
 if not u:raise HTTPException(401,'Staff login required')
 require_csrf(req,s,t)
 return u

def manager(s,u):
 key=('community_manager',u.id)
 if key not in s.info:s.info[key]=permitted(s,u.id,'content.manage')
 return s.info[key]
def scope(d,kind):return ('division',d['division']) if kind in ('person','project') and d.get('division') else ('event',d['event_slug']) if kind=='gallery' and d.get('event_slug') else ('society','*')
def allowed(s,u,row,publish=False):
 d=json.loads(row.draft_json or '{}');kind,ident=scope(d,row.kind)
 if publish:
  if permitted(s,u.id,'content.publish'):return True
  if row.kind=='project' and d.get('divisions'):
   divisions=set(d['divisions']+([d['division']] if d.get('division') else []))
   return bool(divisions) and all(permitted(s,u.id,'content.publish','division',division) for division in divisions)
  if row.kind=='gallery' and d.get('targets'):
   return all(t=='event:'+d.get('event_slug','') and permitted(s,u.id,'content.publish',kind,ident) for t in d['targets'])
  return permitted(s,u.id,'content.publish',kind,ident)
 if manager(s,u):return True
 if row.kind in ('person','project') and (u.id==d.get('owner_id') or u.id in d.get('editors',[])):return True
 return permitted(s,u.id,'profiles.edit' if row.kind=='person' else 'projects.edit' if row.kind=='project' else 'gallery.edit',kind,ident)
def getrow(s,id):
 row=s.scalar(select(SiteContent).where(SiteContent.id==id).with_for_update())
 if not row or row.kind not in KINDS:raise HTTPException(404,'Not found')
 return row

def clean(s,kind,d):
 if kind not in KINDS:raise HTTPException(422,'Unknown content type')
 fields={'name':160,'position':160,'degree':180,'division':80,'category':80,'bio':4000,'skills':800,'projects':2000,'achievements':2000,'linkedin':500,'portfolio':500,'photo_url':350,'github':500,'experience':5000,'department':180,'summary':1200,'state':20,'public_email':254,'owner_id':36} if kind=='person' else {'title':180,'caption':1200,'alt':300,'event_slug':150}
 if kind=='project':fields={'title':180,'category':85,'status':45,'description':30000,'division':80,'contributors':240,'url':500,'image_url':350,'summary':1200,'problem':5000,'solution':5000,'objectives':5000,'features':5000,'technologies':2000,'mentor':180,'github':500,'achievements':5000,'milestones':5000,'opportunities':2000,'owner_id':36}
 out={}
 for key,limit in fields.items():
  val=d.get(key,'')
  if not isinstance(val,str) or len(val)>limit:raise HTTPException(422,'Invalid '+key)
  out[key]=clean_story(val.strip()) if key in ('bio','projects','achievements','caption','description','problem','solution','objectives','features','milestones') else val.strip()
 if not out['name' if kind=='person' else 'title']:raise HTTPException(422,'Name or title is required')
 for key in ('linkedin','portfolio','github','url'):
  if key in out:out[key]=secure_url(out[key])
 if kind=='person':out['photo_url']=secure_url(out.get('photo_url',''),True)
 if kind in ('person','project'):
  collection='roles' if kind=='person' else 'divisions'
  values=d.get(collection,[])
  if not isinstance(values,list) or len(values)>20 or any(not isinstance(x,str) or len(x)>160 for x in values):raise HTTPException(422,'Invalid '+collection)
  out[collection]=values
 if kind=='person':
  from .profile_records import clean_records
  out.update(clean_records(s,d))
 if kind=='person' and out.get('state') not in ('','active','former'):raise HTTPException(422,'Profile state must be active or former')
 if kind=='gallery':
  targets=d.get('targets',[])
  if not isinstance(targets,list) or len(targets)>50 or any(not isinstance(t,str) or not re.fullmatch(r'(?:home|gallery)|(?:event|person|project|page|division|story|announcement):[a-z0-9]+(?:-[a-z0-9]+)*',t) for t in targets):raise HTTPException(422,'Invalid media assignments')
  for target in targets:
   if ':' not in target:continue
   target_kind,slug=target.split(':',1)
   exists=s.scalar(select(Event.id).where(Event.slug==slug)) if target_kind=='event' else s.scalar(select(SiteContent.id).where(SiteContent.kind==target_kind,SiteContent.slug==slug))
   if not exists:raise HTTPException(422,'Assigned page does not exist')
  out['targets']=targets
 if kind=='project':out['image_url']=secure_url(out.get('image_url',''),True)
 if out.get('public_email'):
  from pydantic import TypeAdapter,EmailStr
  try:out['public_email']=str(TypeAdapter(EmailStr).validate_python(out['public_email']))
  except ValueError:raise HTTPException(422,'Invalid public email')
 for key in ('homepage','consent','leadership','faculty'):
  if not isinstance(d.get(key,False),bool):raise HTTPException(422,'Invalid '+key)
  out[key]=d.get(key,False)
 try:out['display_order']=max(0,min(9999,int(d.get('display_order',0))))
 except (ValueError,TypeError):raise HTTPException(422,'Invalid order')
 if kind in ('person','project'):
  ids=d.get('editors',[])
  if not isinstance(ids,list) or len(ids)>30 or any(not isinstance(i,str) for i in ids):raise HTTPException(422,'Invalid editors')
  for id in ids+([out['owner_id']] if out['owner_id'] else []):
   if not s.get(User,id):raise HTTPException(422,'Account not found')
  out['editors']=list(dict.fromkeys(ids))
  events=d.get('events',[])
  if not isinstance(events,list) or len(events)>50 or any(not isinstance(e,str) or len(e)>150 for e in events):raise HTTPException(422,'Invalid events')
  out['events']=events
  if kind=='project':
   team=d.get('team',[])
   if not isinstance(team,list) or len(team)>100 or any(not isinstance(x,str) or len(x)>150 for x in team):raise HTTPException(422,'Invalid team')
   out['team']=team
 if out.get('event_slug') and not s.scalar(select(Event.id).where(Event.slug==out['event_slug'])):raise HTTPException(422,'Event not found')
 return out

def manageable(s,u,row):
 r=record(row)
 if row.kind=='person':
  ident=s.get(PersonIdentity,row.id);r['draft']['username']=ident.username if ident else row.slug
  if manager(s,u):r['draft']['account_id']=ident.account_id if ident else ''
 r['can_publish']=allowed(s,u,row,True);r['can_assign']=manager(s,u);return r
@router.get('/api/admin/community')
def entries(req:Request):
 with DB() as s:
  u=actor(req,s)
  return {'canonical_sections':[section for section in ('leadership','faculty') if s.scalar(select(SiteContent.id).where(SiteContent.kind=='people_section',SiteContent.slug=='canonical-'+section))], 'can_create_profiles':manager(s,u) or permitted(s,u.id,'profiles.edit') or permitted(s,u.id,'projects.edit'), 'can_assign':manager(s,u),'items':[manageable(s,u,r) for r in s.scalars(select(SiteContent).where(SiteContent.kind.in_(KINDS))).all() if allowed(s,u,r) or allowed(s,u,r,True)],'accounts':[{'id':x.id,'name':x.name,'email':x.email} for x in s.scalars(select(User)).all()] if manager(s,u) else []}
@router.post('/api/admin/community')
def create(p:Entry,req:Request):
 with DB() as s:
  u=actor(req,s);d=clean(s,p.kind,p.data)
  if not manager(s,u):
   d['homepage']=False;d['leadership']=False;d['faculty']=False
   if p.kind=='gallery':d['targets']=[]
  if p.kind in ('person','project') and not manager(s,u):
   if not permitted(s,u.id,'profiles.edit' if p.kind=='person' else 'projects.edit',*scope(d,p.kind)):raise HTTPException(403,'Permission denied')
   d['owner_id']=u.id;d['editors']=[];d['homepage']=False
  row=SiteContent(id=new_id(),kind=p.kind,slug=p.slug,draft_json=json.dumps(d),status='draft',updated_by=u.id)
  if not allowed(s,u,row):raise HTTPException(403,'Permission denied')
  s.add(row)
  try:s.flush()
  except IntegrityError:s.rollback();raise HTTPException(409,'That page address already exists')
  from .person_identity import identity,team_ids
  if row.kind=='person':
   d.update({k:p.data[k] for k in ('username','account_id') if k in p.data});identity(s,row,d,manager(s,u))
  if row.kind=='project':
   d['team_ids']=team_ids(s,u,p.data.get('team_ids',d.get('team',[])))
   from .project_pages import credits
   d['team_credits']=credits(s,d['team_ids'])
  row.draft_json=json.dumps(d)
  audit(s,u.id,'community.create',row.id,{'kind':row.kind})
  try:s.commit()
  except IntegrityError:s.rollback();raise HTTPException(409,'That page address, username or account connection already exists')
  return manageable(s,u,row)
@router.put('/api/admin/community/{id}')
def update(id:str,p:Entry,req:Request):
 with DB() as s:
  u=actor(req,s);row=getrow(s,id)
  if not allowed(s,u,row):raise HTTPException(403,'Permission denied')
  if p.kind!=row.kind or p.slug!=row.slug:raise HTTPException(422,'Page address cannot change')
  old=json.loads(row.draft_json);d=clean(s,row.kind,p.data)
  from .person_identity import identity,team_ids
  if row.kind=='person':
   identity_data={**d,**{k:p.data[k] for k in ('username','account_id') if k in p.data}}
   identity(s,row,identity_data,manager(s,u));d['username']=identity_data['username']
  if row.kind=='project':
   d['team_ids']=team_ids(s,u,p.data.get('team_ids',d.get('team',[])))
   from .project_pages import credits
   d['team_credits']=credits(s,d['team_ids'])
  snapshot=SiteContent(id=new_id(),kind='community_revision',slug=new_id(),draft_json=json.dumps({'parent':row.id,'data':old,'at':utc().isoformat()}),status='draft',updated_by=u.id);s.add(snapshot)
  if not manager(s,u):
   for key in ('owner_id','editors','division','event_slug','homepage','leadership','faculty','targets'):
    if key in old and d.get(key)!=old[key]:raise HTTPException(403,'Only a website manager can change assignment or placement')
  if row.kind=='project':d['project_images']=old.get('project_images',[])
  d['achievement_images']=old.get('achievement_images',{});d['image']=old.get('image','');d['logo']=old.get('logo','');d['review_state']='draft';row.draft_json=json.dumps(d);row.updated_at=utc();row.updated_by=u.id
  audit(s,u.id,'community.edit',id,{})
  try:s.commit()
  except IntegrityError:s.rollback();raise HTTPException(409,'That username or account connection already exists')
  return manageable(s,u,row)
@router.post('/api/admin/community/{id}/publish')
def publish(id:str,req:Request):
 with DB() as s:
  u=actor(req,s);row=getrow(s,id)
  if not allowed(s,u,row,True):raise HTTPException(403,'Publishing permission required')
  if req.headers.get('x-content-version') and req.headers['x-content-version']!=aware(row.updated_at).isoformat():raise HTTPException(409,'This draft changed. Reopen and review it before publishing.')
  d=json.loads(row.draft_json)
  from .core import approve_publication
  approve_publication(s,u,row.id,d)
  if not d.get('consent'):raise HTTPException(422,'Confirm permission to publish this content')
  if row.kind=='gallery' and (not d.get('image') or not d.get('alt')):raise HTTPException(422,'Upload an image and add alternative text before publishing')
  d['review_state']='approved';row.draft_json=json.dumps(d)
  row.published_json=row.draft_json;row.status='published';row.updated_at=utc();row.updated_by=u.id
  if row.kind=='person':
   from .people_controls import mark_section
   for section in ('leadership','faculty'):
    if d.get(section):mark_section(s,section,u.id,True)
   from .relationships import sync_profile_event_links
   sync_profile_event_links(s,row,d,u.id)
  audit(s,u.id,'community.publish',id,{});s.commit();return manageable(s,u,row)
@router.post('/api/admin/community/{id}/archive')
def archive(id:str,req:Request):
 with DB() as s:
  u=actor(req,s);row=getrow(s,id)
  if not allowed(s,u,row,True):raise HTTPException(403,'Publishing permission required')
  row.status='archived';audit(s,u.id,'community.archive',id,{});s.commit();return {'ok':True}
@router.delete('/api/admin/community/{id}')
def remove(id:str,req:Request,permanent:bool=False,confirm_slug:str=""):
 with DB() as s:
  u=actor(req,s);row=getrow(s,id)
  if not allowed(s,u,row):raise HTTPException(403,'Permission denied')
  if permanent:
   if row.kind!='person' or not manager(s,u) or not allowed(s,u,row,True):raise HTTPException(403,'A website manager with publishing permission must delete public profiles')
   if confirm_slug!=row.slug:raise HTTPException(422,'Type the profile identifier to confirm permanent deletion')
   if req.headers.get('x-content-version')!=aware(row.updated_at).isoformat():raise HTTPException(409,'Profile changed. Reopen it before deleting')
   from .people_controls import delete_profile_records
   audit(s,u.id,'community.profile_permanently_deleted',row.id,{'slug':row.slug});delete_profile_records(s,row,u.id);s.commit();return {'ok':True}
  if row.status!='draft':raise HTTPException(409,'Unpublish previously published entries instead')
  audit(s,u.id,'community.delete',id,{})
  from .people_controls import delete_profile_records
  delete_profile_records(s,row,u.id);s.commit();return {'ok':True}
@router.post('/api/admin/community/{id}/image')
def upload(id:str,req:Request,file:UploadFile=File(...),slot:str='image'):
 achievement=slot.removeprefix('achievement:') if slot.startswith('achievement:') else ''
 if slot not in ('image','logo') and not re.fullmatch('[a-zA-Z0-9-]{1,64}',achievement):raise HTTPException(422,'Invalid image slot')
 with DB() as s:
  u=actor(req,s);row=getrow(s,id)
  if not allowed(s,u,row):raise HTTPException(403,'Permission denied')
  if achievement and (row.kind!='person' or achievement not in {a['id'] for a in json.loads(row.draft_json).get('achievement_entries',[])}):raise HTTPException(422,'Save the achievement before uploading evidence')
 raw=file.file.read(6*1024*1024+1)
 if len(raw)>6*1024*1024:raise HTTPException(413,'Maximum image size is 6 MB')
 try:
  with Image.open(io.BytesIO(raw)) as im:
   if im.format not in ('JPEG','PNG','WEBP'):raise HTTPException(415,'Use JPEG, PNG or WebP')
   if im.width*im.height>16_000_000:raise HTTPException(413,'Maximum image size is 16 megapixels')
   im=ImageOps.exif_transpose(im);im.thumbnail((1800,1800));out=io.BytesIO();im.convert('RGB').save(out,format='WEBP',quality=85)
 except (UnidentifiedImageError,ValueError,OSError,Image.DecompressionBombError):raise HTTPException(415,'Invalid image')
 name=uuid.uuid4().hex+'.webp';path=ROOT/'data'/'community'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(out.getvalue());storage.persist(path)
 with DB() as s:
  u=actor(req,s);row=getrow(s,id)
  if not allowed(s,u,row):raise HTTPException(403,'Permission denied')
  d=json.loads(row.draft_json)
  if achievement:
   if row.kind!='person' or achievement not in {a['id'] for a in d.get('achievement_entries',[])}:raise HTTPException(422,'Achievement no longer exists')
   d.setdefault('achievement_images',{})[achievement]=name
  else:d['image' if slot=='image' else 'logo']=name
  d['review_state']='draft';row.draft_json=json.dumps(d);row.updated_at=utc();audit(s,u.id,'community.image',id,{});s.commit();return manageable(s,u,row)

def visible(s,row,d):
 if row.status!='published':return False
 if row.kind=='gallery' and d.get('targets'):
  from .videos import public_target
  return any(public_target(s,t) for t in d['targets'])
 if row.kind=='gallery' and d.get('event_slug'):
  e=s.scalar(select(Event).where(Event.slug==d['event_slug']))
  return bool(e and (e.status=='published' or e.status=='archived' and e.published_at) and e.visibility=='public')
 return True
@router.get('/community-media/{id}/{name}')
def image(id:str,name:str,req:Request,w:int=0):
 if w not in (0,360,720,1440):raise HTTPException(422,'Unsupported image width')
 if not re.fullmatch(r'[a-f0-9]{32}\.webp',name):raise HTTPException(404)
 with DB() as s:
  row=getrow(s,id);pub=json.loads(row.published_json or '{}');u,t=request_session(req,s)
  from .project_media import names
  from .profile_records import media_names
  public=visible(s,row,pub) and pub.get('consent') and name in (set(media_names(pub)) | names(pub))
  draft=json.loads(row.draft_json)
  if not public and not (u and (allowed(s,u,row) or allowed(s,u,row,True)) and name in (set(media_names(draft)) | names(draft))):raise HTTPException(404)
 path=storage.local_path(ROOT/'data'/'community'/name)
 if not path.is_file():raise HTTPException(404)
 if w:
  derived=ROOT/'data'/'community'/'derived'/(name[:-5]+'-'+str(w)+'.webp');derived.parent.mkdir(parents=True,exist_ok=True)
  if not derived.is_file():
   with Image.open(path) as im:
    im.thumbnail((w,w*2));im.save(derived,format='WEBP',quality=82)
  path=derived
 return FileResponse(path,media_type='image/webp',headers={'Cache-Control':'no-store'})
def public_record(s,row,d):
 result={k:v for k,v in d.items() if k not in ('owner_id','editors','account_id','consent','image','logo','review_state','review_note','project_images','team_credits','achievement_images')}
 if 'targets' in result:
  from .videos import public_target
  result['targets']=[t for t in result['targets'] if public_target(s,t)]
 result.update(id=row.id,slug=row.slug,kind=row.kind,page_url=('/people/'+row.slug if row.kind=='person' else '/projects/'+row.slug if row.kind=='project' else '/gallery'),image_url='/community-media/'+row.id+'/'+d['image'] if d.get('image') else d.get('image_url',d.get('photo_url','')))
 if d.get('logo'):result['logo_url']='/community-media/'+row.id+'/'+d['logo']
 if row.kind=='person':
  from .profile_records import public_records
  result=public_records(s,result);result['url']=result['page_url'];result['username']=d.get('username') or row.slug
  result['achievement_entries']=[{**a,'image_url':'/community-media/'+row.id+'/'+d['achievement_images'][a['id']] if d.get('achievement_images',{}).get(a['id']) else ''} for a in result.get('achievement_entries',[])]
 if row.kind=='project':
  from .richtext import story_plaintext
  result['description_excerpt']=story_plaintext(d.get('description',''))[:220]
  from .project_pages import public_team
  result['team_members']=public_team(s,d)
  result['project_gallery']=[{k:x.get(k,'') for k in ('id','alt','caption')} | {'image_url':'/community-media/'+row.id+'/'+x['file']} for x in d.get('project_images',[])]
 if row.kind in ('person','project'):result['events']=[{'title':e.title,'slug':e.slug} for e in s.scalars(select(Event).where(Event.slug.in_(d.get('events',[])),or_(Event.status=='published',and_(Event.status=='archived',Event.published_at!=None)),Event.visibility=='public')).all()]
 return result
@router.get('/api/community')
def public_entries(kind:str='',event:str='',homepage:bool=False,target:str=''):
 if target and not re.fullmatch(r'(?:home|gallery)|(?:event|person|project|page|division|story|announcement):[a-z0-9]+(?:-[a-z0-9]+)*',target):raise HTTPException(422,'Invalid page assignment')
 with DB() as s:
  result=[]
  for row in s.scalars(select(SiteContent).where(SiteContent.kind.in_(KINDS),SiteContent.status=='published')).all():
   d=json.loads(row.published_json)
   if kind and row.kind!=kind or event and d.get('event_slug')!=event and 'event:'+event not in d.get('targets',[]) or homepage and not (d.get('homepage') or 'home' in d.get('targets',[])):continue
   if target and target not in d.get('targets',[]):continue
   if target or event:
    from .videos import public_target
    if not public_target(s,target or 'event:'+event):continue
   if visible(s,row,d):result.append(public_record(s,row,d))
  return sorted(result,key=lambda r:(r.get('display_order',0),r['slug']))

E=lambda x:html.escape(str(x),quote=True)
def page(title,body):
 return HTMLResponse('''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'''+E(title)+''' · Innovation Circuit</title><link rel="stylesheet" href="/site-assets/community.css?v=20261113-forms"></head><body><header><a class="brand" href="/">IC / Innovation Circuit</a><nav><a href="/projects">Projects</a><a href="/people">People</a><a href="/gallery">Gallery</a><a href="/divisions">Divisions</a><a href="/stories">Stories</a><a href="/events">Events</a></nav></header><main>'''+body+'''</main><footer>Innovation Circuit · University of York Mumbai</footer><script src="/site-assets/video-player.js"></script><script defer src="/site-assets/profile-evidence.js?v=20261113-1"></script></body></html>''',headers={'Cache-Control':'no-store'})
def card(d):
 photo='<img loading="lazy" '+('srcset="'+E(d['image_url'])+'?w=360 360w, '+E(d['image_url'])+'?w=720 720w, '+E(d['image_url'])+'?w=1440 1440w" sizes="(max-width:620px) 100vw, 33vw" ' if d['image_url'].startswith('/community-media/') else '')+'src="'+E(d['image_url'])+'" alt="'+E(d.get('alt') or d.get('name',''))+'">' if d.get('image_url') else '<div class="initial">'+E(d.get('name','IC')[:1])+'</div>'
 if d['kind'] in ('person','project'):return '<a class="card" href="'+E(d.get('page_url',d.get('url',''))) +'">'+photo+'<div><h2>'+E(d.get('name',d.get('title','')))+'</h2><p>'+E(d.get('position',''))+'</p><small>'+E(d.get('division',''))+'</small></div></a>'
 return '<figure class="card"><a href="'+E(d['image_url'])+'" target="_blank" rel="noopener">'+photo+'</a><figcaption><h2>'+E(d['title'])+'</h2><p>'+render_story(d.get('caption',''))+'</p></figcaption></figure>'
@router.get('/people',response_class=HTMLResponse)
def people_page():
 rows=public_entries(kind='person')
 from .cms import members_json,faculty_json
 known={r['slug'] for r in rows}
 for person in members_json()+faculty_json():
  slug=person.get('slug')
  if slug and slug not in known:
   rows.append({**person,'kind':'person','slug':slug,'page_url':'/people/'+slug,'image_url':person.get('photo_url','')});known.add(slug)
 return page('People','<p class="eyebrow">OUR COMMUNITY</p><h1>The people behind<br>the ideas.</h1><p>Meet our members, faculty and collaborators.</p><div class="grid">'+''.join(card(x) for x in rows)+'</div>'+('' if rows else '<p>Profiles will appear here once published.</p>'))
@router.get('/people/{slug}',response_class=HTMLResponse)
def person_page(slug:str):
 rows=[x for x in public_entries(kind='person') if x['slug']==slug]
 if not rows:
  from .cms import members_json,faculty_json
  for person in members_json()+faculty_json():
   if person.get('slug')==slug:
    return render_person({**person,'id':person.get('id',''),'slug':slug,'image_url':person.get('photo_url',''),'events':[]})
  raise HTTPException(404,'Profile not found')
 return render_person(rows[0])
def render_person(d):
 body='<a href="/people">← All people</a><p>'+E(d.get('state') or 'active')+'</p><section class="profile">'+('<img class="portrait" src="'+E(d['image_url'])+'" alt="'+E(d['name'])+'">' if d['image_url'] else '')+'<div><p class="eyebrow">'+E(d.get('category','Community'))+'</p><h1>'+E(d['name'])+'</h1><p>'+E(d.get('position',''))+'</p><p>'+E(d.get('degree',''))+'</p><p>'+E(d.get('division',''))+'</p></div></section>'
 body+='<p class="eyebrow">@'+E(d.get('username',d['slug']))+'</p>'
 body+='<p>'+E(d.get('summary',''))+'</p><p>'+E(d.get('department',''))+'</p>'+''.join('<span class="role-badge">'+E(x)+'</span> ' for x in d.get('roles',[]))
 from .profile_records import render_records
 public_projects=public_entries(kind='project')
 for key,label in [('bio','About'),('skills','Skills & interests'),('projects','Project notes' if d.get('project_entries') else 'Projects'),('achievements','Achievement notes' if d.get('achievement_entries') else 'Achievements'),('experience','Experience')]:
  if key=='projects':body+=render_records(d,public_projects)
  if render_story(d.get(key,'')):body+='<section class="text"><h2>'+label+'</h2><div class="profile-prose">'+render_story(d[key])+'</div></section>'
 body+='<div class="links">'+''.join('<a rel="noopener noreferrer" href="'+E(d[k])+'">'+label+' ↗</a>' for k,label in [('linkedin','LinkedIn'),('portfolio','Portfolio'),('github','GitHub')] if d.get(k))+('</div>')
 if d.get('public_email'):body+='<p><a href="mailto:'+E(d['public_email'])+'">'+E(d['public_email'])+'</a></p>'
 if d['events']:body+='<h2>Events</h2>'+''.join('<p><a href="/events#/event/'+E(x['slug'])+'">'+E(x['title'])+'</a></p>' for x in d['events'])
 gallery=public_entries(kind='gallery',target='person:'+d['slug'])
 if gallery:body+='<h2>Gallery</h2><div class="grid">'+''.join(card(x) for x in gallery)+'</div>'
 projects=[x for x in public_projects if (d['id'] in x.get('team_ids',[]) or d['slug'] in x.get('team',[])) and x['id'] not in {a['project_id'] for a in d.get('project_entries',[])}]
 if projects:body+='<section class="profile-projects"><h2>Project contributions</h2><div class="profile-project-list">'+''.join('<a class="profile-project-card" href="'+E(x['page_url'])+'">'+('<img loading="lazy" src="'+E(x['image_url'])+'" alt="'+E(x['title'])+'">' if x.get('image_url') else '<span class="profile-project-initial" aria-hidden="true">✳</span>')+'<div><small>'+E(x.get('status','Project'))+'</small><h3>'+E(x['title'])+'</h3><p>'+E(x.get('summary') or x.get('description_excerpt',''))+'</p><span>Explore project ↗</span></div></a>' for x in projects)+'</div></section>'
 return page(d['name'],body)
@router.get('/gallery',response_class=HTMLResponse)
def gallery_page(event:str='',category:str=''):
 from .gallery_feed import feed,tile
 rows=feed(event,category)
 categories=[('','All'),('leadership','Leadership'),('faculty','Faculty'),('events','Events'),('projects','Projects'),('photos','Photos')]
 links=''.join('<a '+('aria-current="page" ' if (category or '')==key else '')+'href="/gallery'+('?category='+key if key else '')+'">'+label+'</a>' for key,label in categories)
 with DB() as s:events=s.scalars(select(Event).where(Event.visibility=='public',Event.published_at!=None,Event.status.in_(('published','archived'))).order_by(Event.start.desc())).all()
 options='<option value="">All events</option>'+''.join('<option value="'+E(e.slug)+'"'+(' selected' if e.slug==event else '')+'>'+E(e.title)+'</option>' for e in events)
 selector='<form class="gallery-event-filter" method="get" action="/gallery"><input type="hidden" name="category" value="events"><label>Filter by event<select name="event">'+options+'</select></label><button type="submit">Apply</button></form>' if category in ('','all','events') else ''
 body='<div class="gallery-shell"><p class="eyebrow">LIFE AT INNOVATION CIRCUIT</p><h1>Inside the Circuit.</h1><p class="gallery-intro">The people, projects and experiences that make our community.</p><nav class="gallery-categories" aria-label="Gallery categories">'+links+'</nav>'+selector+'<p class="gallery-count">'+str(len(rows))+' items</p><div class="grid">'+''.join(tile(x) for x in rows)+'</div>'
 if not rows:body+='<p class="gallery-empty">No published images in this category yet. <a href="/gallery">Explore all people, events and projects ↗</a></p>'
 response=page('Gallery',body+'</div>');response.body=response.body.replace(b'</head>',b'<link rel="stylesheet" href="/site-assets/gallery.css?v=20261113-2"></head>').replace(b'<body>',b'<body class="gallery-page">');response.headers['content-length']=str(len(response.body));return response

@router.get('/projects',response_class=HTMLResponse)
def projects_page():
 rows=public_entries(kind='project')
 return page('Projects','<p class="eyebrow">BUILT BY OUR COMMUNITY</p><h1>Ideas taking shape.</h1><div class="grid">'+''.join(card(x) for x in rows)+'</div>'+('' if rows else '<p>Projects will appear when published.</p>'))
@router.get('/projects/{slug}',response_class=HTMLResponse)
def project_page(slug:str):
 rows=[x for x in public_entries(kind='project') if x['slug']==slug]
 if not rows:raise HTTPException(404,'Project not found')
 return render_project(rows[0])
def render_project(d):
 from .project_pages import render
 return render(d)

@router.get('/api/admin/community/{id}/preview',response_class=HTMLResponse)
def preview_entry(id:str,req:Request):
 with DB() as s:
  u=actor(req,s);r=getrow(s,id)
  if not (allowed(s,u,r) or allowed(s,u,r,True)):raise HTTPException(403)
  d=public_record(s,r,json.loads(r.draft_json))
 if r.kind=='person':return render_person(d)
 if r.kind=='project':return render_project(d)
 return page('Draft gallery preview','<h1>Draft preview</h1>'+card(d))
@router.get('/api/admin/community/{id}/history')
def history(id:str,req:Request):
 with DB() as s:
  u=actor(req,s);r=getrow(s,id)
  if not (allowed(s,u,r) or allowed(s,u,r,True)):raise HTTPException(403)
  items=[json.loads(x.draft_json) for x in s.scalars(select(SiteContent).where(SiteContent.kind=='community_revision').order_by(SiteContent.created_at.desc())).all()]
  return [x for x in items if x.get('parent')==id][:50]

class Placement(BaseModel):
 homepage:bool=False
 leadership:bool=False
 faculty:bool=False
 display_order:int=Field(default=0,ge=0,le=9999)
@router.put('/api/admin/community/{id}/placement')
def update_placement(id:str,p:Placement,req:Request):
 with DB() as s:
  u=actor(req,s)
  if not manager(s,u):raise HTTPException(403,'Website placement requires a website manager')
  r=getrow(s,id)
  if r.kind not in ('person','project'):raise HTTPException(422,'Select a profile or project')
  d=json.loads(r.draft_json);d.update(p.model_dump());d['review_state']='draft';r.draft_json=json.dumps(d);r.updated_at=utc();audit(s,u.id,'community.placement',id,p.model_dump());s.commit();return manageable(s,u,r)

@router.post('/api/admin/community/import-people')
def import_people(req:Request):
 with DB() as s:
  u=actor(req,s)
  if not manager(s,u):raise HTTPException(403,'Website manager required')
  from .cms import baseline
  old_rows=s.scalars(select(SiteContent).where(SiteContent.kind.in_(('leadership','faculty')))).all()
  sources=[(old.kind,json.loads(old.published_json if old.status=='published' else old.draft_json)) for old in old_rows]
  for section,key in [('leadership','leaders'),('faculty','advisors')]:
   if not any(kind==section for kind,d in sources):sources.extend((section,d) for d in baseline()[key])
  imported=0
  for section,d in sources:
   slug=re.sub('[^a-z0-9]+','-',d.get('name','').lower()).strip('-')[:140]
   if not slug or s.scalar(select(SiteContent.id).where(SiteContent.kind=='person',SiteContent.slug==slug)):continue
   photo=d.get('photo_url','');image=''
   if photo.startswith('data:image/'):
    import base64
    try:
     raw=base64.b64decode(photo.split(',',1)[1],validate=True)
     with Image.open(io.BytesIO(raw)) as im:
      if im.width*im.height>16_000_000:raise ValueError()
      im=ImageOps.exif_transpose(im);im.thumbnail((1500,1500));out=io.BytesIO();im.convert('RGB').save(out,format='WEBP',quality=85)
     image=uuid.uuid4().hex+'.webp';path=ROOT/'data'/'community'/image;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(out.getvalue());storage.persist(path)
    except (ValueError,OSError,UnidentifiedImageError):image=''
    photo=''
   try:photo=secure_url(photo,True)
   except HTTPException:photo=''
   data=clean(s,'person',{'name':d.get('name',''),'position':d.get('position',''),'degree':d.get('degree',''),'category':section,'photo_url':photo,'display_order':d.get('display_order',0),'leadership':section=='leadership','faculty':section=='faculty','state':'active'})
   if image:data['image']=image
   row=SiteContent(id=new_id(),kind='person',slug=slug,status='draft',draft_json=json.dumps(data),updated_by=u.id);s.add(row);s.flush()
   from .person_identity import identity
   identity(s,row,data,True);row.draft_json=json.dumps(data);imported+=1
  audit(s,u.id,'people.import_drafts','people',{'count':imported});s.commit();return {'imported':imported}

@router.get('/api/admin/people-directory')
def people_directory(req:Request):
 with DB() as s:
  u=actor(req,s)
  from .person_identity import directory
  return directory(s,u)

@router.get('/api/gallery')
def gallery_feed(event:str='',category:str=''):
 from .gallery_feed import feed
 return feed(event,category)
@router.get('/gallery-source/people/{slug}')
def gallery_portrait(slug:str):
 from .gallery_feed import portrait
 return portrait(slug)


# Register project media operations on the shared, permission-protected router.
from . import project_media

@router.get('/api/admin/profile-projects')
def profile_projects(req:Request):
 with DB() as s:
  u=actor(req,s);items=[]
  for r in s.scalars(select(SiteContent).where(SiteContent.kind=='project')).all():
   public=r.status=='published' and json.loads(r.published_json or '{}').get('consent')
   if public or allowed(s,u,r) or allowed(s,u,r,True):
    d=json.loads(r.published_json if public else r.draft_json);items.append({'id':r.id,'slug':r.slug,'title':d.get('title',r.slug),'published':bool(public)})
  return items
