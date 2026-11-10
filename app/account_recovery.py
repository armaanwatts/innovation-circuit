"""Email proof plus existing MFA for staff password recovery."""
import secrets
from datetime import timedelta
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,EmailStr,Field
from sqlalchemy import select,delete,func
from .core import DB,ph,totp_valid,utc,new_id,hid,email_send,audit
from .models import User,OTP,SessionToken,LoginAttempt
from .public import consume_code,VerifyOTP
router=APIRouter()
class ResetStart(BaseModel):email:EmailStr
class ResetFinish(BaseModel):
 challenge_id:str=Field(max_length=100)
 code:str=Field(pattern=r'^\d{6}$')
 totp:str=Field(pattern=r'^\d{6}$')
 password:str=Field(min_length=12,max_length=120)
@router.post('/api/admin/password-reset/start')
def reset_start(p:ResetStart,req:Request):
 email=str(p.email).lower();id=new_id();code=f'{secrets.randbelow(1000000):06d}';ip=hid('reset:'+str(req.client.host if req.client else 'unknown'))
 with DB() as s:
  attempts=s.scalar(select(func.count(LoginAttempt.id)).where(LoginAttempt.ip_hash==ip,LoginAttempt.created_at>utc()-timedelta(minutes=15))) or 0
  if attempts>=5:raise HTTPException(429,'Please wait 15 minutes before trying again')
  recent=s.scalar(select(func.count(OTP.id)).where(OTP.email==email,OTP.purpose=='password-reset',OTP.created_at>utc()-timedelta(minutes=1))) or 0
  if recent:raise HTTPException(429,'Please wait one minute before requesting another code')
  s.add(LoginAttempt(id=new_id(),email=email,ip_hash=ip,success=False));s.commit()
  user=s.scalar(select(User).where(User.email==email,User.active==True))
  if user:
   challenge=OTP(id=id,email=email,purpose='password-reset',context=user.id,code_hash=hid(code+':'+email),expires_at=utc()+timedelta(minutes=10),attempts=0,used=False);s.add(challenge);s.commit()
   try:email_send(email,'Reset your Innovation Circuit password',f'Your password reset code is {code}. It expires in 10 minutes. Your authenticator code is also required. If you did not request this, ignore this message.')
   except Exception:
    s.delete(challenge);audit(s,user.id,'mail.password_reset_failed',user.id,{'reason':'Provider did not accept reset email; check email diagnostics'});s.commit()
    # Identical response prevents disclosing account existence or delivery state.
   audit(s,user.id,'account.reset_requested',user.id,{});s.commit()
 return {'challenge_id':id,'message':'If this email has an active staff account, a reset code has been sent. You also need your authenticator.'}
@router.post('/api/admin/password-reset/finish')
def reset_finish(p:ResetFinish):
 with DB() as s:
  c=consume_code(s,VerifyOTP(challenge_id=p.challenge_id,code=p.code),'password-reset');user=s.get(User,c.context)
  if not user or not user.active or not totp_valid(user.totp_secret,p.totp):
   c.used=False;s.commit();raise HTTPException(400,'Reset code or authenticator code is incorrect')
  user.pass_hash=ph.hash(p.password);s.execute(delete(SessionToken).where(SessionToken.user_id==user.id))
  for old in s.scalars(select(OTP).where(OTP.email==user.email,OTP.purpose=='password-reset')).all():old.used=True
  audit(s,user.id,'account.password_reset',user.id,{});s.commit();return {'ok':True}
