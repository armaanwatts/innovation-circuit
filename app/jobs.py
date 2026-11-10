"""Bounded outbox runs: after mutations and from an authenticated scheduler."""
import hmac, os, threading, time
from datetime import timedelta
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select, or_, text
from .core import DB, engine, utc, aware, email_send
from .models import Notification
router=APIRouter()
_local_lock=threading.Lock()

def process_queue():
    if not _local_lock.acquire(blocking=False):return {'processed':0,'busy':True}
    try:
        # Transaction-scoped advisory lock works with Neon's transaction pooler.
        with engine.begin() as lock_connection:
            if engine.dialect.name=='postgresql' and not lock_connection.scalar(text('SELECT pg_try_advisory_xact_lock(71943201)')):
                return {'processed':0,'busy':True}
            from .cli import reminders
            with DB() as s:
                reminders(s)
                stale=s.scalars(select(Notification).where(Notification.status.in_(['sending','failed']),Notification.attempts>0,Notification.next_retry_at<utc())).all()
                for n in stale:
                    # Past the provider's 24h idempotency window, require review.
                    n.status='review' if aware(n.next_retry_at)<utc()-timedelta(hours=23) else 'failed'
                s.commit()
            processed=0;failed=0;started=time.monotonic()
            while processed<10 and time.monotonic()-started<25:
                with DB() as s:
                    n=s.scalar(select(Notification).where(Notification.status.in_(['pending','failed']),
                        Notification.attempts<5,or_(Notification.next_retry_at==None,Notification.next_retry_at<=utc()))
                        .order_by(Notification.created_at).limit(1).with_for_update(skip_locked=True))
                    if n is None:break
                    n.status='sending';n.attempts+=1;n.next_retry_at=utc()+timedelta(minutes=15)
                    uid,recipient,subject,body=n.id,n.recipient,n.subject,n.body
                    s.commit()
                try:
                    provider_id=email_send(recipient,subject,body,idempotency_key='ic-outbox/'+uid)
                    if provider_id:
                        from .mail_receipts import accepted
                        try:accepted(provider_id,recipient,subject,uid)
                        except Exception:pass
                    status='sent';error=''
                except Exception as exc:
                    status='failed';error=exc.detail if isinstance(exc,HTTPException) and isinstance(exc.detail,str) else 'Provider delivery failed; check Resend dashboard';failed+=1
                with DB() as s:
                    n=s.get(Notification,uid)
                    if n:
                        n.status=status;n.last_error=error
                        if status=='sent':n.sent_at=utc()
                        else:n.next_retry_at=utc()+timedelta(minutes=min(60,2**n.attempts))
                        s.commit()
                processed+=1
                # Reserve provider rate-limit headroom for direct OTPs.
                time.sleep(1)
            return {'processed':processed,'failed':failed}
    finally:_local_lock.release()

@router.post('/api/internal/mail-queue',include_in_schema=False)
def scheduled_queue(req:Request):
    expected=os.getenv('JOB_SECRET','')
    received=req.headers.get('authorization','')
    if len(expected)<32 or not hmac.compare_digest(received,'Bearer '+expected):
        raise HTTPException(401,'Not authorised')
    return process_queue()
