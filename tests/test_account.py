import os,tempfile,base64
os.environ.setdefault('APP_SECRET','test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
os.environ['COOKIE_SECURE']='false'
from fastapi.testclient import TestClient
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role

def test_account_changes_and_setup_qr():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 secret=totp_secret();password='original-password-123'
 with DB() as s:
  u=User(id=new_id(),name='Original Name',email='account@example.com',pass_hash=ph.hash(password),totp_secret=secret,active=True)
  s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 with TestClient(app) as c, TestClient(app) as other:
  assert c.put('/api/admin/account/profile',json={'name':'New Name'}).status_code==401
  credentials={'email':'account@example.com','password':password,'totp':get_totp(secret)}
  login=c.post('/api/admin/login',json=credentials);assert login.status_code==200
  assert other.post('/api/admin/login',json=credentials).status_code==200
  headers={'X-CSRF-Token':login.json()['csrf']}
  assert c.put('/api/admin/account/profile',json={'name':'New Name'}).status_code==403
  assert c.put('/api/admin/account/profile',headers=headers,json={'name':'   '}).status_code==422
  assert c.put('/api/admin/account/profile',headers=headers,json={'name':'New Name'}).status_code==200
  me=c.get('/api/admin/me').json();assert me['name']=='New Name'
  headers={'X-CSRF-Token':me['csrf']}
  staff=c.post('/api/admin/people',headers=headers,json={'name':'New Staff','email':'staff@example.com','password':'staff-password-123','role':'organiser'})
  assert staff.status_code==200,staff.text
  assert base64.b64decode(staff.json()['totp_qr'].split(',')[1]).startswith(b'\x89PNG')
  change={'current_password':'wrong','new_password':'replacement-password-123','totp':get_totp(secret)}
  assert c.post('/api/admin/account/password',headers=headers,json=change).status_code==400
  change['current_password']=password
  assert c.post('/api/admin/account/password',json=change).status_code==403
  assert c.post('/api/admin/account/password',headers=headers,json=change).status_code==200
  assert c.get('/api/admin/me').status_code==401
  assert other.get('/api/admin/me').status_code==401
  credentials['password']='replacement-password-123';credentials['totp']=get_totp(secret)
  assert c.post('/api/admin/login',json=credentials).status_code==200
