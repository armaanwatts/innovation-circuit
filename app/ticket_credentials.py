"""Persistent private ticket credentials, independent of application signing keys."""
import base64,io,json,re,secrets
from datetime import datetime
from zoneinfo import ZoneInfo
import qrcode
from fastapi import HTTPException
from sqlalchemy import select
from .core import DB,new_id,utc,enqueue,audit,PUB
from .models import SiteContent,Registration,Event,Notification
KIND='ticket_credential'
PREFIX='IC-EVENT-TICKET:'

def credential(s,r):
 # Serialize first issuance for a registration; a stored credential is never rotated by retrieval.
 s.scalar(select(Registration).where(Registration.reference==r.reference).with_for_update())
 row=s.scalar(select(SiteContent).where(SiteContent.kind==KIND,SiteContent.slug==r.reference))
 if row:return json.loads(row.draft_json)
 token=secrets.token_urlsafe(32);raw=f'{PREFIX}v2:{r.reference}:{token}'
 image=qrcode.make(raw,box_size=7,border=4);buf=io.BytesIO();image.save(buf,format='PNG')
 data={'reference':r.reference,'event_id':r.event_id,'token':token,'qr_png':base64.b64encode(buf.getvalue()).decode()}
 s.add(SiteContent(id=new_id(),kind=KIND,slug=r.reference,status='draft',draft_json=json.dumps(data),published_json='{}',updated_by='ticket-service'))
 s.flush();return data

def token_for(r,s=None):
 if s is not None:return 'v2:'+r.reference+':'+credential(s,r)['token']
 with DB() as own:
  data=credential(own,r);own.commit();return 'v2:'+r.reference+':'+data['token']

def image_for(s,r):return 'data:image/png;base64,'+credential(s,r)['qr_png']

def verify(s,raw):
 import hmac
 match=re.fullmatch(r'v2:(IC-[A-F0-9]{12}):([A-Za-z0-9_-]{43})',raw)
 if not match:raise HTTPException(400,'Invalid QR format')
 reference,token=match.groups();row=s.scalar(select(SiteContent).where(SiteContent.kind==KIND,SiteContent.slug==reference))
 if not row:raise HTTPException(403,'Ticket credential not found')
 data=json.loads(row.draft_json)
 if not hmac.compare_digest(token,data['token']):raise HTTPException(403,'Invalid ticket credential')
 r=s.get(Registration,reference)
 if not r or r.event_id!=data['event_id']:raise HTTPException(404,'Ticket not found')
 return r

def queue_ticket(s,r,e,replacement=False,campaign='registration'):
 if r.status not in ('confirmed','checked_in'):return None
 data=credential(s,r);key='ticket-qr/'+campaign+'/'+r.reference
 existing=s.scalar(select(Notification).where(Notification.dedupe_key==key))
 if existing:return existing
 try:when=datetime.fromisoformat(e.start.replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %B %Y, %I:%M %p IST')
 except Exception:when=e.start
 intro='Your updated QR ticket is attached and displayed below. Please replace your earlier saved QR with this one. Your registration is unchanged.' if replacement else 'Your confirmed QR ticket is attached and displayed below. Save it and show it at event check-in.'
 body=f'Hello {r.name},\n\n{intro}\n\nEvent: {e.title}\nDate: {when}\nVenue: {e.location}\nRegistration reference: {r.reference}\n\nKeep this ticket private. No new registration or email verification is needed to use the attached QR.\nYou can also retrieve the same ticket at {PUB}/events#/tickets.\n\nInnovation Circuit\n\nTICKET_QR: {PREFIX}v2:{r.reference}:{data["token"]}'
 n=enqueue(s,r.email,'Innovation Circuit · '+('Updated QR ticket' if replacement else 'Your event QR ticket'),body);n.dedupe_key=key;return n

def process_reissue_campaigns():
 # Explicitly authorised campaigns only, stored privately through administration.
 with DB() as s:
  campaigns=s.scalars(select(SiteContent).where(SiteContent.kind=='ticket_reissue_campaign',SiteContent.status=='draft').with_for_update()).all()
  for row in campaigns:
   data=json.loads(row.draft_json);e=s.scalar(select(Event).where(Event.slug==data['event_slug']))
   if not e:continue
   cutoff=datetime.fromisoformat(data['cutoff'].replace('Z','+00:00'))
   regs=s.scalars(select(Registration).where(Registration.event_id==e.id,Registration.created_at<=cutoff,Registration.status.in_(['confirmed','checked_in']))).all()
   for r in regs:queue_ticket(s,r,e,True,row.slug)
   data['queued_count']=len(regs);row.draft_json=json.dumps(data);row.status='processed';row.updated_at=utc()
   audit(s,'ticket-service','ticket.reissue_queued',e.slug,{'count':len(regs),'campaign':row.slug})
  s.commit()
