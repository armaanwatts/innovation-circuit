"""Scoped staff entry after public cutoff; attendance and exports share existing records."""
import csv,io,json,secrets
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter,HTTPException,Request
from fastapi.responses import Response
from pydantic import BaseModel,EmailStr,Field
from sqlalchemy import select
from .core import DB,engine,utc,aware,new_id,enqueue,audit,permitted,PUB
from .models import Registration,TicketCategory,SiteContent
from .public import event_or_404,lock_event,event_full,response_reg,_sqlite_lock,_NoLock
from .admin import event_access,attend
from .registration_records import save_form,allowed,csv_safe
router=APIRouter(prefix='/api/admin/events',tags=['staff registration and attendance'])
class LateIn(BaseModel):
 ticket_id:str=Field(max_length=36)
 email:EmailStr
 name:str=Field(min_length=2,max_length=160)
 affiliation:str=Field(default='',max_length=180)
 phone:str=Field(default='',max_length=45)
 custom_answer:str=Field(default='',max_length=4000)
 marketing_consent:bool=False
 terms_accepted:bool=False
 reason:str=Field(min_length=3,max_length=1000)
class ManualIn(BaseModel):
 reference:str=Field(pattern=r'^IC-[A-Fa-f0-9]{12}$')
 reason:str=Field(min_length=3,max_length=1000)
 attended:bool=False
 attended_at:str=Field(default='',max_length=50)

def usable(e):
 if e.status!='published' and not (e.status=='archived' and e.published_at):raise HTTPException(409,'Choose a published or previously published event. Draft and removed events cannot accept attendees.')

@router.post('/{slug}/staff-registrations')
def register_late(slug:str,p:LateIn,req:Request):
 with _sqlite_lock if engine.dialect.name=='sqlite' else _NoLock():
  with DB() as s:
   e=event_or_404(s,slug,False);actor=event_access(req,s,e,'registrations.manage');usable(e);lock_event(s,e.id)
   email=str(p.email).lower();name=p.name.strip();reason=p.reason.strip()
   if len(name)<2 or len(reason)<3:raise HTTPException(422,'Enter a full name and a reason for the staff registration')
   if not p.terms_accepted:raise HTTPException(422,'Confirm that the attendee agreed to the registration terms')
   t=s.get(TicketCategory,p.ticket_id)
   if not t or t.event_id!=e.id:raise HTTPException(422,'Choose a ticket belonging to this event')
   previous=s.scalar(select(Registration).where(Registration.event_id==e.id,Registration.email==email))
   if previous:raise HTTPException(409,'Already registered: '+previous.reference+'. Find this attendee in the roster instead.')
   if e.eligibility=='york' and not email.endswith(('@mumbai.york.ac.uk','@york.ac.uk')):raise HTTPException(403,'This event requires a York email address')
   private=e.eligibility=='invite' or e.visibility=='private' or e.invitation_required
   if private and not allowed(s,actor,e,'invitations.manage'):raise HTTPException(403,'Adding walk-ins to an invitation-only event also requires invitation-management permission')
   if event_full(s,e,t):raise HTTPException(409,'The event or ticket category is full. An authorised organiser must update capacity before adding another attendee.')
   status='pending_payment' if t.price>0 else 'confirmed'
   r=Registration(reference='IC-'+secrets.token_hex(6).upper(),event_id=e.id,ticket_id=t.id,email=email,name=name,affiliation=p.affiliation.strip(),phone=p.phone.strip(),custom_answer=p.custom_answer.strip(),consent=p.marketing_consent,consent_at=utc() if p.marketing_consent else None,status=status,payment_expires_at=utc()+timedelta(hours=24 if t.payment_method=='manual' else 1) if t.price>0 else None)
   s.add(r);save_form(s,r,e,t,p);s.flush()
   saved=s.scalar(select(SiteContent).where(SiteContent.kind=='registration_form',SiteContent.slug==r.reference))
   data=json.loads(saved.draft_json);data.update(source='staff_registration',staff_actor_id=actor.id,staff_actor_name=actor.name,staff_reason=reason,email_verification='Entered by authorised staff; email OTP not performed',invitation_override=bool(private));saved.draft_json=json.dumps(data)
   if status=='confirmed':
    from .ticket_credentials import queue_ticket
    queue_ticket(s,r,e)
   else:enqueue(s,email,'Innovation Circuit · Registration recorded',f'Hello {r.name},\n\nStaff have recorded your registration for {e.title}.\nReference: {r.reference}\nStatus: Pending payment. Payment must be confirmed before check-in.\n\nRetrieve registration details at {PUB}/events#/tickets.\n\nInnovation Circuit')
   audit(s,actor.id,'registration.staff_created',r.reference,{'event':e.slug,'reason':reason,'status':status,'source':'staff_registration','invitation_override':bool(private)})
   result=response_reg(s,r);s.commit();return {**result,'message':'Attendee registered. Attendance is recorded separately.','email_status':'queued'}

@router.post('/{slug}/manual-checkin')
def manual_checkin(slug:str,p:ManualIn,req:Request):
 with _sqlite_lock if engine.dialect.name=='sqlite' else _NoLock():
  with DB() as s:
   e=event_or_404(s,slug,False);actor=event_access(req,s,e,'checkin.access');usable(e);lock_event(s,e.id)
   if not p.attended or len(p.reason.strip())<3:raise HTTPException(422,'Confirm actual attendance and enter how it was verified')
   r=s.get(Registration,p.reference.upper())
   if not r or r.event_id!=e.id:raise HTTPException(404,'This registration does not belong to the selected event')
   when=utc()
   if p.attended_at:
    try:
     when=datetime.fromisoformat(p.attended_at.replace('Z','+00:00'))
     if when.tzinfo is None:raise ValueError()
     start=datetime.fromisoformat(e.start.replace('Z','+00:00'));start=start.replace(tzinfo=start.tzinfo or timezone.utc)
     if when>utc()+timedelta(minutes=5) or when<start-timedelta(days=1):raise ValueError()
    except ValueError:raise HTTPException(422,'Use the actual attendance time with a timezone, within the event period and not in the future')
   result=attend(s,e,r,actor,None)
   if result=='not_confirmed':raise HTTPException(409,'This registration is not confirmed. Complete payment or resolve its status before check-in.')
   if result=='checked_in':
    r.checked_in_at=when
    audit(s,actor.id,'attendance.manual_verified',r.reference,{'event':e.slug,'reason':p.reason.strip(),'attended_at':when.isoformat(),'recorded_at':utc().isoformat(),'archived_event':e.status=='archived'})
   s.commit();return {'result':result,'reference':r.reference,'name':r.name}

@router.get('/{slug}/checked-in.csv')
def checked_in_csv(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'registrations.export')
  rows=s.scalars(select(Registration).where(Registration.event_id==e.id,Registration.status=='checked_in',Registration.checked_in_at.is_not(None)).order_by(Registration.name,Registration.reference)).all()
  tickets={t.id:t.name for t in s.scalars(select(TicketCategory).where(TicketCategory.event_id==e.id)).all()}
  try:dt=datetime.fromisoformat(e.start.replace('Z','+00:00'));date=dt.replace(tzinfo=dt.tzinfo or timezone.utc).astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y')
  except ValueError:date=e.start
  out=io.StringIO();w=csv.writer(out);w.writerow(['S. No.','Name','Event','Event date (IST)','Attendance','Registration reference','Email','College / organisation','Ticket category','Checked in at (IST)'])
  for i,r in enumerate(rows,1):w.writerow([csv_safe(v) for v in [i,r.name,e.title,date,'Present',r.reference,r.email,r.affiliation,tickets.get(r.ticket_id,'Ticket'),aware(r.checked_in_at).astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y %I:%M %p')]])
  audit(s,actor.id,'attendance.csv_exported',e.slug,{'rows':len(rows),'checked_in_only':True});s.commit()
  return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="{e.slug}-checked-in-attendance.csv"','Cache-Control':'no-store'})
