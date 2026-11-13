"""Reusable video library: allowlisted embeds and validated private Cloudinary uploads."""
import os,re,json,tempfile,time,io,math
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from fastapi import APIRouter,Request,HTTPException,UploadFile,File
from fastapi.responses import StreamingResponse,Response,FileResponse
from pydantic import BaseModel,Field
from sqlalchemy import select
from PIL import Image,ImageOps,UnidentifiedImageError
from .core import DB,ROOT,require,request_session,permitted,new_id,audit,aware
from .models import SiteContent,Event,utc
from . import storage
router=APIRouter(tags=['video library'])
def video_actor(req,s,publish=False):
 from .core import request_session,require_csrf
 u,t=request_session(req,s)
 if not u:raise HTTPException(401,'Staff login required')
 require_csrf(req,s,t)
 if not (permitted(s,u.id,'videos.publish' if publish else 'videos.manage') or permitted(s,u.id,'content.publish' if publish else 'content.manage')):raise HTTPException(403,'Video permission required')
 return u

def provider(url):
 if not url:return {'provider':'upload','url':'','embed':''}
 try:
  u=urlsplit(url);port=u.port
 except ValueError:raise HTTPException(422,'Invalid video URL')
 if u.scheme!='https' or not u.hostname or u.username or u.password or port not in (None,443):raise HTTPException(422,'Use an HTTPS video URL')
 host=u.hostname.lower();parts=u.path.strip('/').split('/');id=''
 if host in ('youtube.com','www.youtube.com','m.youtube.com','youtu.be'):
  id=parts[0] if host=='youtu.be' else parts[1] if len(parts)>1 and parts[0] in ('shorts','embed','live') else parse_qs(u.query).get('v',[''])[0]
  if not re.fullmatch(r'[A-Za-z0-9_-]{11}',id):raise HTTPException(422,'Invalid YouTube video URL')
  return {'provider':'youtube','url':'https://www.youtube.com/watch?v='+id,'embed':'https://www.youtube-nocookie.com/embed/'+id+'?playsinline=1&autoplay=0','aspect':'9/16' if parts[0]=='shorts' else '16/9'}
 if host in ('vimeo.com','www.vimeo.com','player.vimeo.com'):
  match=re.search(r'(?:^|/)(\d+)(?:/([a-f0-9]+))?/?$',u.path)
  if not match:raise HTTPException(422,'Use a numeric Vimeo video URL')
  token=match.group(2) or parse_qs(u.query).get('h',[''])[0]
  if token and not re.fullmatch('[a-f0-9]+',token):raise HTTPException(422,'Invalid Vimeo privacy hash')
  return {'provider':'vimeo','url':url,'embed':'https://player.vimeo.com/video/'+match.group(1)+'?autoplay=0'+('&h='+token if token else '')}
 if host in ('instagram.com','www.instagram.com') and len(parts)>=2 and parts[0] in ('p','reel','reels') and re.fullmatch('[A-Za-z0-9_-]+',parts[1]):
  canonical='https://www.instagram.com/'+('p' if parts[0]=='p' else 'reel')+'/'+parts[1]+'/'
  return {'provider':'instagram','url':canonical,'embed':canonical}
 allowed={x.strip().lower() for x in os.getenv('VIDEO_DIRECT_HOSTS','res.cloudinary.com').split(',') if x.strip()}
 if host in allowed and u.path.lower().endswith(('.mp4','.webm')):return {'provider':'direct','url':url,'embed':url}
 raise HTTPException(422,'Supported providers: YouTube, Vimeo, Instagram, or approved MP4/WebM hosts')
def limits():
 try:mb=int(os.getenv('VIDEO_MAX_MB','50'));seconds=int(os.getenv('VIDEO_MAX_SECONDS','600'))
 except ValueError:raise HTTPException(503,'Video upload limits are invalid in server configuration')
 if not 1<=mb<=500 or not 1<=seconds<=86400:raise HTTPException(503,'Video upload limits are outside the supported range')
 return mb,seconds

class VideoIn(BaseModel):
 title:str=Field(min_length=1,max_length=180)
 description:str=Field(default='',max_length=4000)
 url:str=Field(default='',max_length=2000)
 targets:list[str]=Field(default_factory=list,max_length=50)
 featured:bool=False
 consent:bool=False
 visibility:str='public'
 display_order:int=Field(default=0,ge=0,le=9999)
 aspect:str='16/9'
 transcript:str=Field(default='',max_length=50000)
 captions:str=Field(default='',max_length=100000)
 caption_language:str=Field(default='en',pattern=r'^[a-z]{2,3}(?:-[A-Z]{2})?$')
def clean(p):
 d=p.model_dump();d.update(provider(p.url))
 if p.visibility not in ('public','staff'):raise HTTPException(422,'Invalid visibility')
 if p.aspect not in ('16/9','9/16','1/1','4/3'):raise HTTPException(422,'Invalid aspect ratio')
 if p.captions and (not p.captions.lstrip().startswith('WEBVTT') or '<script' in p.captions.lower()):raise HTTPException(422,'Captions must be WebVTT text')
 if any(not re.fullmatch(r'(?:home|gallery)|(?:event|person|project|page|division|story|announcement):[a-z0-9]+(?:-[a-z0-9]+)*',t) for t in p.targets):raise HTTPException(422,'Invalid page assignment')
 return d
def row(s,id):
 r=s.scalar(select(SiteContent).where(SiteContent.id==id).with_for_update())
 if not r or r.kind!='video':raise HTTPException(404,'Video not found')
 return r
def record(r):return {'id':r.id,'status':r.status,'draft':json.loads(r.draft_json),'updated_at':aware(r.updated_at).isoformat()}
@router.get('/api/admin/videos')
def admin_list(req:Request):
 with DB() as s:
  video_actor(req,s)
  return {'items':[record(r) for r in s.scalars(select(SiteContent).where(SiteContent.kind=='video')).all()],'max_mb':limits()[0],'max_seconds':limits()[1]}
@router.post('/api/admin/videos')
def create(p:VideoIn,req:Request):
 d=clean(p)
 with DB() as s:
  u=video_actor(req,s);id=new_id();r=SiteContent(id=id,kind='video',slug=id,status='draft',draft_json=json.dumps(d),updated_by=u.id);s.add(r);audit(s,u.id,'video.create',id,{});s.commit();return record(r)
@router.put('/api/admin/videos/{id}')
def update(id:str,p:VideoIn,req:Request):
 d=clean(p)
 with DB() as s:
  u=video_actor(req,s);r=row(s,id);old=json.loads(r.draft_json)
  for key in ('asset','duration','format','poster'):d[key]=old.get(key)
  d['review_state']='draft'
  r.draft_json=json.dumps(d);r.updated_at=utc();audit(s,u.id,'video.edit',id,{});s.commit();return record(r)
@router.post('/api/admin/videos/{id}/publish')
def publish(id:str,req:Request):
 with DB() as s:
  u=video_actor(req,s,True);r=row(s,id)
  if req.headers.get('x-content-version') and req.headers['x-content-version']!=aware(r.updated_at).isoformat():raise HTTPException(409,'This draft changed. Reopen it before publishing.')
  d=json.loads(r.draft_json)
  from .core import approve_publication
  approve_publication(s,u,r.id,d)
  if not d.get('consent') or not d.get('targets'):raise HTTPException(422,'Confirm recording permission and assign at least one page')
  if d['provider']=='upload' and not d.get('asset'):raise HTTPException(422,'Upload a video first')
  for target in d['targets']:
   if ':' not in target:continue
   kind,slug=target.split(':',1)
   exists=s.scalar(select(Event.id).where(Event.slug==slug)) if kind=='event' else s.scalar(select(SiteContent.id).where(SiteContent.kind==kind,SiteContent.slug==slug))
   if not exists:raise HTTPException(422,'Assigned page does not exist: '+target)
  d['review_state']='approved';r.draft_json=json.dumps(d)
  r.published_json=r.draft_json;r.status='published';audit(s,u.id,'video.publish',id,{});s.commit();return record(r)
@router.post('/api/admin/videos/{id}/archive')
def archive(id:str,req:Request):
 with DB() as s:
  u=video_actor(req,s,True);r=row(s,id);r.status='archived';audit(s,u.id,'video.archive',id,{});s.commit();return {'ok':True}
@router.delete('/api/admin/videos/{id}')
def delete(id:str,req:Request):
 with DB() as s:
  u=video_actor(req,s);r=row(s,id)
  if r.status!='draft':raise HTTPException(409,'Unpublish previously published videos to preserve history')
  d=json.loads(r.draft_json)
  if d.get('asset'):
   import cloudinary.uploader
   try:cloudinary.uploader.destroy(d['asset'],resource_type='video',type='authenticated',invalidate=True)
   except Exception:raise HTTPException(503,'Storage deletion failed; retry')
  s.delete(r);audit(s,u.id,'video.delete',id,{});s.commit();return {'ok':True}
@router.post('/api/admin/videos/{id}/upload')
def upload(id:str,req:Request,file:UploadFile=File(...)):
 with DB() as s:video_actor(req,s);row(s,id)
 if not os.getenv('CLOUDINARY_URL'):raise HTTPException(503,'Configure Cloudinary before uploading video')
 max_mb,max_seconds=limits();limit=max_mb*1024*1024
 ext=Path(file.filename or '').suffix.lower()
 if ext not in ('.mp4','.webm'):raise HTTPException(415,'Upload MP4 or WebM')
 path=None
 try:
  with tempfile.NamedTemporaryFile(suffix=ext,delete=False) as tmp:
   path=Path(tmp.name);size=0;head=file.file.read(32)
   if ext=='.mp4' and head[4:8]!=b'ftyp' or ext=='.webm' and head[:4]!=b'\x1aE\xdf\xa3':raise HTTPException(415,'File content does not match the video format')
   tmp.write(head);size=len(head)
   while chunk:=file.file.read(1024*1024):
    size+=len(chunk)
    if size>limit:raise HTTPException(413,'Video exceeds upload size limit')
    tmp.write(chunk)
  import cloudinary.uploader
  asset=storage.public_id(ROOT/'data'/'videos'/id/new_id())
  try:result=cloudinary.uploader.upload(str(path),resource_type='video',type='authenticated',public_id=asset,overwrite=False,timeout=120,eager=[{'width':640,'crop':'limit','start_offset':'0','format':'jpg'}])
  except Exception:raise HTTPException(503,'Video processing failed; check Cloudinary configuration and limits')
  try:duration=float(result.get('duration') or 0)
  except (ValueError,TypeError):duration=0
  if result.get('resource_type')!='video' or result.get('format') not in ('mp4','webm') or not math.isfinite(duration) or not 0<duration<=max_seconds:
   cloudinary.uploader.destroy(asset,resource_type='video',type='authenticated');raise HTTPException(422,'Unsupported video or duration exceeds the configured limit')
  with DB() as s:
   u=video_actor(req,s);r=row(s,id);d=json.loads(r.draft_json);d.update(asset=asset,duration=result['duration'],format=result['format'],provider='upload',url='',embed='');d['review_state']='draft';r.draft_json=json.dumps(d);r.updated_at=utc();audit(s,u.id,'video.upload',id,{'bytes':size});s.commit();return record(r)
 finally:
  if path:path.unlink(missing_ok=True)
  file.file.close()
@router.post('/api/admin/videos/{id}/poster')
def poster(id:str,req:Request,file:UploadFile=File(...)):
 with DB() as s:video_actor(req,s);row(s,id)
 raw=file.file.read(6*1024*1024+1)
 if len(raw)>6*1024*1024:raise HTTPException(413,'Poster exceeds 6 MB')
 try:
  with Image.open(io.BytesIO(raw)) as im:
   if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>16_000_000:raise ValueError()
   im=ImageOps.exif_transpose(im);im.thumbnail((1600,1600));out=io.BytesIO();im.convert('RGB').save(out,format='WEBP',quality=85)
 except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError):raise HTTPException(415,'Invalid poster image')
 name=new_id()+'.webp';path=ROOT/'data'/'video-posters'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(out.getvalue());storage.persist(path)
 with DB() as s:
  u=video_actor(req,s);r=row(s,id);d=json.loads(r.draft_json);d['poster']=name;d['review_state']='draft';r.draft_json=json.dumps(d);r.updated_at=utc();audit(s,u.id,'video.poster',id,{});s.commit();return record(r)

def public_target(s,t):
 if t in ('home','gallery'):return True
 kind,slug=t.split(':',1)
 if kind=='event':
  e=s.scalar(select(Event).where(Event.slug==slug));return bool(e and (e.status=='published' or e.status=='archived' and e.published_at) and e.visibility=='public')
 return bool(s.scalar(select(SiteContent.id).where(SiteContent.kind==kind,SiteContent.slug==slug,SiteContent.status=='published')))
def accessible(s,r,req,preview=False):
 u,t=request_session(req,s)
 if preview:
  if not u or not (permitted(s,u.id,'content.manage') or permitted(s,u.id,'videos.manage') or permitted(s,u.id,'content.publish') or permitted(s,u.id,'videos.publish')):raise HTTPException(403)
  return json.loads(r.draft_json)
 d=json.loads(r.published_json or '{}')
 if r.status!='published' or not any(public_target(s,t) for t in d.get('targets',[])):raise HTTPException(404)
 if d.get('visibility')=='staff' and not u:raise HTTPException(404)
 return d
def public_data(r,d,preview=False):
 suffix='?preview=true' if preview else ''
 return {**{k:d.get(k) for k in ('title','description','provider','url','embed','aspect','transcript','caption_language','featured','display_order')},'id':r.id,'source':'/api/videos/'+r.id+'/stream'+suffix if d.get('provider')=='upload' else d.get('url'),'poster':'/api/videos/'+r.id+'/poster'+suffix if d.get('poster') or d.get('asset') else '', 'captions':'/api/videos/'+r.id+'/captions'+suffix if d.get('captions') else ''}
@router.get('/api/videos')
def listing(req:Request,target:str='home'):
 with DB() as s:
  if not re.fullmatch(r'(?:home|gallery)|(?:event|person|project|page|division|story|announcement):[a-z0-9]+(?:-[a-z0-9]+)*',target):raise HTTPException(422)
  if not public_target(s,target):return []
  result=[]
  for r in s.scalars(select(SiteContent).where(SiteContent.kind=='video',SiteContent.status=='published')).all():
   try:d=accessible(s,r,req)
   except HTTPException:continue
   if target in d.get('targets',[]):result.append(public_data(r,d))
  return sorted(result,key=lambda d:(not d.get('featured',False),d.get('display_order',0)))
@router.get('/api/admin/videos/{id}/preview')
def preview(id:str,req:Request):
 with DB() as s:r=row(s,id);return public_data(r,accessible(s,r,req,True),True)
@router.get('/api/videos/{id}/captions')
def captions(id:str,req:Request,preview:bool=False):
 with DB() as s:d=accessible(s,row(s,id),req,preview)
 return Response(d.get('captions',''),media_type='text/vtt',headers={'Cache-Control':'no-store'})
@router.get('/api/videos/{id}/poster')
def get_poster(id:str,req:Request,preview:bool=False):
 with DB() as s:d=accessible(s,row(s,id),req,preview)
 if d.get('poster'):return FileResponse(storage.local_path(ROOT/'data'/'video-posters'/d['poster']),media_type='image/webp',headers={'Cache-Control':'no-store'})
 if not d.get('asset'):raise HTTPException(404)
 import cloudinary.utils
 url=cloudinary.utils.cloudinary_url(d['asset'],resource_type='video',type='authenticated',sign_url=True,secure=True,format='jpg',width=640,crop='limit',start_offset='0')[0]
 return proxy(url,req,'image/jpeg')
@router.get('/api/videos/{id}/stream')
def stream(id:str,req:Request,preview:bool=False):
 with DB() as s:d=accessible(s,row(s,id),req,preview)
 if d.get('provider')!='upload' or not d.get('asset'):raise HTTPException(404)
 import cloudinary.utils
 url=cloudinary.utils.cloudinary_url(d['asset'],resource_type='video',type='authenticated',sign_url=True,secure=True,format=d['format'])[0]
 return proxy(url,req,'video/'+d['format'])
def proxy(url,req,mime):
 import httpx
 headers={};byte_range=req.headers.get('range','')
 if byte_range:
  if not re.fullmatch(r'bytes=\d*-\d*',byte_range):raise HTTPException(416)
  headers['Range']=byte_range
 client=httpx.Client(timeout=30)
 try:
  response=client.send(client.build_request('GET',url,headers=headers),stream=True)
  if response.status_code not in (200,206):response.close();client.close();raise HTTPException(503,'Video temporarily unavailable')
 except HTTPException:raise
 except Exception:client.close();raise HTTPException(503,'Video temporarily unavailable')
 def chunks():
  try:yield from response.iter_bytes(256*1024)
  finally:response.close();client.close()
 output={'Cache-Control':'no-store','Accept-Ranges':'bytes'}
 for key in ('content-length','content-range'):
  if key in response.headers:output[key]=response.headers[key]
 return StreamingResponse(chunks(),status_code=response.status_code,media_type=mime,headers=output)
