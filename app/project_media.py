"""Project screenshots remain draft-only until the project is published."""
import io,json,uuid
from fastapi import UploadFile,File,Form,Request,HTTPException
from pydantic import BaseModel,Field
from PIL import Image,ImageOps,UnidentifiedImageError
from .community import router,actor,getrow,allowed,manageable
from .core import DB,ROOT,audit
from .models import utc
from . import storage

def names(data):
 return {x.get('file') for x in data.get('project_images',[]) if isinstance(x,dict)}

def editable(s,req,id):
 u=actor(req,s);row=getrow(s,id)
 if row.kind!='project':raise HTTPException(422,'Choose a project')
 if not allowed(s,u,row):raise HTTPException(403,'Permission denied')
 return u,row,json.loads(row.draft_json)

def saved(s,u,row,data,action):
 data['review_state']='draft';row.draft_json=json.dumps(data);row.updated_at=utc();row.updated_by=u.id
 audit(s,u.id,action,row.id,{});s.commit();return manageable(s,u,row)

@router.post('/api/admin/community/{id}/project-images')
def upload_project_image(id:str,req:Request,file:UploadFile=File(...),alt:str=Form(''),caption:str=Form('')):
 if len(alt)>300 or len(caption)>1200:raise HTTPException(422,'Image description is too long')
 with DB() as s:
  u,row,d=editable(s,req,id)
  if len(d.get('project_images',[]))>=20:raise HTTPException(422,'A project can contain up to 20 screenshots')
 raw=file.file.read(6*1024*1024+1)
 if len(raw)>6*1024*1024:raise HTTPException(413,'Maximum image size is 6 MB')
 try:
  with Image.open(io.BytesIO(raw)) as im:
   if im.format not in ('JPEG','PNG','WEBP'):raise HTTPException(415,'Use JPEG, PNG or WebP')
   if im.width*im.height>16_000_000:raise HTTPException(413,'Maximum image size is 16 megapixels')
   im=ImageOps.exif_transpose(im);im.thumbnail((2000,2000));output=io.BytesIO();im.convert('RGB').save(output,format='WEBP',quality=87)
 except (UnidentifiedImageError,ValueError,OSError,Image.DecompressionBombError):raise HTTPException(415,'Invalid image')
 name=uuid.uuid4().hex+'.webp';path=ROOT/'data'/'community'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(output.getvalue());storage.persist(path)
 with DB() as s:
  u,row,d=editable(s,req,id);images=d.setdefault('project_images',[])
  if len(images)>=20:raise HTTPException(422,'A project can contain up to 20 screenshots')
  images.append({'id':uuid.uuid4().hex,'file':name,'alt':alt.strip() or d['title']+' — screenshot '+str(len(images)+1),'caption':caption.strip()})
  return saved(s,u,row,d,'project.image_uploaded')

class ImageDetails(BaseModel):
 alt:str=Field(min_length=1,max_length=300)
 caption:str=Field(default='',max_length=1200)
@router.put('/api/admin/community/{id}/project-images/{image_id}')
def edit_project_image(id:str,image_id:str,p:ImageDetails,req:Request):
 with DB() as s:
  u,row,d=editable(s,req,id);image=next((x for x in d.get('project_images',[]) if x['id']==image_id),None)
  if not image:raise HTTPException(404,'Image not found')
  if not p.alt.strip():raise HTTPException(422,'Add alternative text')
  image.update(alt=p.alt.strip(),caption=p.caption.strip());return saved(s,u,row,d,'project.image_details')

class ImageOrder(BaseModel):
 ids:list[str]=Field(max_length=20)
@router.post('/api/admin/community/{id}/project-images/order')
def order_project_images(id:str,p:ImageOrder,req:Request):
 with DB() as s:
  u,row,d=editable(s,req,id);images={x['id']:x for x in d.get('project_images',[])}
  if len(set(p.ids))!=len(p.ids) or set(p.ids)!=set(images):raise HTTPException(409,'The image collection changed. Reopen the project and try again')
  d['project_images']=[images[x] for x in p.ids];return saved(s,u,row,d,'project.images_reordered')
@router.delete('/api/admin/community/{id}/project-images/{image_id}')
def remove_project_image(id:str,image_id:str,req:Request):
 with DB() as s:
  u,row,d=editable(s,req,id);images=d.get('project_images',[])
  if not any(x['id']==image_id for x in images):raise HTTPException(404,'Image not found')
  # Retain the stored file for the current published version and revision history.
  d['project_images']=[x for x in images if x['id']!=image_id];return saved(s,u,row,d,'project.image_removed')
