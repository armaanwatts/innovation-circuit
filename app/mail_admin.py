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
 result={'backend':backend,'sender':sender,'api_key_configured':bool(key),'webhook_configured':bool(os.getenv('RESEND_WEBHOOK_SECRET')),'auto_drain':os.getenv('AUTO_DRAIN_OUTBOX','').lower()=='true','public_base_url_configured':bool(os.getenv('PUBLIC_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL')),'storage_backend':os.getenv('STORAGE_BACKEND','local'),'storage_configured':bool(os.getenv('CLOUDINARY_URL')),'checks':[]}
 if backend!='resend':result['checks'].append('Render deployment should use EMAIL_BACKEND=resend; SMTP may be blocked.')
 if not key:result['checks'].append('RESEND_API_KEY is missing.')
 if not sender:result['checks'].append('SMTP_FROM is missing.')
 if not os.getenv('CLOUDINARY_URL'):result['checks'].append('CLOUDINARY_URL is missing; persistent image/video uploads are not configured.')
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

@router.post('/api/admin/mail/check-domain')
def check_domain(req:Request):
 with DB() as s:require(req,s,'audit.view')
 import httpx
 sender=parseaddr(os.getenv('SMTP_FROM',''))[1]
 domain=sender.rsplit('@',1)[-1] if '@' in sender else ''
 if not domain:raise HTTPException(422,'Configure SMTP_FROM first')
 result={'domain':domain,'provider_status':'unknown','records':[],'dmarc':'not checked'}
 key=os.getenv('RESEND_API_KEY','')
 if not key:raise HTTPException(503,'RESEND_API_KEY is missing')
 try:
  headers={'Authorization':'Bearer '+key}
  listing=httpx.get('https://api.resend.com/domains',headers=headers,timeout=10)
  if listing.status_code in (401,403):
   result['provider_status']='Cannot inspect domains with this API key; check sender verification in Resend.'
  else:
   listing.raise_for_status();match=next((x for x in listing.json().get('data',[]) if x.get('name')==domain),None)
   if match:
    details=httpx.get('https://api.resend.com/domains/'+match['id'],headers=headers,timeout=10);details.raise_for_status();d=details.json();result['provider_status']=d.get('status','unknown');result['records']=[{k:x.get(k) for k in ('record','name','type','status')} for x in d.get('records',[])]
   else:result['provider_status']='Sender domain not present in the visible domains. Verify it in the connected Resend account.'
 except Exception:result['provider_status']='Unable to inspect provider settings; check the Resend dashboard.'
 try:
  import dns.resolver
  values=dns.resolver.resolve('_dmarc.'+domain,'TXT',lifetime=4)
  result['dmarc']='Published' if any('V=DMARC1' in str(x).upper() for x in values) else 'No DMARC policy detected'
 except Exception:result['dmarc']='Could not confirm a DMARC record; review your DNS settings.'
 return result
