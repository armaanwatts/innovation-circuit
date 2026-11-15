"""Email-owned, single-use staff onboarding with verified MFA before activation."""
import secrets
from datetime import timedelta
from fastapi import APIRouter,HTTPException,Request
from fastapi.responses import FileResponse,JSONResponse
from pydantic import BaseModel,EmailStr,Field
from sqlalchemy import select,func
from .core import DB,ROOT,PUB,new_id,hid,utc,aware,ph,totp_secret,totp_uri,totp_valid,require,permitted,role_choices,enqueue,email_send,audit
from .models import StaffInvitation,User,Role,Notification,LoginAttempt
router=APIRouter()
class InviteIn(BaseModel):
 name:str=Field(min_length=2,max_length=160)
 email:EmailStr
 role:str
class TokenIn(BaseModel):token:str=Field(min_length=32,max_length=150)
class FinishIn(TokenIn):
 password:str=Field(min_length=12,max_length=120)
 code:str=Field(pattern=r'^\d{6}$')

def valid_invite(s,token):
 row=s.scalar(select(StaffInvitation).where(StaffInvitation.token_hash==hid('staff-invite:'+token)).with_for_update())
 if not row or row.status!='pending' or aware(row.expires_at)<=utc():raise HTTPException(410,'This invitation has expired, was revoked, or has already been used. Ask an administrator for a new invitation.')
 creator=s.get(User,row.created_by)
 if not creator or not creator.active or not permitted(s,creator.id,'permissions.manage'):
  raise HTTPException(410,'The inviter no longer has permission to grant access. Ask an administrator for a new invitation.')
 if row.role not in {r['key'] for r in role_choices(s)}:raise HTTPException(410,'The invited role is no longer available. Ask for a new invitation.')
 return row

def cancel(s,row,status='revoked'):
 row.status=status;row.secret=''
 if row.notification_id:
  job=s.get(Notification,row.notification_id)
  if job and job.status in ('pending','failed','sending'):job.status='cancelled';job.body='Staff invitation cancelled.'

def send_invitation(id):
 with DB() as s:
  row=s.get(StaffInvitation,id);job=s.get(Notification,row.notification_id)
  if row.status!='pending':return False
  job.status='sending';job.attempts=1;job.next_retry_at=utc()+timedelta(minutes=15)
  email,subject,body,job_id=job.recipient,job.subject,job.body,job.id;s.commit()
 try:
  provider_id=email_send(email,subject,body,idempotency_key='ic-outbox/'+job_id);sent=True
  if provider_id:
   from .mail_receipts import accepted
   try:accepted(provider_id,email,subject,job_id)
   except Exception:pass
 except Exception:sent=False
 with DB() as s:
  job=s.get(Notification,job_id)
  # Do not requeue an invitation revoked while the provider request was running.
  row=s.get(StaffInvitation,id)
  if row.status=='pending':
   job.status='sent' if sent else 'failed';job.last_error='' if sent else 'Provider did not accept invitation; review email delivery logs.'
   if sent:job.sent_at=utc()
   else:job.next_retry_at=utc()+timedelta(minutes=2)
  s.commit()
 return sent

@router.get('/api/admin/staff-invitations')
def invitations(req:Request):
 with DB() as s:
  require(req,s,'permissions.manage');rows=s.scalars(select(StaffInvitation).order_by(StaffInvitation.created_at.desc()).limit(100)).all()
  return [{'id':r.id,'name':r.name,'email':r.email,'role':r.role,'status':'expired' if r.status=='pending' and aware(r.expires_at)<=utc() else r.status,'expires_at':r.expires_at.isoformat(),'delivery':getattr(s.get(Notification,r.notification_id),'status','unknown')} for r in rows]

@router.post('/api/admin/staff-invitations')
def invite(p:InviteIn,req:Request):
 with DB() as s:
  actor=require(req,s,'permissions.manage')
  from .admin import lock_role_catalog
  lock_role_catalog(s)
  email=str(p.email).lower();name=p.name.strip()
  if len(name)<2:raise HTTPException(422,'Enter the recipient’s name')
  if p.role not in {r['key'] for r in role_choices(s)}:raise HTTPException(422,'Select an available role')
  if s.scalar(select(User.id).where(User.email==email)):raise HTTPException(409,'This email already has a staff account. Manage the existing account instead.')
  recent=s.scalar(select(StaffInvitation).where(StaffInvitation.email==email,StaffInvitation.created_at>utc()-timedelta(minutes=1)))
  if recent:raise HTTPException(429,'Wait one minute before sending another invitation to this address.')
  for old in s.scalars(select(StaffInvitation).where(StaffInvitation.email==email,StaffInvitation.status=='pending').with_for_update()).all():cancel(s,old,'replaced')
  token=secrets.token_urlsafe(36);row=StaffInvitation(id=new_id(),email=email,name=name,role=p.role,token_hash=hid('staff-invite:'+token),created_by=actor.id,secret='',attempts=0,status='pending',expires_at=utc()+timedelta(hours=48));s.add(row)
  link=PUB.rstrip('/')+'/staff-invitation#'+token
  body=f'Hello {name},\n\nYou have been invited to the Innovation Circuit management dashboard.\n\nYour initial role: {p.role.replace("_"," ").title()}\n\nSet up your staff account:\n{link}\n\n1. Choose your own password.\n2. Install Google Authenticator, Microsoft Authenticator, or another TOTP app.\n3. Scan your personal setup QR code and confirm the six-digit code.\n\nThis private invitation expires in 48 hours and can only be used once. Do not forward it. Your account is activated only after authenticator verification.\n\nThe Innovation Circuit Team'
  job=enqueue(s,email,'You’re invited to Innovation Circuit — set up your staff account',body);s.flush();job.dedupe_key='staff-invite:'+row.id;row.notification_id=job.id
  audit(s,actor.id,'staff.invited',row.id,{'email':email,'role':p.role});s.commit();id=row.id
 sent=send_invitation(id)
 return {'id':id,'delivery':'sent' if sent else 'failed','message':'Invitation email accepted by the provider.' if sent else 'Invitation saved, but email delivery failed. Review Audit & delivery or resend the invitation.'}

@router.post('/api/admin/staff-invitations/{id}/revoke')
def revoke(id:str,req:Request):
 with DB() as s:
  actor=require(req,s,'permissions.manage');row=s.scalar(select(StaffInvitation).where(StaffInvitation.id==id).with_for_update())
  if not row:raise HTTPException(404,'Invitation not found')
  if row.status!='pending':raise HTTPException(409,'This invitation is no longer pending')
  cancel(s,row);audit(s,actor.id,'staff.invitation_revoked',id,{});s.commit();return {'ok':True}

@router.get('/staff-invitation')
def onboarding():
 return FileResponse(ROOT/'static/staff-invitation.html',headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Frame-Options':'DENY'})

@router.post('/api/staff-invitations/setup')
def setup(p:TokenIn,req:Request):
 from .admin import authenticator_qr
 with DB() as s:
  row=valid_invite(s,p.token)
  if not row.secret:row.secret=totp_secret()
  uri=totp_uri(row.email,row.secret);s.commit()
  return JSONResponse({'name':row.name,'email':row.email,'role':row.role,'secret':row.secret,'qr':authenticator_qr(uri)},headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})

@router.post('/api/staff-invitations/accept')
def accept(p:FinishIn,req:Request):
 with DB() as s:
  from .admin import lock_role_catalog
  lock_role_catalog(s)
  row=valid_invite(s,p.token)
  if row.attempts>=8:raise HTTPException(429,'Too many incorrect codes. Ask an administrator for a new invitation.')
  if not row.secret or not totp_valid(row.secret,p.code):
   row.attempts+=1;s.commit();raise HTTPException(400,'Authenticator code is incorrect. Enter the current six-digit code from your app.')
  if row.role not in {r['key'] for r in role_choices(s)}:raise HTTPException(410,'The invited role is no longer available')
  if s.scalar(select(User.id).where(User.email==row.email)):raise HTTPException(409,'This email already has a staff account. Sign in or contact an administrator.')
  user=User(id=new_id(),email=row.email,name=row.name,pass_hash=ph.hash(p.password),totp_secret=row.secret,active=True);s.add(user);s.flush();s.add(Role(id=new_id(),user_id=user.id,role=row.role,scope_kind='society',scope_id='*'))
  cancel(s,row,'accepted');audit(s,user.id,'staff.invitation_accepted',row.id,{'invited_by':row.created_by,'role':row.role});s.commit()
 return {'ok':True,'message':'Account ready. Sign in with your email, password, and authenticator code.'}
