"""Private certificate templates, PDF personalised drafts, approval, verification, revocation."""
from . import storage
import hashlib,hmac,io,os,secrets,time,json,re
import qrcode
from datetime import timedelta,datetime,timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from fastapi import APIRouter,File,Form,HTTPException,Request,UploadFile
from fastapi.responses import StreamingResponse,FileResponse
from PIL import Image
from reportlab.pdfgen import canvas
from sqlalchemy import select,delete
from .core import DB,ROOT,PUB,hid,new_id,utc,enqueue,audit,permitted
from .models import Event,Registration,Certificate,CertificateTemplate,CertificateFieldLayout,CertificateFieldValues,CertificateIssuedArchive
from .public import event_or_404
from .admin import event_access
router=APIRouter(prefix='/api',tags=['certificates'])
PRIVATE=ROOT/'data'/'certificates';PRIVATE.mkdir(parents=True,exist_ok=True)

def checked(e,r):return r.event_id==e.id and r.checked_in_at is not None and r.status=='checked_in'
@router.post('/admin/events/{slug}/certificate-template')
async def upload_template(slug:str,req:Request,file:UploadFile=File(...),name_y:int=Form(52)):
 if name_y<15 or name_y>85:raise HTTPException(400,'Name placement must be between 15% and 85%')
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'certificates.draft')
  raw=await file.read(8*1024*1024+1)
  if len(raw)>8*1024*1024:raise HTTPException(413,'Certificate template exceeds 8MB')
  try:
   if raw.startswith(b'%PDF'):
    try:
     import fitz
    except ImportError:raise HTTPException(503,'PDF template support requires PyMuPDF')
    doc=fitz.open(stream=raw,filetype='pdf')
    if len(doc)!=1:raise ValueError('One-page certificate only')
    px=doc[0].get_pixmap(matrix=fitz.Matrix(2,2),alpha=False);img=Image.open(io.BytesIO(px.tobytes('png')))
   else:img=Image.open(io.BytesIO(raw))
   img.verify();img=Image.open(io.BytesIO(raw)) if not raw.startswith(b'%PDF') else img
   img.thumbnail((3000,2400));img=img.convert('RGB')
  except HTTPException:raise
  except Exception:raise HTTPException(400,'Please upload a valid one-page PDF, PNG or JPEG')
  freeze_issued(s,e.id)
  path=PRIVATE/(new_id()+'.png');img.save(path,format='PNG');storage.persist(path)
  t=s.get(CertificateTemplate,e.id)
  if not t:t=CertificateTemplate(event_id=e.id,filename=file.filename or 'certificate',path=str(path),name_y=name_y);s.add(t)
  else:
   old=Path(t.path);t.filename=file.filename or 'certificate';t.path=str(path);t.name_y=name_y
   # Retain previous artwork for audit/recovery; lifecycle cleanup is explicit.
  audit(s,actor.id,'certificate.template_uploaded',slug,{'filename':t.filename,'name_y':name_y});s.commit()
  return {'ok':True,'filename':t.filename,'name_y':t.name_y}

FONTS={'Helvetica','Helvetica-Bold','Helvetica-Oblique','Times-Roman','Times-Bold','Times-Italic','Courier','Courier-Bold'}
SOURCES={'participant_name','event_title','event_date','event_time','team_name','round','certificate_category','custom'}
DEFAULT_LAYOUT=[{'key':'participant_name','label':'Participant name','source':'participant_name','x':50,'y':52,'size':46,'font':'Helvetica-Bold','color':'#142735','align':'center'}]

def layout_for(s,event_id):
 doc=s.get(CertificateFieldLayout,event_id)
 if not doc:return [dict(f) for f in DEFAULT_LAYOUT]
 try:return json.loads(doc.fields_json)
 except Exception:return [dict(f) for f in DEFAULT_LAYOUT]

def cert_values(s,code):
 row=s.get(CertificateFieldValues,code)
 try:return json.loads(row.values_json) if row else {}
 except Exception:return {}

def render_field_value(f,e,r,c,values):
 source=f['source'];key=f['key']
 if source=='participant_name':return r.name
 if source=='event_title':return e.title
 if source=='certificate_category':return c.kind
 if source in ('event_date','event_time'):
  try:
   dt=datetime.fromisoformat(e.start.replace('Z','+00:00'))
   if dt.tzinfo is None:dt=dt.replace(tzinfo=ZoneInfo('Asia/Kolkata'))
   local=dt.astimezone(ZoneInfo('Asia/Kolkata'))
   return local.strftime('%d %B %Y' if source=='event_date' else '%I:%M %p IST')
  except Exception:return e.start
 if source=='team_name':return str(values.get('team_name') or values.get(key) or '')
 if source=='round':return str(values.get('round') or values.get(key) or '')
 return str(values.get(key) or '')

def generate_pdf(s,c:Certificate,for_issuance=False):
 from reportlab.pdfbase.pdfmetrics import stringWidth
 from reportlab.lib.colors import HexColor
 e=s.get(Event,c.event_id);r=s.get(Registration,c.reference);t=s.get(CertificateTemplate,c.event_id)
 if not t or not storage.exists(t.path):raise HTTPException(409,'Upload a certificate template first')
 img=Image.open(storage.local_path(t.path));w,h=img.size
 buf=io.BytesIO();p=canvas.Canvas(buf,pagesize=(w,h));p.drawImage(str(storage.local_path(t.path)),0,0,w,h)
 values=cert_values(s,c.code)
 for f in layout_for(s,e.id):
  text=render_field_value(f,e,r,c,values)
  if not text:continue
  font=f.get('font','Helvetica-Bold')
  if font not in FONTS:font='Helvetica-Bold'
  size=min(120,max(8,int(f.get('size',36))))
  if len(text)>300:text=text[:300]
  while size>8 and stringWidth(text,font,size)>w*.9:size-=1
  try:p.setFillColor(HexColor(f.get('color','#142735')))
  except Exception:p.setFillColor(HexColor('#142735'))
  p.setFont(font,size)
  x=w*float(f.get('x',50))/100;y=h*(100-float(f.get('y',52)))/100
  align=f.get('align','center')
  if align=='left':p.drawString(x,y,text)
  elif align=='right':p.drawRightString(x,y,text)
  else:p.drawCentredString(x,y,text)
 p.setFillColorRGB(.25,.29,.34);p.setFont('Helvetica',min(22,max(11,int(w/65))))
 p.drawCentredString(w/2,max(15,h*.07),f'Certificate ID: {c.code}  |  Verify: {PUB}/certificates/verify/{c.code}')
 url=f'{PUB}/certificates/verify/{c.code}'
 qr=qrcode.make(url).convert('RGB');qbuf=io.BytesIO();qr.save(qbuf,'PNG');qbuf.seek(0)
 from reportlab.lib.utils import ImageReader
 qsize=min(116,max(70,int(w*.09)))
 p.drawImage(ImageReader(qbuf),w-qsize-28,28,qsize,qsize)
 if c.status=='draft' and not for_issuance:
  p.setFillColorRGB(.8,.28,.28);p.setFont('Helvetica-Bold',26);p.drawCentredString(w/2,h*.18,'DRAFT — NOT VALID')
 elif c.status=='revoked':
  p.setFillColorRGB(.8,.28,.28);p.setFont('Helvetica-Bold',26);p.drawCentredString(w/2,h*.18,'REVOKED — NOT VALID')
 p.showPage();p.save();buf.seek(0);return buf

def freeze_issued(s,event_id):
 """Freeze older issued PDFs before changing designs or layout; issued docs stay immutable."""
 old=s.scalars(select(Certificate).where(Certificate.event_id==event_id,Certificate.status=='issued')).all()
 for c in old:
  if s.get(CertificateIssuedArchive,c.code):continue
  try:
   pdf=generate_pdf(s,c,for_issuance=True)
   path=PRIVATE/(new_id()+'.pdf');path.write_bytes(pdf.getvalue());storage.persist(path)
   s.add(CertificateIssuedArchive(code=c.code,pdf_path=str(path)))
  except HTTPException:raise

from pydantic import BaseModel,Field
class LayoutIn(BaseModel):
 fields:list[dict]=Field(min_length=1,max_length=18)

def validate_layout(fields):
 result=[];keys=set()
 for idx,f in enumerate(fields):
  key=str(f.get('key','')).strip().lower()
  if not re.fullmatch(r'[a-z][a-z0-9_]{0,39}',key) or key in keys:raise HTTPException(400,f'Field {idx+1} needs a unique identifier (letters, digits and underscores)')
  source=str(f.get('source','custom'))
  if source not in SOURCES:raise HTTPException(400,'Unknown field source')
  try:x=float(f.get('x',50));y=float(f.get('y',50));size=int(f.get('size',32))
  except (ValueError,TypeError):raise HTTPException(400,'Invalid coordinates or font size')
  if not 2<=x<=98 or not 2<=y<=98 or not 8<=size<=120:raise HTTPException(400,'Position or font size outside supported bounds')
  font=str(f.get('font','Helvetica'))
  color=str(f.get('color','#142735'))
  align=str(f.get('align','center'))
  if font not in FONTS or not re.fullmatch(r'#[0-9A-Fa-f]{6}',color) or align not in ('left','center','right'):
   raise HTTPException(400,'Invalid font, text colour or alignment')
  keys.add(key)
  result.append({'key':key,'label':str(f.get('label',key))[:80],'source':source,'x':x,'y':y,'size':size,'font':font,'color':color,'align':align})
 return result

@router.put('/admin/events/{slug}/certificate-fields')
def set_fields(slug:str,p:LayoutIn,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'certificates.draft')
  layout=validate_layout(p.fields)
  freeze_issued(s,e.id)
  row=s.get(CertificateFieldLayout,e.id)
  if not row:s.add(CertificateFieldLayout(event_id=e.id,fields_json=json.dumps(layout)))
  else:row.fields_json=json.dumps(layout)
  audit(s,actor.id,'certificate.layout_changed',slug,{'field_keys':[f['key'] for f in layout]})
  s.commit();return {'ok':True,'fields':layout}

@router.get('/admin/events/{slug}/certificate-template/preview')
def artwork_preview(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);event_access(req,s,e,'certificates.draft')
  t=s.get(CertificateTemplate,e.id)
  if not t or not storage.exists(t.path):raise HTTPException(404,'Upload artwork first')
  return FileResponse(storage.local_path(t.path),media_type='image/png',headers={'Cache-Control':'private, no-store'})

def download_token(code,expires):return str(expires)+'.'+hid('cert:'+code+':'+str(expires))
def token_valid(code,token):
 try:expires,sig=token.split('.',1);return int(expires)>time.time() and hmac.compare_digest(sig,hid('cert:'+code+':'+expires))
 except Exception:return False
@router.get('/admin/events/{slug}/certificates')
def list_certs(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'certificates.draft')
  template=s.get(CertificateTemplate,e.id)
  certs=s.scalars(select(Certificate).where(Certificate.event_id==e.id)).all()
  attendees=s.scalars(select(Registration).where(Registration.event_id==e.id,Registration.status=='checked_in',Registration.checked_in_at.is_not(None)).order_by(Registration.name,Registration.reference)).all()
  return {'checked_in':[{'reference':r.reference,'name':r.name,'checked_in_at':r.checked_in_at.isoformat()} for r in attendees],
   'can_issue':any(permitted(s,actor.id,'certificates.issue',k,v) for k,v in [('society','*'),('division',e.division),('event',e.slug)]),
   'template':{'filename':template.filename,'name_y':template.name_y} if template else None,
   'fields':layout_for(s,e.id),
   'certificates':[{'code':c.code,'reference':c.reference,'kind':c.kind,'status':c.status,'name':s.get(Registration,c.reference).name} for c in certs]}
from pydantic import BaseModel,Field
class DraftIn(BaseModel):
 reference:str;kind:str=Field(default='Participation',max_length=50)
 values:dict[str,str]=Field(default_factory=dict)
@router.post('/admin/events/{slug}/certificates/draft')
def draft(slug:str,p:DraftIn,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'certificates.draft');r=s.get(Registration,p.reference)
  if not r or not checked(e,r):raise HTTPException(409,'This attendee has not completed verified check-in for this event')
  if not s.get(CertificateTemplate,e.id):raise HTTPException(409,'Upload certificate artwork first')
  existing=s.scalar(select(Certificate).where(Certificate.reference==r.reference,Certificate.kind==p.kind))
  if existing:return {'code':existing.code,'status':existing.status}
  code='IC-CERT-'+secrets.token_hex(8).upper();c=Certificate(id=new_id(),event_id=e.id,reference=r.reference,kind=p.kind,status='draft',code=code)
  extra={str(k):str(v)[:300] for k,v in p.values.items() if re.fullmatch(r'[a-z][a-z0-9_]{0,39}',str(k))}
  if len(extra)>24:raise HTTPException(400,'Too many certificate values')
  s.add(c);s.flush();s.add(CertificateFieldValues(code=code,values_json=json.dumps(extra)))
  audit(s,actor.id,'certificate.drafted',code,{'reference':r.reference,'value_fields':list(extra)})
  s.commit();return {'code':code,'status':'draft'}
@router.get('/admin/certificates/{code}/preview')
def preview(code:str,req:Request):
 with DB() as s:
  cert=s.scalar(select(Certificate).where(Certificate.code==code))
  if not cert:raise HTTPException(404,'Certificate not found')
  e=s.get(Event,cert.event_id);event_access(req,s,e,'certificates.draft')
  frozen=s.get(CertificateIssuedArchive,code)
  if frozen and storage.exists(frozen.pdf_path) and cert.status=='issued':return FileResponse(storage.local_path(frozen.pdf_path),media_type='application/pdf',headers={'Cache-Control':'no-store'})
  return StreamingResponse(generate_pdf(s,cert),media_type='application/pdf',headers={'Content-Disposition':f'inline; filename="{code}.pdf"','Cache-Control':'no-store'})
@router.post('/admin/certificates/{code}/issue')
def issue(code:str,req:Request):
 with DB() as s:
  c=s.scalar(select(Certificate).where(Certificate.code==code).with_for_update())
  if not c:raise HTTPException(404,'Certificate not found')
  e=s.get(Event,c.event_id);actor=event_access(req,s,e,'certificates.issue')
  if c.status!='draft':raise HTTPException(409,'Only draft certificates can be issued')
  if not checked(e,s.get(Registration,c.reference)):raise HTTPException(409,'This attendee no longer has a valid check-in')
  final_pdf=generate_pdf(s,c,for_issuance=True)
  path=PRIVATE/(new_id()+'.pdf');path.write_bytes(final_pdf.getvalue());storage.persist(path)
  s.add(CertificateIssuedArchive(code=c.code,pdf_path=str(path)))
  c.status='issued';c.issued_at=utc();r=s.get(Registration,c.reference)
  url=PUB+'/api/certificates/download/'+c.code+'?token='+download_token(c.code,int(time.time()+30*86400))
  enqueue(s,r.email,'Your Innovation Circuit certificate',f'Hello {r.name},\n\nYour {c.kind} certificate for {e.title} has been issued.\nSecure download link (valid 30 days):\n{url}\n\nCertificate code: {c.code}\nThis message is for the intended recipient only.')
  audit(s,actor.id,'certificate.issued',code);s.commit();return {'code':code,'status':'issued','email':'queued'}
@router.post('/admin/certificates/{code}/revoke')
def revoke(code:str,req:Request):
 with DB() as s:
  c=s.scalar(select(Certificate).where(Certificate.code==code).with_for_update())
  if not c:raise HTTPException(404,'Certificate not found')
  e=s.get(Event,c.event_id);actor=event_access(req,s,e,'certificates.issue')
  if c.status!='issued':raise HTTPException(409,'Only issued certificates can be revoked')
  c.status='revoked';c.revoked_at=utc();audit(s,actor.id,'certificate.revoked',code);s.commit();return {'ok':True}
@router.delete('/admin/certificates/{code}')
def delete_draft(code:str,req:Request):
 with DB() as s:
  c=s.scalar(select(Certificate).where(Certificate.code==code).with_for_update())
  if not c:raise HTTPException(404,'Certificate not found')
  e=s.get(Event,c.event_id);actor=event_access(req,s,e,'certificates.draft')
  if c.status!='draft':raise HTTPException(409,'Issued certificates must be revoked, not deleted')
  s.execute(delete(CertificateFieldValues).where(CertificateFieldValues.code==code))
  s.delete(c)
  audit(s,actor.id,'certificate.draft_deleted',code,{'event':e.slug})
  s.commit();return {'ok':True,'status':'deleted'}

@router.get('/certificates/download/{code}')
def download(code:str,token:str):
 with DB() as s:
  c=s.scalar(select(Certificate).where(Certificate.code==code))
  if not c or c.status!='issued' or not token_valid(code,token):raise HTTPException(403,'Certificate unavailable or link expired')
  frozen=s.get(CertificateIssuedArchive,code)
  if frozen and storage.exists(frozen.pdf_path):return FileResponse(storage.local_path(frozen.pdf_path),media_type='application/pdf',filename=f'{code}.pdf',headers={'Cache-Control':'private, no-store'})
  return StreamingResponse(generate_pdf(s,c),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="{code}.pdf"','Cache-Control':'private, no-store'})
