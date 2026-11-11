"""Resend over HTTPS; no SMTP ports or credentials in errors."""
import base64, os
from pathlib import Path
from email.utils import formataddr, parseaddr
import httpx
from fastapi import HTTPException
from .mail_templates import render_html_email,ticket_email_parts

def send(to,subject,body,*,idempotency_key=None):
    key=os.getenv('RESEND_API_KEY','').strip()
    sender=parseaddr(os.getenv('SMTP_FROM',''))[1]
    if not key or not sender:raise HTTPException(503,'Email delivery is not configured')
    if any('\n' in v or '\r' in v for v in (to,subject,sender)):
        raise HTTPException(400,'Invalid email header')
    clean_body,ticket_png,ticket_ref=ticket_email_parts(body)
    payload={'from':formataddr((os.getenv('SMTP_FROM_NAME','Innovation Circuit'),sender)),
        'to':[to],'subject':subject,'text':clean_body,'html':render_html_email(subject,body)}
    if os.getenv('SMTP_REPLY_TO'):payload['reply_to']=os.environ['SMTP_REPLY_TO']
    logo=Path(__file__).parent/'assets'/'innovation-circuit-logo-email.gif'
    if logo.is_file():payload['attachments']=[{'filename':'innovation-circuit-logo.gif',
        'content':base64.b64encode(logo.read_bytes()).decode(),
        'content_type':'image/gif','content_id':'ic-logo@theinnovationcircle.online'}]
    if ticket_png:payload.setdefault('attachments',[]).append({'filename':ticket_ref+'.png','content':base64.b64encode(ticket_png).decode(),'content_type':'image/png','content_id':'ic-ticket-qr'})
    headers={'Authorization':'Bearer '+key}
    if idempotency_key:headers['Idempotency-Key']=idempotency_key
    try:
        response=httpx.post('https://api.resend.com/emails',json=payload,headers=headers,timeout=10)
        if response.status_code>=400:
            reason={401:'Email API credential is invalid',403:'Email sender or recipient is not authorised; verify your Resend domain',422:'Email provider rejected message configuration',429:'Email provider rate limit reached'}.get(response.status_code,'Email provider temporarily unavailable')
            raise HTTPException(503,reason)
        response.raise_for_status()
        if not response.json().get('id'):raise ValueError('Missing acceptance ID')
    except HTTPException:raise
    except Exception:
        raise HTTPException(503,'Email provider could not accept this message; please retry') from None

    provider_id=response.json()['id']
    try:
        from .mail_receipts import accepted
        accepted(provider_id,to,subject)
    except Exception:pass # Diagnostics must not turn an accepted message into a send failure.
    return provider_id
