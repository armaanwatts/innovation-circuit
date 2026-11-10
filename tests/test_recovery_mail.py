import os,tempfile,re
os.environ.setdefault('APP_SECRET','test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
os.environ['COOKIE_SECURE']='false'
from fastapi.testclient import TestClient
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User
import app.account_recovery as recovery

def test_password_reset_requires_email_and_mfa(monkeypatch):
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 secret=totp_secret();sent=[]
 monkeypatch.setattr(recovery,'email_send',lambda to,subject,body:sent.append(body))
 with DB() as s:s.add(User(id=new_id(),name='Admin',email='admin@example.com',pass_hash=ph.hash('old-long-password'),totp_secret=secret,active=True));s.commit()
 with TestClient(app) as c:
  unknown=c.post('/api/admin/password-reset/start',json={'email':'missing@example.com'});known=c.post('/api/admin/password-reset/start',json={'email':'admin@example.com'})
  assert unknown.status_code==known.status_code==200
  assert unknown.json()['message']==known.json()['message']
  code=re.search(r'code is (\d{6})',sent[0]).group(1)
  finish={'challenge_id':known.json()['challenge_id'],'code':code,'totp':'000000','password':'new-long-password'}
  assert c.post('/api/admin/password-reset/finish',json=finish).status_code==400
  finish['totp']=get_totp(secret)
  assert c.post('/api/admin/password-reset/finish',json=finish).status_code==200
  assert c.post('/api/admin/password-reset/finish',json=finish).status_code==400
  assert c.post('/api/admin/login',json={'email':'admin@example.com','password':'new-long-password','totp':get_totp(secret)}).status_code==200
