"""Real event discovery, guest email OTP, bookings, waitlists and private ticket retrieval."""
import base64,hashlib,hmac,io,json,os,re,secrets,uuid
from datetime import datetime,timezone
from datetime import timedelta
from threading import RLock
from fastapi import APIRouter,HTTPException,Request
from pydantic import BaseModel,Field,EmailStr
from sqlalchemy import select,func,text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import qrcode
from .core import DB,engine,utc,aware,unexpired,hid,new_id,email_send,enqueue,audit,PUB
from .models import Event,TicketCategory,Registration,OTP,Proof,Invitation,Certificate,PaymentSession,EventMedia

router=APIRouter(prefix='/api',tags=['public'])
_sqlite_lock=RLock()

def event_or_404(s:Session,slug:str,published=True):
 e=s.scalar(select(Event).where(Event.slug==slug))
 if not e or (published and e.status!='published'):raise HTTPException(404,'Event not found')
 return e

def categories(s,e):return s.scalars(select(TicketCategory).where(TicketCategory.event_id==e.id)).all()
def held_statuses():return ['confirmed','pending_payment']
def count_seats(s:Session,eid:str,tid:str|None=None):
 st=select(func.count(Registration.reference)).where(Registration.event_id==eid, ((Registration.status=='confirmed')|(Registration.status=='checked_in')|((Registration.status=='pending_payment')&(Registration.payment_expires_at>utc()))))
 if tid:st=st.where(Registration.ticket_id==tid)
 return int(s.scalar(st) or 0)
def lock_event(s,eid):
 if engine.dialect.name=='postgresql':s.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'ic-event-'+eid})
 elif engine.dialect.name=='sqlite':s.execute(text('BEGIN IMMEDIATE'))
def as_public_event(s:Session,e:Event,private=False):
 from .event_people import all_people
 from .richtext import clean_story,story_plaintext
 media=s.scalars(select(EventMedia).where(EventMedia.event_id==e.id,EventMedia.status=='published').order_by(EventMedia.created_at.asc())).all()
 cover=next((m for m in reversed(media) if m.kind=='cover'),None)
 gallery=[{'id':m.id,'url':f'/api/events/{e.slug}/media/{m.id}','caption':m.caption,'alt_text':m.alt_text} for m in media if m.kind=='gallery']
 cover_url=f'/api/events/{e.slug}/media/{cover.id}' if cover else None
 if private:
  return {'hosts':[],'speakers':[],'id':e.id,'slug':e.slug,'title':'Invitation-only event','category':'Private','visibility':'private','invitation_required':True,'start':e.start,'duration':'','location':'Shared with confirmed invitees','venue':'Shared with confirmed invitees','mode':'In person','price':0,'capacity':0,'remaining':0,'description':'This experience is available to invited participants.','long':'Verify your invited email and invitation code to continue.','speaker':'','speakerRole':'','agenda':[],'faqs':[],'art':'hybrid','glyph':'✳','question':e.question,'tickets':[{'id':t.id,'name':'Invited guest','description':'Invitation required','price':t.price/100,'capacity':0} for t in categories(s,e)]}
 tt=categories(s,e)
 return {'id':e.id,'slug':e.slug,'title':e.title,'category':e.category,'start':e.start,'end':e.end,
  'duration':e.duration,'location':e.location,'venue':e.venue,'mode':e.mode,'price':min((x.price for x in tt),default=0)/100,
  'capacity':e.capacity,'remaining':max(0,e.capacity-count_seats(s,e.id)), 'visibility':e.visibility,'event_status':e.status,
  'invitation_required':e.invitation_required or e.visibility=='private','eligibility':e.eligibility,
  'cover_url':cover_url,'cover_alt':cover.alt_text if cover else '', 'gallery':gallery,
  **all_people(s,e),
  'art':e.art,'glyph':e.glyph,'description':story_plaintext(e.description),'long':clean_story(e.long),'speaker':e.speaker,'speakerRole':e.speaker_role,
  'agenda':json.loads(e.agenda_json or '[]'),'faqs':json.loads(e.faqs_json or '[]'),'question':e.question,
  'tickets':[{'id':t.id,'name':t.name,'description':t.description,'price':t.price/100,'capacity':t.capacity,'remaining':max(0,t.capacity-count_seats(s,e.id,t.id)), 'payment_method':t.payment_method} for t in tt]}

@router.get('/health')
def health():return {'ok':True,'release':'cms-media-20261110-v2'}
@router.get('/events')
def get_events():
 with DB() as s:
  evs=s.scalars(select(Event).where(Event.status=='published',Event.visibility=='public').order_by(Event.start)).all()
  return [as_public_event(s,e) for e in evs]
@router.get('/events/{slug}')
def get_event(slug:str):
 with DB() as s:
  e=event_or_404(s,slug,False)
  if e.status!='published' and not (e.status=='archived' and e.published_at and e.visibility!='private'):
   raise HTTPException(404,'Event not found')
  return as_public_event(s,e,private=e.visibility=='private')

class StartOTP(BaseModel):
 email:EmailStr
 event_slug:str=Field(max_length=150)
class VerifyOTP(BaseModel):
 challenge_id:str
 code:str=Field(min_length=1,max_length=32)
class Register(BaseModel):
 event_slug:str;ticket_id:str;verification_token:str
 email:EmailStr;name:str=Field(min_length=2,max_length=160)
 affiliation:str=Field(default='',max_length=180)
 phone:str=Field(default='',max_length=45)
 custom_answer:str=Field(default='',max_length=4000)
 invitation_code:str=Field(default='',max_length=150)
 marketing_consent:bool=False
 terms_accepted:bool|None=None
class Lookup(BaseModel):
 # A guest can retrieve by verified email OR by their printed registration reference.
 email:EmailStr|None=None
 reference:str=Field(default='',max_length=60)

def issue_code(email:str,purpose:str,context:str,request:Request):
 email=email.strip().lower()
 with DB() as s:
  recent=s.scalar(select(func.count(OTP.id)).where(OTP.email==email,OTP.purpose==purpose,OTP.created_at>=utc()-timedelta(minutes=1)))
  if recent:raise HTTPException(429,'Please wait one minute before requesting another verification code')
  recent_all=s.scalar(select(func.count(OTP.id)).where(OTP.created_at>=utc()-timedelta(minutes=10)))
  # Global safety limit; IP+account based limits are recommended at deployment.
  if recent_all>500:raise HTTPException(429,'Verification service is temporarily busy')
  code=f'{secrets.randbelow(1000000):06d}'
  challenge=OTP(id=new_id(),email=email,purpose=purpose,context=context,code_hash=hid(code+':'+email),expires_at=utc()+timedelta(minutes=10),attempts=0,used=False)
  # Persist first: a successfully delivered email must never reference a
  # challenge that was never committed to the database.
  s.add(challenge);s.commit()
  action='retrieve your ticket' if purpose=='retrieve' else 'confirm your email address'
  body=(f'Your Innovation Circuit verification code is {code}.\n\n'
        f'Use this one-time code to {action}. It expires in 10 minutes.\n\n'
        'Never share the code with anyone. If you did not request it, ignore this message.')
  try:
   email_send(email,'Your Innovation Circuit verification code',body)
  except Exception:
   # Do not strand a failed challenge or prevent an immediate resend.
   s.delete(challenge);s.commit()
   raise
  # A fresh email supersedes older still-unexpired codes for this purpose.
  older=s.scalars(select(OTP).where(OTP.email==email,OTP.purpose==purpose,
         OTP.id!=challenge.id,OTP.used==False)).all()
  for previous in older:previous.used=True
  s.commit()
  return {'challenge_id':challenge.id,'id':challenge.id,'message':'Verification code sent'}

def consume_code(s:Session,p:VerifyOTP,purpose:str):
 c=s.scalar(select(OTP).where(OTP.id==p.challenge_id).with_for_update())
 if not c or c.purpose!=purpose or c.used or not unexpired(c.expires_at):raise HTTPException(400,'Code expired or unavailable')
 c.attempts+=1
 if c.attempts>5:
  c.used=True;s.commit();raise HTTPException(429,'Too many attempts')
 # iOS paste/AutoFill may introduce spaces and hyphens. Return an actionable 400,
 # not a raw Pydantic 422, while retaining a strict six-digit security check.
 normalized=re.sub(r'[\s-]+','',p.code)
 if not re.fullmatch(r'[0-9]{6}',normalized):
  s.commit();raise HTTPException(400,'Enter the six-digit code from your most recent email')
 if not hmac.compare_digest(c.code_hash,hid(normalized+':'+c.email)):
  s.commit();raise HTTPException(400,'Incorrect verification code. Use the latest email code and retry.')
 c.used=True
 return c

@router.post('/otp/start')
def otp_start(p:StartOTP,req:Request):
 with DB() as s:event_or_404(s,p.event_slug)
 return issue_code(str(p.email),'register',p.event_slug,req)
@router.post('/otp/verify')
def otp_verify(p:VerifyOTP):
 with DB() as s:
  c=consume_code(s,p,'register');t=secrets.token_urlsafe(35)
  s.add(Proof(token_hash=hid(t),email=c.email,context=c.context,expires_at=utc()+timedelta(minutes=15),used=False));s.commit()
  return {'verification_token':t}

def qr_token(reg:Registration,e:Event,s=None):
 from .ticket_credentials import token_for
 return token_for(reg,s)
def qr_image(reg:Registration,e:Event,s=None):
 from .ticket_credentials import image_for
 if s is not None:return image_for(s,reg)
 with DB() as own:
  result=image_for(own,reg);own.commit();return result
def response_reg(s:Session,r:Registration):
 e=s.get(Event,r.event_id)
 return {'reference':r.reference,'event_slug':e.slug,'event_title':e.title,'event_start':e.start,'event_location':e.location,
  'name':r.name,'email':r.email,'ticket_id':r.ticket_id,'status':r.status,
  'qr':qr_image(r,e,s) if r.status in ('confirmed','checked_in') else None}

def ticket_from_token(s:Session,raw:str):
 raw=raw.strip()
 if raw.startswith('IC-EVENT-TICKET:'):raw=raw.split(':',1)[1]
 if raw.startswith('v2:'):
  from .ticket_credentials import verify
  return verify(s,raw)
 try:
  contents=base64.urlsafe_b64decode(raw+'='*((-len(raw))%4)).decode()
  ref,slug,sig=contents.split(':',2)
 except Exception:raise HTTPException(400,'Invalid QR format')
 if not hmac.compare_digest(sig,hid('ticket:'+ref+':'+slug)):raise HTTPException(403,'Invalid ticket signature')
 reg=s.get(Registration,ref)
 if not reg or s.get(Event,reg.event_id).slug!=slug:raise HTTPException(404,'Ticket not found')
 return reg

def event_full(s:Session,e:Event,t:TicketCategory):
 return count_seats(s,e.id)>=e.capacity or count_seats(s,e.id,t.id)>=t.capacity

@router.post('/registrations')
def register(p:Register):
 email=str(p.email).lower()
 with _sqlite_lock if engine.dialect.name=='sqlite' else _NoLock():
  with DB() as s:
   e=event_or_404(s,p.event_slug)
   if e.eligibility=='invite' or e.visibility=='private':requires_invite=True
   else:requires_invite=e.invitation_required
   try:
    start_at=datetime.fromisoformat(e.start.replace('Z','+00:00'))
    if start_at.tzinfo is None:start_at=start_at.replace(tzinfo=timezone.utc)
   except ValueError:raise HTTPException(409,'Event schedule is invalid')
   if start_at<=utc():raise HTTPException(409,'Registration is closed for this past event')
   t=s.get(TicketCategory,p.ticket_id)
   if not t or t.event_id!=e.id:raise HTTPException(400,'Ticket category unavailable')
   nowstr=utc().isoformat()
   if t.opens_at and t.opens_at>nowstr:raise HTTPException(409,'Registration has not opened')
   if t.closes_at and t.closes_at<nowstr:raise HTTPException(409,'Registration has closed')
   if e.eligibility=='york' and not email.endswith(('@mumbai.york.ac.uk','@york.ac.uk')):raise HTTPException(403,'This event is for verified York addresses')
   lock_event(s,e.id)
   proof=s.get(Proof,hid(p.verification_token))
   if not proof or proof.used or not unexpired(proof.expires_at) or proof.email!=email or proof.context!=e.slug:raise HTTPException(403,'Verify your email again')
   prev=s.scalar(select(Registration).where(Registration.event_id==e.id,Registration.email==email))
   if prev:raise HTTPException(409,'This email already has a registration for this event. Retrieve the ticket instead.')
   inv=None
   if requires_invite:
    inv=s.scalar(select(Invitation).where(Invitation.code_hash==hid(p.invitation_code.strip()),Invitation.email==email,Invitation.event_id==e.id))
    if not inv or inv.redeemed_by or not unexpired(inv.expires_at):raise HTTPException(403,'Invitation does not match your verified email')
   price=t.price
   if price>0 and t.payment_method=='gateway' and not os.getenv('RAZORPAY_KEY_ID'):
    raise HTTPException(503,'Online payments are not enabled for this event')
   status='waitlisted' if event_full(s,e,t) else 'pending_payment' if price>0 else 'confirmed'
   ref='IC-'+secrets.token_hex(6).upper()
   if p.terms_accepted is False:raise HTTPException(400,'Confirm the registration terms before submitting')
   reg=Registration(reference=ref,event_id=e.id,ticket_id=t.id,email=email,name=p.name.strip(),affiliation=p.affiliation.strip(),phone=p.phone.strip(),custom_answer=p.custom_answer,consent=p.marketing_consent,consent_at=utc() if p.marketing_consent else None,status=status,payment_expires_at=utc()+timedelta(hours=24 if t.payment_method=='manual' else 1) if status=='pending_payment' else None)
   s.add(reg);proof.used=True
   from .registration_records import save_form
   save_form(s,reg,e,t,p,inv)
   if inv:inv.redeemed_by=ref
   if status=='confirmed':
    from .ticket_credentials import queue_ticket
    s.flush();queue_ticket(s,reg,e)
   else:enqueue(s,email,'Innovation Circuit · Registration received',f'Hello {reg.name},\n\nYour registration reference for {e.title} is {ref}.\nCurrent status: {status.replace("_"," ")}.\n\nRetrieve your ticket at {PUB}/events#/tickets using your registration reference and a new email verification code.\n\nInnovation Circuit')
   s.commit()
   return with_payment_access(s,reg)

@router.post('/tickets/retrieve/start')
def ticket_start(p:Lookup,req:Request):
 """Start a private lookup by email OR registration ID. Never reveal whether a record exists."""
 ref=p.reference.upper().strip()
 email=str(p.email).strip().lower() if p.email else ''
 if not ref and not email:raise HTTPException(400,'Enter an email address or registration ID')
 if ref and not re.fullmatch(r'IC-[A-F0-9]{12}',ref):
  raise HTTPException(400,'Enter a registration ID in the format IC-XXXXXXXXXXXX')
 with DB() as s:
  if ref:
   matched=s.get(Registration,ref)
   # Existing clients may send both email and ID; matching both is required then.
   if matched and (not email or matched.email==email):
    return issue_code(matched.email,'retrieve',ref,req)
  elif s.scalar(select(Registration.reference).where(Registration.email==email)):
   # Hash the email into the OTP context so it fits the existing 160-char field.
   return issue_code(email,'retrieve','email:'+hid(email),req)
  # Same response on unknown address, mismatched email and unknown ID.
  return {'challenge_id':'00000000-0000-0000-0000-000000000000',
          'id':'00000000-0000-0000-0000-000000000000',
          'message':'If the registration exists, we sent a code to its email address.'}

@router.post('/tickets/retrieve/verify')
def ticket_verify(p:VerifyOTP):
 with DB() as s:
  c=consume_code(s,p,'retrieve')
  if c.context.startswith('email:'):
   if not hmac.compare_digest(c.context[6:],hid(c.email)):
    raise HTTPException(403,'Verification context is invalid')
   regs=s.scalars(select(Registration).where(Registration.email==c.email).order_by(Registration.created_at.desc())).all()
   if not regs:raise HTTPException(404,'No registrations found')
   # A verified email can own several events. No password or account required.
   data=[with_payment_access(s,r) for r in regs[:100]]
   s.commit()
   return {'mode':'email','registrations':data}
  r=s.get(Registration,c.context)
  if not r or r.email!=c.email:raise HTTPException(404,'Registration not found')
  s.commit()
  return with_payment_access(s,r)

@router.get('/certificates/verify/{code}')
def certificate_status(code:str):
 with DB() as s:
  cert=s.scalar(select(Certificate).where(Certificate.code==code))
  return {'valid':bool(cert and cert.status=='issued'),'status':cert.status if cert else 'not_found','code':code}

class _NoLock:
 def __enter__(self):return self
 def __exit__(self,*args):return False


def with_payment_access(s,r):
 data=response_reg(s,r)
 if r.status=='pending_payment':
  t=s.get(TicketCategory,r.ticket_id)
  if t.payment_method=='gateway' and r.payment_expires_at and unexpired(r.payment_expires_at):
   token=secrets.token_urlsafe(32)
   s.add(PaymentSession(token_hash=hid(token),reference=r.reference,expires_at=utc()+timedelta(minutes=30)))
   s.commit()
   data['payment_session']=token
   data['amount_paise']=t.price
   data['payment_method']='gateway'
  else:data['payment_method']='manual'
 s.commit()
 return data
