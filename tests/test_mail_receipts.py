import os,tempfile,base64,json
from datetime import datetime,timezone,timedelta
os.environ.setdefault('APP_SECRET','test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
os.environ['COOKIE_SECURE']='false'
from fastapi.testclient import TestClient
from svix.webhooks import Webhook
from app.main import app
from app.core import engine,DB
from app.models import Base,SiteContent
from app.mail_receipts import accepted
from sqlalchemy import select,func

def test_verified_delivery_receipts_reject_forgery_and_replay(monkeypatch):
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 secret='whsec_'+base64.b64encode(b'test-webhook-secret-32-bytes-12345').decode();monkeypatch.setenv('RESEND_WEBHOOK_SECRET',secret)
 wh=Webhook(secret);now=datetime.now(timezone.utc)
 accepted('test-provider-id','member@example.com','Verification','job-123')
 payload=json.dumps({'type':'email.delivered','created_at':now.isoformat(),'data':{'email_id':'test-provider-id'}})
 headers={'svix-id':'msg_test1','svix-timestamp':str(int(now.timestamp())),'svix-signature':wh.sign('msg_test1',now,payload)}
 with TestClient(app) as c:
  assert c.post('/api/webhooks/resend',content=payload).status_code==400
  assert c.post('/api/webhooks/resend',headers=headers,content=payload+' ').status_code==400
  assert c.post('/api/webhooks/resend',headers=headers,content=payload).status_code==200
  assert c.post('/api/webhooks/resend',headers=headers,content=payload).status_code==200
  stale=now-timedelta(hours=1);bad={**headers,'svix-timestamp':str(int(stale.timestamp())),'svix-signature':wh.sign('msg_test1',stale,payload)}
  assert c.post('/api/webhooks/resend',headers=bad,content=payload).status_code==400
  assert c.get('/api/admin/mail/receipts').status_code==401
 with DB() as s:
  r=s.scalar(select(SiteContent).where(SiteContent.kind=='mail_receipt'));d=json.loads(r.draft_json)
  assert d['state']=='delivered' and d['job_id']=='job-123'
  assert s.scalar(select(func.count(SiteContent.id)).where(SiteContent.kind=='mail_hook'))==1
 accepted('test-provider-id','member@example.com','Verification','job-123')
 with DB() as s:
  r=s.scalar(select(SiteContent).where(SiteContent.kind=='mail_receipt'));assert json.loads(r.draft_json)['state']=='delivered'
