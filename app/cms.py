"""Main-site CMS: author-controlled drafts, publication, safe public media.
All content shares existing administrator sessions, CSRF checks, role scopes and audit.
"""
from . import storage
from .richtext import clean_story
import base64,io,json,re,uuid,html
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime
from fastapi import APIRouter,HTTPException,Request,UploadFile,File
from pydantic import BaseModel,Field
from sqlalchemy import select
from PIL import Image,ImageOps,UnidentifiedImageError
from .models import SiteContent,utc
from .core import DB,ROOT,new_id,require,permitted,request_session,audit,aware

router=APIRouter(tags=['website cms'])
KINDS={'project','leadership','faculty','social','stat','settings','page','division','story','announcement'}
FIELDS={
 'project':{'title':180,'category':85,'status':45,'description':1200,'division':80,'contributors':240,'url':500,'image_url':350,'display_order':0},
 'leadership':{'name':150,'position':130,'degree':180,'photo_url':350,'profile_url':500,'profile_id':36,'display_order':0},
 'faculty':{'name':150,'position':130,'degree':180,'photo_url':350,'profile_url':500,'profile_id':36,'display_order':0},
 'social':{'title':180,'platform':20,'url':500,'date':35,'caption':4000,'image_url':350,'topic':120,'event_slug':150,'homepage':10,'featured':10,'display_order':0},
 'stat':{'label':110,'value':60,'description':200,'display_order':0},
 'settings':{'key':55,'value':10000,'display_order':0},
 **{kind:{'title':180,'summary':1200,'body':30000,'image_url':350,'division':80,'display_order':0} for kind in ('page','division','story','announcement')},
}
REQUIRED={**{kind:'title' for kind in ('page','division','story','announcement')},'project':'title','leadership':'name','faculty':'name','social':'title','stat':'label','settings':'key'}
SETTINGS={'hero_headline','hero_eyebrow','hero_lead','hero_cta_label','hero_cta_url','homepage_sections','about_lead','about_support','leadership_intro','faculty_intro','instagram_url','linkedin_url','projects_intro','social_intro'}

class ContentIn(BaseModel):
 kind:str
 slug:str=Field(min_length=2,max_length=150,pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
 data:dict=Field(default_factory=dict)

def secure_url(value,media=False):
 if not value:return ''
 if media and re.fullmatch(r'/media/[0-9a-f]{32}\.webp',value):return value
 try:
  u=urlsplit(value)
  if u.scheme!='https' or not u.netloc or u.username or u.password:raise ValueError()
  return value
 except ValueError:raise HTTPException(422,'Only valid HTTPS URLs or uploaded images are supported')

def cleaned(kind,data):
 if kind not in KINDS:raise HTTPException(422,'Unknown content type')
 if not isinstance(data,dict):raise HTTPException(422,'Invalid content fields')
 output={}
 for key,maxlen in FIELDS[kind].items():
  value=data.get(key,0 if key=='display_order' else 'yes' if key=='homepage' else 'no' if key=='featured' else '')
  if key in ('homepage','featured'):
   if value not in ('yes','no'):raise HTTPException(422,key+' must be yes or no')
   output[key]=value;continue
  if key=='display_order':
   try:value=int(value)
   except (ValueError,TypeError):raise HTTPException(422,'Order must be a number')
   output[key]=max(0,min(999,value));continue
  if not isinstance(value,str):raise HTTPException(422,key+' must be text')
  value=value.strip()
  if len(value)>maxlen:raise HTTPException(422,key+' is too long')
  if key in ('photo_url','image_url'):value=secure_url(value,True)
  if key in ('url','profile_url'):value=secure_url(value)
  output[key]=clean_story(value) if key in ('description','caption','body') or kind=='settings' and key=='value' and data.get('key') in ('about_lead','about_support') else value
 if not output.get(REQUIRED[kind]):raise HTTPException(422,REQUIRED[kind]+' is required')
 if kind=='settings':
  if output['key'] not in SETTINGS:raise HTTPException(422,'Unrecognised setting')
  if output['key'].endswith('_url') and not (output['key']=='hero_cta_url' and re.fullmatch(r'(?:/(?!/)[A-Za-z0-9/_?=&.#-]*|#[a-zA-Z][a-zA-Z0-9-]*)',output['value'])):output['value']=secure_url(output['value'])
 if kind=='settings' and output['key']=='homepage_sections':
  allowed_sections={'about','members','faculty','projects','events','social','contact','community-highlights','disciplines','join','believe','moments','stories'}
  if any(x.strip() not in allowed_sections for x in output['value'].split(',') if x.strip()):raise HTTPException(422,'Unknown homepage section')
 if kind=='social':
  if output['platform'] not in {'instagram','linkedin'}:raise HTTPException(422,'Choose Instagram or LinkedIn')
  if not output['url']:raise HTTPException(422,'Social post URL required')
  host=urlsplit(output['url']).hostname or ''
  if not (host==output['platform']+'.com' or host=='www.'+output['platform']+'.com'):
   raise HTTPException(422,'Post URL must match its selected platform')
  path=urlsplit(output['url']).path
  if output['platform']=='instagram' and not re.fullmatch(r'/(?:p|reel|reels)/[A-Za-z0-9_-]+/?',path):raise HTTPException(422,'Paste an Instagram post or Reel URL, not a profile URL')
  if output['platform']=='linkedin' and not (path.startswith('/posts/') or path.startswith('/feed/update/') or path.startswith('/embed/feed/update/')):raise HTTPException(422,'Paste a LinkedIn post URL')
 return output

def record(row):
 return {'id':row.id,'kind':row.kind,'slug':row.slug,'status':row.status,
         'draft':json.loads(row.draft_json or '{}'),'published':json.loads(row.published_json or '{}'),
         'updated_at':aware(row.updated_at).isoformat() if row.updated_at else ''}

def public_items(s,kind):
 rows=s.scalars(select(SiteContent).where(SiteContent.kind==kind,SiteContent.status=='published')).all()
 result=[]
 for r in rows:
  d=json.loads(r.published_json)
  if kind=='project':
   from .community import public_record
   d=public_record(s,r,d)
  else:d={k:v for k,v in d.items() if k not in ('owner_id','editors','review_note','review_state','consent')}
  if kind in ('leadership','faculty') and d.get('profile_id'):
   linked=s.get(SiteContent,d['profile_id'])
   if not linked or linked.kind!='person' or linked.status!='published':continue
   if linked and linked.kind=='person' and linked.status=='published':
    approved=json.loads(linked.published_json or '{}')
    if not approved.get('consent') or not approved.get('visible',True):continue
    if approved.get('consent') and approved.get('visible',True):
     d.update({k:approved.get(k,'') for k in ('name','position','degree')})
     d['profile_url']='/people/'+linked.slug;d['username']=approved.get('username') or linked.slug
     d['photo_url']='/community-media/'+linked.id+'/'+approved['image'] if approved.get('image') else approved.get('photo_url','')
  result.append({**d,'slug':r.slug})
 return result

def sort(rows):return sorted(rows,key=lambda d:(d.get('display_order',0),d.get('name',d.get('title','')).lower()))

@lru_cache(maxsize=1)
def baseline():
 """Read genuine roster already embedded in the user's original homepage. No invented data."""
 source=(ROOT/'static'/'index.html').read_text(encoding='utf-8')
 result={}
 for key in ('leaders','advisors'):
  m=re.search(r'const '+key+r'=(\[.*?\]);',source,re.S)
  try:result[key]=json.loads(m.group(1)) if m else []
  except ValueError:result[key]=[]
 return result

def fallback_people(kind):
 return baseline()['leaders' if kind=='leadership' else 'advisors']

@router.get('/data/members.json')
def members_json():
 with DB() as s:
  canonical=canonical_people(s,'leadership')
  if canonical is not None:return canonical
  existing=s.scalar(select(SiteContent.id).where((SiteContent.kind=='leadership')|((SiteContent.kind=='people_section')&(SiteContent.slug=='leadership'))).limit(1))
  result=sort(public_items(s,'leadership')) if existing else fallback_people('leadership')
  return [{'id':x.get('id',str(i)),'name':x.get('name',''),'position':x.get('position',''),
           'degree':x.get('degree',''),'photo_url':x.get('photo_url',''),'display_order':x.get('display_order',i),
           'slug':x.get('slug') or re.sub('[^a-z0-9]+','-',x.get('name','').lower()).strip('-'),'profile_url':x.get('profile_url') or '/people/'+(x.get('slug') or re.sub('[^a-z0-9]+','-',x.get('name','').lower()).strip('-')),'username':x.get('username',''),'published':True} for i,x in enumerate(result)]

@router.get('/data/faculty.json')
def faculty_json():
 with DB() as s:
  canonical=canonical_people(s,'faculty')
  if canonical is not None:return canonical
  existing=s.scalar(select(SiteContent.id).where((SiteContent.kind=='faculty')|((SiteContent.kind=='people_section')&(SiteContent.slug=='faculty'))).limit(1))
  result=sort(public_items(s,'faculty')) if existing else fallback_people('faculty')
  return [{'id':x.get('id',str(i)),'name':x.get('name',''),'position':x.get('position',''),
           'degree':x.get('degree',''),'photo_url':x.get('photo_url',''),'display_order':x.get('display_order',i),
           'slug':x.get('slug') or re.sub('[^a-z0-9]+','-',x.get('name','').lower()).strip('-'),'profile_url':x.get('profile_url') or '/people/'+(x.get('slug') or re.sub('[^a-z0-9]+','-',x.get('name','').lower()).strip('-')),'username':x.get('username',''),'published':True} for i,x in enumerate(result)]

@router.get('/data/social.json')
def social_json():
 with DB() as s:
  posts=[x for x in sort(public_items(s,'social')) if x.get('homepage','yes')=='yes']
  posts.sort(key=lambda x:(x.get('featured')!='yes',x.get('display_order',0)))
  settings={x['key']:x.get('value','') for x in public_items(s,'settings')}
  return {'posts':posts,'profiles':{'instagram':settings.get('instagram_url',''),
                                    'linkedin':settings.get('linkedin_url','')}}

@router.get('/data/events.json')
def events_json():return [] # Canonical published events are loaded through /api/events.

@router.get('/api/site/public')
def public_site():
 with DB() as s:
  kinds=('project','social','stat','settings','leadership','faculty','page','division','story','announcement')
  data={kind:sort(public_items(s,kind)) for kind in kinds}
  data['managed']={kind:bool(s.scalar(select(SiteContent.id).where(SiteContent.kind==kind).limit(1))) for kind in kinds}
  return data

@router.get('/api/admin/site/items')
def admin_items(req:Request,kind:str='project'):
 if kind not in KINDS:raise HTTPException(422,'Unknown content type')
 with DB() as s:
  require(req,s,'content.manage')
  return [record(r) for r in s.scalars(select(SiteContent).where(SiteContent.kind==kind).order_by(SiteContent.created_at)).all()]

@router.post('/api/admin/site/items')
def create_item(p:ContentIn,req:Request):
 data=cleaned(p.kind,p.data)
 with DB() as s:
  actor=require(req,s,'content.manage')
  from .person_identity import validate_placement_link
  validate_placement_link(s,p.kind,data)
  existing=s.scalar(select(SiteContent.id).where(SiteContent.kind==p.kind,SiteContent.slug==p.slug))
  if existing:raise HTTPException(409,'This slug already exists in this section')
  row=SiteContent(id=new_id(),kind=p.kind,slug=p.slug,draft_json=json.dumps(data),status='draft',updated_by=actor.id)
  s.add(row);audit(s,actor.id,'website.draft_create',row.id,{'kind':p.kind,'slug':p.slug});s.commit()
  return record(row)

@router.put('/api/admin/site/items/{item_id}')
def update_item(item_id:str,p:ContentIn,req:Request):
 data=cleaned(p.kind,p.data)
 with DB() as s:
  actor=require(req,s,'content.manage');row=s.scalar(select(SiteContent).where(SiteContent.id==item_id).with_for_update())
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  if row.kind!=p.kind or row.slug!=p.slug:raise HTTPException(422,'Content type and identifier cannot change')
  from .person_identity import validate_placement_link
  validate_placement_link(s,p.kind,data)
  if row.kind=='project':data={**json.loads(row.draft_json or '{}'),**data}
  if row.kind=='story' and json.loads(row.draft_json or '{}').get('author_name'):data['author_name']=json.loads(row.draft_json)['author_name']
  data['review_state']='draft'
  row.draft_json=json.dumps(data);row.updated_at=utc();row.updated_by=actor.id
  audit(s,actor.id,'website.draft_update',row.id,{'kind':p.kind,'slug':row.slug});s.commit();return record(row)

@router.post('/api/admin/site/items/{item_id}/publish')
def publish_item(item_id:str,req:Request):
 with DB() as s:
  actor=require(req,s,'content.publish');row=s.scalar(select(SiteContent).where(SiteContent.id==item_id).with_for_update())
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  if req.headers.get('x-content-version') and req.headers['x-content-version']!=aware(row.updated_at).isoformat():raise HTTPException(409,'This draft changed. Review the latest version before publishing.')
  original=json.loads(row.draft_json)
  data=cleaned(row.kind,original)
  from .person_identity import validate_placement_link
  validate_placement_link(s,row.kind,data)
  if row.kind=='project':data={**original,**data}
  if row.kind=='story' and original.get('author_name'):data['author_name']=original['author_name']
  data['review_state']='approved';row.draft_json=json.dumps(data)
  row.published_json=json.dumps(data);row.status='published';row.updated_by=actor.id;row.updated_at=utc()
  audit(s,actor.id,'website.publish',row.id,{'kind':row.kind,'slug':row.slug});s.commit();return record(row)

@router.post('/api/admin/site/items/{item_id}/archive')
def archive_item(item_id:str,req:Request):
 with DB() as s:
  actor=require(req,s,'content.publish');row=s.scalar(select(SiteContent).where(SiteContent.id==item_id).with_for_update())
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  row.status='archived';row.updated_at=utc();audit(s,actor.id,'website.archive',row.id);s.commit()
  return record(row)

@router.delete('/api/admin/site/items/{item_id}')
def delete_draft(item_id:str,req:Request,permanent:bool=False,confirm_slug:str=""):
 with DB() as s:
  actor=require(req,s,'content.manage');row=s.scalar(select(SiteContent).where(SiteContent.id==item_id).with_for_update())
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  if permanent:
   require(req,s,'content.publish')
   if row.kind not in ('leadership','faculty'):raise HTTPException(422,'Permanent deletion here is limited to leadership and faculty profiles')
   if confirm_slug!=row.slug:raise HTTPException(422,'Type the profile identifier to confirm permanent deletion')
   if req.headers.get('x-content-version')!=aware(row.updated_at).isoformat():raise HTTPException(409,'Profile changed. Reopen it before deleting')
   from .people_controls import delete_profile_records
   audit(s,actor.id,'website.profile_permanently_deleted',item_id,{'kind':row.kind,'slug':row.slug});delete_profile_records(s,row,actor.id);s.commit();return {'ok':True}
  if row.status!='draft':raise HTTPException(409,'Published or archived content must be retained; archive instead')
  audit(s,actor.id,'website.draft_delete',item_id,{'kind':row.kind,'slug':row.slug});s.delete(row);s.commit();return {'ok':True}

@router.post('/api/admin/site/media')
def upload_media(req:Request,file:UploadFile=File(...)):
 with DB() as s:require(req,s,'media.upload')
 b=file.file.read(6*1024*1024+1)
 if len(b)>6*1024*1024:raise HTTPException(413,'Image exceeds 6 MB')
 try:
  with Image.open(io.BytesIO(b)) as im:
   if im.format not in ('PNG','JPEG','WEBP'):raise HTTPException(415,'Upload PNG, JPEG or WebP images')
   if im.width*im.height>16_000_000:raise HTTPException(413,'Image dimensions too large')
   im=ImageOps.exif_transpose(im);im.thumbnail((1500,1500))
   im=im.convert('RGB');output=io.BytesIO();im.save(output,format='WEBP',quality=85,method=4)
 except (UnidentifiedImageError,ValueError,OSError):raise HTTPException(415,'Invalid image file')
 name=uuid.uuid4().hex+'.webp';dest=ROOT/'static'/'media';dest.mkdir(exist_ok=True)
 (dest/name).write_bytes(output.getvalue());storage.persist(dest/name)
 with DB() as s:
  actor=require(req,s,'media.upload');audit(s,actor.id,'website.media_upload',name,{'bytes':len(b)});s.commit()
 return {'url':'/media/'+name}

@router.post('/api/admin/site/import-homepage')
def import_homepage(req:Request):
 """One-time import of *actual* current homepage projects/people for editing.
 No sample entries. Existing CMS sections are not overwritten.
 """
 with DB() as s:
  actor=require(req,s,'content.publish')
  htmltext=(ROOT/'static'/'index.html').read_text(encoding='utf-8')
  imported={}
  for kind,old in [('leadership',baseline()['leaders']),('faculty',baseline()['advisors'])]:
   count=0
   for i,entry in enumerate(old):
    slug=entry.get('id') or 'person-'+str(i)
    if s.scalar(select(SiteContent.id).where(SiteContent.kind==kind,SiteContent.slug==slug)):continue
    photo=entry.get('photo_url','')
    if photo.startswith('data:image/webp;base64,'):
     try:
      name=uuid.uuid4().hex+'.webp';dest=ROOT/'static'/'media';dest.mkdir(exist_ok=True)
      (dest/name).write_bytes(base64.b64decode(photo.split(',',1)[1],validate=True));storage.persist(dest/name);photo='/media/'+name
     except (ValueError,TypeError):photo=''
    data=cleaned(kind,{'name':entry.get('name',''),'position':entry.get('position',''),
       'degree':entry.get('degree',''),'photo_url':photo,'display_order':entry.get('display_order',i+1)})
    row=SiteContent(id=new_id(),kind=kind,slug=slug,status='published',draft_json=json.dumps(data),published_json=json.dumps(data),updated_by=actor.id)
    s.add(row);count+=1
   imported[kind]=count
  if True:
   cards=re.findall(r'<article class="project-tile[^>]*>(.*?)</article>',htmltext,re.S)
   count=0
   for i,card in enumerate(cards):
    def field(tag,cls):
     m=re.search(r'<'+tag+r'\b[^>]*class="'+cls+r'"[^>]*>(.*?)</'+tag+r'>',card,re.S)
     return html.unescape(re.sub(r'<[^>]*>','',m.group(1))).strip() if m else ''
    name=field('h3','')
    if not name:
     m=re.search(r'<h3[^>]*>(.*?)</h3>',card,re.S)
     name=html.unescape(re.sub('<[^>]*>','',m.group(1))).strip() if m else ''
    if not name:continue
    slug=re.sub(r'[^a-z0-9]+','-',name.lower()).strip('-')
    if s.scalar(select(SiteContent.id).where(SiteContent.kind=='project',SiteContent.slug==slug)):continue
    m=re.search(r'<p>(.*?)</p>',card,re.S)
    desc=html.unescape(re.sub('<[^>]*>','',m.group(1))).strip() if m else ''
    data=cleaned('project',{'title':name,'category':field('span','project-type'),
      'status':field('span','project-state'),'description':desc,'display_order':i+1})
    s.add(SiteContent(id=new_id(),kind='project',slug=slug,status='published',draft_json=json.dumps(data),published_json=json.dumps(data),updated_by=actor.id));count+=1
   imported['project']=count
  audit(s,actor.id,'website.import_homepage','main',imported);s.commit()
  return {'imported':imported}


def canonical_people(s,section):
 rows=s.scalars(select(SiteContent).where(SiteContent.kind=='person')).all()
 if not any(json.loads(r.published_json or '{}').get(section) for r in rows) and not s.scalar(select(SiteContent.id).where(SiteContent.kind=='people_section',SiteContent.slug=='canonical-'+section)):return None
 result=[]
 for row in rows:
  d=json.loads(row.published_json or '{}')
  if row.status!='published' or not d.get(section):continue
  result.append({'id':row.id,'username':d.get('username') or row.slug,'name':d.get('name',''),'position':d.get('position',''),'degree':d.get('degree',''),'display_order':d.get('display_order',0),'published':True,'profile_url':'/people/'+row.slug,'photo_url':'/community-media/'+row.id+'/'+d['image'] if d.get('image') else d.get('photo_url','')})
 return sort(result)


@router.get('/pages/{slug}')
def public_page(slug:str):return content_page('page',slug)
@router.get('/about')
def public_about():
 try:return content_page('page','about')
 except HTTPException as exc:
  if exc.status_code!=404:raise
  from fastapi.responses import RedirectResponse
  return RedirectResponse('/#about',status_code=307)
@router.get('/divisions/{slug}')
def public_division(slug:str):return content_page('division',slug)
@router.get('/stories/{slug}')
def public_story(slug:str):return content_page('story',slug)
@router.get('/announcements/{slug}')
def public_announcement(slug:str):return content_page('announcement',slug)

def content_page(kind,slug):
 from .community import page,E,card,public_entries
 from .richtext import render_story
 with DB() as s:
  r=s.scalar(select(SiteContent).where(SiteContent.kind==kind,SiteContent.slug==slug,SiteContent.status=='published'))
  if not r:raise HTTPException(404,'Page not published')
  d=json.loads(r.published_json)
 body='<p class="eyebrow">'+E(kind)+'</p><h1>'+E(d['title'])+'</h1><p>'+E(d.get('summary',''))+'</p>'
 if d.get('image_url'):body+='<img class="portrait" src="'+E(d['image_url'])+'" alt="'+E(d['title'])+'">'
 if kind=='story' and d.get('author_name'):body+='<p>By '+E(d['author_name'])+'</p>'
 body+='<section class="text">'+render_story(d.get('body',''))+'</section>'
 if kind=='division':
  rows=[x for x in public_entries() if (x.get('division')==slug or slug in x.get('divisions',[])) and x['kind'] in ('person','project')]
  body+='<h2>People & projects</h2><div class="grid">'+''.join(card(x) for x in rows)+'</div>'
 return page(d['title'],body)

@router.get('/divisions')
def division_directory():
 with DB() as s:rows=public_items(s,'division')
 if not rows:
  from fastapi.responses import RedirectResponse
  return RedirectResponse('/#disciplines',status_code=307)
 return content_directory('division','Divisions','/divisions/')
@router.get('/stories')
def story_directory():return content_directory('story','Student stories','/stories/')
@router.get('/announcements')
def announcement_directory():return content_directory('announcement','Announcements','/announcements/')
def content_directory(kind,title,prefix):
 from .community import page,E
 with DB() as s:rows=sort(public_items(s,kind))
 return page(title,'<h1>'+E(title)+'</h1>'+('<p><a href="/share-story">Share your story ↗</a></p>' if kind=='story' else '')+'<div class="grid">'+''.join('<a class="card" href="'+prefix+E(x['slug'])+'"><div><h2>'+E(x['title'])+'</h2><p>'+E(x.get('summary',''))+'</p></div></a>' for x in rows)+'</div>'+('' if rows else '<p>Content will appear once published.</p>'))

@router.post('/api/admin/site/items/{item_id}/portrait')
def replace_portrait(item_id:str,req:Request,file:UploadFile=File(...)):
 with DB() as s:
  require(req,s,'content.manage');require(req,s,'content.publish');row=s.get(SiteContent,item_id)
  if not row or row.kind not in ('leadership','faculty'):raise HTTPException(404,'Public profile not found')
  expected=req.headers.get('x-content-version')
  if expected!=aware(row.updated_at).isoformat():raise HTTPException(409,'Profile changed. Reopen it before replacing the portrait')
 result=upload_media(req,file)
 with DB() as s:
  actor=require(req,s,'content.publish');row=s.scalar(select(SiteContent).where(SiteContent.id==item_id).with_for_update())
  if not row:raise HTTPException(404,'Public profile not found')
  if expected!=aware(row.updated_at).isoformat():raise HTTPException(409,'Profile changed during upload. Reopen it before saving')
  draft=json.loads(row.draft_json);published=json.loads(row.published_json or '{}')
  if not published:raise HTTPException(409,'Publish the initial profile draft before replacing its public portrait')
  draft['photo_url']=result['url'];published['photo_url']=result['url'];row.draft_json=json.dumps(draft);row.published_json=json.dumps(published);row.status='published';row.updated_at=utc();row.updated_by=actor.id
  audit(s,actor.id,'website.portrait_replaced',row.id,{'kind':row.kind});s.commit();return record(row)
