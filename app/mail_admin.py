"""Non-secret delivery diagnostics and explicit retries for authorised administrators."""
import os
from email.utils import parseaddr
from fastapi import APIRouter,Request,HTTPException
from sqlalchemy import select
from .core import DB,require,audit,utc
from .models import Notification
router=APIRouter()
@router.get('/api/admin/mail/diagnostics')
def diagnostics(req:Request):
 with DB() as s:require(req,s,'audit.view')
 sender=parseaddr(os.getenv('SMTP_FROM',''))[1]
 backend=os.getenv('EMAIL_BACKEND','smtp');key=os.getenv('RESEND_API_KEY','')
 result={'backend':backend,'sender':sender,'api_key_configured':bool(key),'auto_drain':os.getenv('AUTO_DRAIN_OUTBOX','').lower()=='true','public_base_url_configured':bool(os.getenv('PUBLIC_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL')),'checks':[]}
 if backend!='resend':result['checks'].append('Render deployment should use EMAIL_BACKEND=resend; SMTP may be blocked.')
 if not key:result['checks'].append('RESEND_API_KEY is missing.')
 if not sender:result['checks'].append('SMTP_FROM is missing.')
 if sender.endswith('@resend.dev'):result['checks'].append('Resend test sender restricts recipients. Use your verified sending domain.')
 result['checks'].append('Provider acceptance is not inbox delivery. Review Resend delivery/bounce events and DNS verification for this sender domain.')
 return result
@router.post('/api/admin/mail/{id}/retry')
def retry(id:str,req:Request):
 with DB() as s:
  u=require(req,s,'audit.view');n=s.get(Notification,id)
  if not n:raise HTTPException(404,'Message not found')
  if n.status not in ('failed','pending'):raise HTTPException(409,'Only pending or failed messages can be retried. Review uncertain sends in Resend first.')
  if n.attempts>=5:raise HTTPException(409,'Retry limit reached; investigate the provider error before further sends')
  n.next_retry_at=utc();audit(s,u.id,'mail.retry_requested',id,{});s.commit()
 from .jobs import process_queue
 return process_queue()
