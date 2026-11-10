import os,tempfile
os.environ['COOKIE_SECURE']='false'
os.environ.setdefault('APP_SECRET','test-only-cloud-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
from pathlib import Path
from datetime import timedelta
import httpx,pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import storage, resend_transport, jobs
from app.main import app
from app.core import DB,engine,utc,new_id
from app.models import Base,Notification

def test_resend_cid_and_idempotency(monkeypatch):
 monkeypatch.setenv('RESEND_API_KEY','test-key')
 monkeypatch.setenv('SMTP_FROM','events@example.com')
 captured={}
 def post(url,**kw):
  captured.update(kw);assert url=='https://api.resend.com/emails'
  return httpx.Response(200,json={'id':'accepted'},request=httpx.Request('POST',url))
 monkeypatch.setattr(resend_transport.httpx,'post',post)
 resend_transport.send('guest@example.com','Verification','Your Innovation Circuit verification code is 123456.',idempotency_key='ic/test')
 assert captured['headers']['Idempotency-Key']=='ic/test'
 assert captured['json']['attachments'][0]['content_id']=='ic-logo@theinnovationcircle.online'
 assert 'cid:ic-logo@theinnovationcircle.online' in captured['json']['html']
 def failed(*a,**kw):raise RuntimeError('sensitive provider detail')
 monkeypatch.setattr(resend_transport.httpx,'post',failed)
 with pytest.raises(HTTPException) as exc:resend_transport.send('guest@example.com','Hi','Body')
 assert 'sensitive' not in exc.value.detail

def test_storage_survives_cache_loss(monkeypatch,tmp_path):
 import cloudinary,cloudinary.uploader
 cloudinary.config(cloud_name='test',api_key='test',api_secret='test',secure=True)
 monkeypatch.setenv('STORAGE_BACKEND','cloudinary')
 monkeypatch.setattr(storage,'ROOT',tmp_path)
 saved={}
 def upload(path,**kw):
  assert kw['type']=='authenticated' and kw['resource_type']=='raw'
  saved['bytes']=Path(path).read_bytes();saved['id']=kw['public_id'];return {}
 monkeypatch.setattr(cloudinary.uploader,'upload',upload)
 path=tmp_path/'data/certificates/test.pdf';path.parent.mkdir(parents=True);path.write_bytes(b'private pdf')
 storage.persist(path);path.unlink()
 def stream(method,url,**kw):
  assert '/raw/authenticated/s--' in url
  class Context:
   def __enter__(self):return httpx.Response(200,content=saved['bytes'],request=httpx.Request('GET',url))
   def __exit__(self,*a):pass
  return Context()
 monkeypatch.setattr(storage.httpx,'stream',stream)
 assert storage.local_path(path).read_bytes()==b'private pdf'
 assert storage.public_id('/Users/old/project/data/certificates/test.pdf')==saved['id']
 with pytest.raises(ValueError):storage.public_id(tmp_path/'data/../../outside.txt')

def test_queue_retries_and_scheduler_auth(monkeypatch):
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 monkeypatch.setattr(jobs.time,'sleep',lambda _:None)
 attempts=[]
 def send(to,subject,body,**kw):attempts.append(kw['idempotency_key'])
 monkeypatch.setattr(jobs,'email_send',send)
 with DB() as s:
  s.add(Notification(id='ready',recipient='one@example.com',subject='hi',body='body'))
  s.add(Notification(id='future',recipient='two@example.com',subject='hi',body='body',next_retry_at=utc()+timedelta(hours=1)))
  s.commit()
 assert jobs.process_queue()=={'processed':1,'failed':0}
 assert jobs.process_queue()=={'processed':0,'failed':0}
 assert attempts==['ic-outbox/ready']
 with DB() as s:
  assert s.get(Notification,'ready').status=='sent'
  assert s.get(Notification,'future').status=='pending'
 monkeypatch.setenv('JOB_SECRET','x'*40)
 with TestClient(app) as c:
  assert c.post('/api/internal/mail-queue').status_code==401
  assert c.post('/api/internal/mail-queue',headers={'Authorization':'Bearer '+'x'*40}).status_code==200

def test_queue_failure_backoff(monkeypatch):
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 monkeypatch.setattr(jobs.time,'sleep',lambda _:None)
 def fail(*a,**kw):raise RuntimeError('secret')
 monkeypatch.setattr(jobs,'email_send',fail)
 with DB() as s:s.add(Notification(id='failure',recipient='test@example.com',subject='hi',body='body'));s.commit()
 assert jobs.process_queue()=={'processed':1,'failed':1}
 with DB() as s:
  n=s.get(Notification,'failure');assert n.status=='failed' and n.attempts==1
  assert 'secret' not in n.last_error
 assert jobs.process_queue()=={'processed':0,'failed':0}

def test_mutation_drains_queue_after_response(monkeypatch):
 from threading import Event
 startup=Event()
 calls=[]
 monkeypatch.setenv('AUTO_DRAIN_OUTBOX','true')
 def queue_run():
  calls.append('run');startup.set();return {'processed':0}
 monkeypatch.setattr(jobs,'process_queue',queue_run)
 app.add_api_route('/api/test-cloud-mutation',lambda:{'ok':True},methods=['POST'])
 with TestClient(app) as c:
  assert startup.wait(2)
  calls.clear()
  assert c.post('/api/test-cloud-mutation').status_code==200
  assert calls==['run']
  assert c.get('/api/health').status_code==200
  assert calls==['run']
