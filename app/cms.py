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
from PIL import Image,UnidentifiedImageError
from .models import SiteContent,utc
from .core import DB,ROOT,new_id,require,permitted,request_session,audit

router=APIRouter(tags=['website cms'])
KINDS={'project','leadership','faculty','social','stat','settings'}
FIELDS={
 'project':{'title':180,'category':85,'status':45,'description':1200,'division':80,'contributors':240,'url':500,'image_url':350,'display_order':0},
 'leadership':{'name':150,'position':130,'degree':180,'photo_url':350,'profile_url':500,'display_order':0},
 'faculty':{'name':150,'position':130,'degree':180,'photo_url':350,'profile_url':500,'display_order':0},
 'social':{'title':180,'platform':20,'url':500,'date':35,'caption':600,'image_url':350,'display_order':0},
 'stat':{'label':110,'value':60,'description':200,'display_order':0},
 'settings':{'key':55,'value':1500,'display_order':0},
}
REQUIRED={'project':'title','leadership':'name','faculty':'name','social':'title','stat':'label','settings':'key'}
SETTINGS={'about_lead','about_support','leadership_intro','faculty_intro','instagram_url','linkedin_url','projects_intro','social_intro'}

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
  value=data.get(key,0 if key=='display_order' else '')
  if key=='display_order':
   try:value=int(value)
   except (ValueError,TypeError):raise HTTPException(422,'Order must be a number')
   output[key]=max(0,min(999,value));continue
  if not isinstance(value,str):raise HTTPException(422,key+' must be text')
  value=value.strip()
  if len(value)>maxlen:raise HTTPException(422,key+' is too long')
  if key in ('photo_url','image_url'):value=secure_url(value,True)
  if key in ('url','profile_url'):value=secure_url(value)
  output[key]=clean_story(value) if key in ('description','value','caption') else value
 if not output.get(REQUIRED[kind]):raise HTTPException(422,REQUIRED[kind]+' is required')
 if kind=='settings':
  if output['key'] not in SETTINGS:raise HTTPException(422,'Unrecognised setting')
  if output['key'].endswith('_url'):output['value']=secure_url(output['value'])
 if kind=='social':
  if output['platform'] not in {'instagram','linkedin'}:raise HTTPException(422,'Choose Instagram or LinkedIn')
  if not output['url']:raise HTTPException(422,'Social post URL required')
  host=urlsplit(output['url']).hostname or ''
  if not (host==output['platform']+'.com' or host=='www.'+output['platform']+'.com'):
   raise HTTPException(422,'Post URL must match its selected platform')
 return output

def record(row):
 return {'id':row.id,'kind':row.kind,'slug':row.slug,'status':row.status,
         'draft':json.loads(row.draft_json or '{}'),'published':json.loads(row.published_json or '{}'),
         'updated_at':row.updated_at.isoformat() if row.updated_at else ''}

def public_items(s,kind):
 return [{**json.loads(r.published_json),'slug':r.slug} for r in s.scalars(select(SiteContent).where(SiteContent.kind==kind,SiteContent.status=='published')).all()]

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
  existing=s.scalar(select(SiteContent.id).where(SiteContent.kind=='leadership').limit(1))
  result=sort(public_items(s,'leadership')) if existing else fallback_people('leadership')
  return [{'id':x.get('id',str(i)),'name':x.get('name',''),'position':x.get('position',''),
           'degree':x.get('degree',''),'photo_url':x.get('photo_url',''),'display_order':x.get('display_order',i),
           'published':True} for i,x in enumerate(result)]

@router.get('/data/faculty.json')
def faculty_json():
 with DB() as s:
  canonical=canonical_people(s,'faculty')
  if canonical is not None:return canonical
  existing=s.scalar(select(SiteContent.id).where(SiteContent.kind=='faculty').limit(1))
  result=sort(public_items(s,'faculty')) if existing else fallback_people('faculty')
  return [{'id':x.get('id',str(i)),'name':x.get('name',''),'position':x.get('position',''),
           'degree':x.get('degree',''),'photo_url':x.get('photo_url',''),'display_order':x.get('display_order',i),
           'published':True} for i,x in enumerate(result)]

@router.get('/data/social.json')
def social_json():
 with DB() as s:
  posts=sort(public_items(s,'social'))
  settings={x['key']:x.get('value','') for x in public_items(s,'settings')}
  return {'posts':posts,'profiles':{'instagram':settings.get('instagram_url',''),
                                    'linkedin':settings.get('linkedin_url','')}}

@router.get('/data/events.json')
def events_json():return [] # Canonical published events are loaded through /api/events.

@router.get('/api/site/public')
def public_site():
 with DB() as s:
  kinds=('project','social','stat','settings','leadership','faculty')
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
  existing=s.scalar(select(SiteContent.id).where(SiteContent.kind==p.kind,SiteContent.slug==p.slug))
  if existing:raise HTTPException(409,'This slug already exists in this section')
  row=SiteContent(id=new_id(),kind=p.kind,slug=p.slug,draft_json=json.dumps(data),status='draft',updated_by=actor.id)
  s.add(row);audit(s,actor.id,'website.draft_create',row.id,{'kind':p.kind,'slug':p.slug});s.commit()
  return record(row)

@router.put('/api/admin/site/items/{item_id}')
def update_item(item_id:str,p:ContentIn,req:Request):
 data=cleaned(p.kind,p.data)
 with DB() as s:
  actor=require(req,s,'content.manage');row=s.get(SiteContent,item_id)
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  if row.kind!=p.kind or row.slug!=p.slug:raise HTTPException(422,'Content type and identifier cannot change')
  row.draft_json=json.dumps(data);row.updated_at=utc();row.updated_by=actor.id
  audit(s,actor.id,'website.draft_update',row.id,{'kind':p.kind,'slug':row.slug});s.commit();return record(row)

@router.post('/api/admin/site/items/{item_id}/publish')
def publish_item(item_id:str,req:Request):
 with DB() as s:
  actor=require(req,s,'content.publish');row=s.get(SiteContent,item_id)
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  data=cleaned(row.kind,json.loads(row.draft_json))
  row.published_json=json.dumps(data);row.status='published';row.updated_by=actor.id;row.updated_at=utc()
  audit(s,actor.id,'website.publish',row.id,{'kind':row.kind,'slug':row.slug});s.commit();return record(row)

@router.post('/api/admin/site/items/{item_id}/archive')
def archive_item(item_id:str,req:Request):
 with DB() as s:
  actor=require(req,s,'content.publish');row=s.get(SiteContent,item_id)
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  row.status='archived';row.updated_at=utc();audit(s,actor.id,'website.archive',row.id);s.commit()
  return record(row)

@router.delete('/api/admin/site/items/{item_id}')
def delete_draft(item_id:str,req:Request):
 with DB() as s:
  actor=require(req,s,'content.manage');row=s.get(SiteContent,item_id)
  if not row or row.kind not in KINDS:raise HTTPException(404,'Content not found')
  if row.status!='draft':raise HTTPException(409,'Published or archived content must be retained; archive instead')
  audit(s,actor.id,'website.draft_delete',item_id,{'kind':row.kind,'slug':row.slug});s.delete(row);s.commit();return {'ok':True}

@router.post('/api/admin/site/media')
async def upload_media(req:Request,file:UploadFile=File(...)):
 with DB() as s:require(req,s,'media.upload')
 b=await file.read(6*1024*1024+1)
 if len(b)>6*1024*1024:raise HTTPException(413,'Image exceeds 6 MB')
 try:
  with Image.open(io.BytesIO(b)) as im:
   if im.format not in ('PNG','JPEG','WEBP'):raise HTTPException(415,'Upload PNG, JPEG or WebP images')
   if im.width*im.height>16_000_000:raise HTTPException(413,'Image dimensions too large')
   im.thumbnail((1500,1500))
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
   if s.scalar(select(SiteContent.id).where(SiteContent.kind==kind).limit(1)):continue
   count=0
   for i,entry in enumerate(old):
    slug=entry.get('id') or 'person-'+str(i)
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
  if not s.scalar(select(SiteContent.id).where(SiteContent.kind=='project').limit(1)):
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
 if not any(json.loads(r.published_json or '{}').get(section) for r in rows):return None
 result=[]
 for row in rows:
  d=json.loads(row.published_json or '{}')
  if row.status!='published' or not d.get(section):continue
  result.append({'id':row.id,'name':d.get('name',''),'position':d.get('position',''),'degree':d.get('degree',''),'display_order':d.get('display_order',0),'published':True,'profile_url':'/people/'+row.slug,'photo_url':'/community-media/'+row.id+'/'+d['image'] if d.get('image') else ''})
 return sort(result)
