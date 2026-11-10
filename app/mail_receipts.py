"""Verified provider receipts, independent from queue acceptance and message bodies."""
import json,os,re
from datetime import datetime,timezone
from fastapi import APIRouter,Request,HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .core import DB,new_id,audit
from .models import SiteContent
router=APIRouter()

def accepted(provider_id,to,subject,job_id=None):
 if not provider_id:return
 with DB() as s:
  r=s.scalar(select(SiteContent).where(SiteContent.kind=='mail_receipt',SiteContent.slug==provider_id).with_for_update())
  if not r:r=SiteContent(id=new_id(),kind='mail_receipt',slug=provider_id,draft_json='{}',status='draft',updated_by='system');s.add(r)
  d=json.loads(r.draft_json);d.update(to=to,subject=subject)
  d.setdefault('state','accepted')
  if job_id:d['job_id']=job_id
  r.draft_json=json.dumps(d)
  try:s.commit()
  except IntegrityError:s.rollback()

@router.post('/api/webhooks/resend',include_in_schema=False)
async def webhook(req:Request):
 secret=os.getenv('RESEND_WEBHOOK_SECRET','')
 if not secret:raise HTTPException(503,'Webhook is not configured')
 raw=bytearray()
 async for chunk in req.stream():
  raw.extend(chunk)
  if len(raw)>256*1024:raise HTTPException(413)
 from svix.webhooks import Webhook
 try:
  Webhook(secret).verify(bytes(raw).decode('utf-8'),dict(req.headers))
  payload=json.loads(raw)
 except Exception:raise HTTPException(400,'Invalid webhook signature') from None
 event=payload.get('type','');data=payload.get('data',{});id=data.get('email_id','');hook=req.headers.get('svix-id','')
 if event not in ('email.sent','email.delivered','email.delivery_delayed','email.bounced','email.complained','email.failed'):return {'ok':True}
 if not isinstance(id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,150}',id) or not re.fullmatch(r'[A-Za-z0-9_-]{1,150}',hook):raise HTTPException(400,'Invalid receipt identifiers')
 try:stamp=datetime.fromisoformat(payload['created_at'].replace('Z','+00:00')).timestamp()
 except (ValueError,KeyError,AttributeError):raise HTTPException(400,'Invalid receipt timestamp')
 with DB() as s:
  if s.scalar(select(SiteContent.id).where(SiteContent.kind=='mail_hook',SiteContent.slug==hook)):return {'ok':True}
  s.add(SiteContent(id=new_id(),kind='mail_hook',slug=hook,draft_json='{}',status='draft',updated_by='system'))
  r=s.scalar(select(SiteContent).where(SiteContent.kind=='mail_receipt',SiteContent.slug==id).with_for_update())
  if not r:r=SiteContent(id=new_id(),kind='mail_receipt',slug=id,draft_json='{}',status='draft',updated_by='system');s.add(r)
  d=json.loads(r.draft_json)
  if stamp>=d.get('event_timestamp',0):d.update(state=event.removeprefix('email.'),event_timestamp=stamp)
  r.draft_json=json.dumps(d);audit(s,'resend',event,id,{})
  try:s.commit()
  except IntegrityError:s.rollback();raise HTTPException(503,'Receipt is being processed; retry')
 return {'ok':True}

@router.get('/api/admin/mail/receipts')
def receipts(req:Request):
 from .core import require
 with DB() as s:
  require(req,s,'audit.view')
  return [{'id':r.slug,**json.loads(r.draft_json)} for r in s.scalars(select(SiteContent).where(SiteContent.kind=='mail_receipt').order_by(SiteContent.updated_at.desc()).limit(100)).all()]
