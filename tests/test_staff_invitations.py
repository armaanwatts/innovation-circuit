import os,tempfile,re
os.environ.setdefault('APP_SECRET','test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
os.environ['COOKIE_SECURE']='false'
import pytest
from datetime import timedelta
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.models import Base,User,Role,StaffInvitation,Notification
from app.core import DB,engine,new_id,ph,totp_secret,get_totp,utc

@pytest.fixture
def staff_client(monkeypatch):
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine);secret=totp_secret();uid=new_id()
 with DB() as s:
  s.add(User(id=uid,name='Admin',email='admin@example.com',pass_hash=ph.hash('secure-original-123'),totp_secret=secret,active=True));s.flush();s.add(Role(id=new_id(),user_id=uid,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 sent=[]
 monkeypatch.setattr('app.staff_invitations.email_send',lambda to,subject,body,**kw:sent.append((to,body)))
 with TestClient(app) as c:
  login=c.post('/api/admin/login',json={'email':'admin@example.com','password':'secure-original-123','totp':get_totp(secret)});h={'X-CSRF-Token':login.json()['csrf']}
  yield c,h,sent,uid

def send(c,h,sent,email='new@example.com'):
 r=c.post('/api/admin/staff-invitations',headers=h,json={'name':'New Staff','email':email,'role':'organiser'});assert r.status_code==200,r.text
 return r.json(),re.search(r'/staff-invitation#([A-Za-z0-9_-]+)',sent[-1][1])[1]

def test_email_password_and_verified_mfa_required_before_activation(staff_client):
 c,h,sent,uid=staff_client
 assert c.post('/api/admin/staff-invitations',json={'name':'New Staff','email':'new@example.com','role':'organiser'}).status_code==403
 r,token=send(c,h,sent);assert r['delivery']=='sent'
 with DB() as s:
  assert not s.scalar(select(User).where(User.email=='new@example.com'))
  inv=s.get(StaffInvitation,r['id']);assert token not in inv.token_hash and not inv.secret
 assert c.get('/staff-invitation').status_code==200
 details=c.post('/api/staff-invitations/setup',json={'token':token});assert details.status_code==200
 d=details.json();assert d['qr'].startswith('data:image/png;base64,') and d['email']=='new@example.com'
 assert c.post('/api/staff-invitations/accept',json={'token':token,'password':'new-password-123','code':'invalid'}).status_code==422
 result=c.post('/api/staff-invitations/accept',json={'token':token,'password':'new-password-123','code':get_totp(d['secret'])});assert result.status_code==200,result.text
 assert c.post('/api/staff-invitations/setup',json={'token':token}).status_code==410
 with DB() as s:
  user=s.scalar(select(User).where(User.email=='new@example.com'));assert user and user.active and ph.verify(user.pass_hash,'new-password-123')
  assert s.get(StaffInvitation,r['id']).secret==''
 assert c.post('/api/admin/login',json={'email':'new@example.com','password':'new-password-123','totp':get_totp(d['secret'])}).status_code==200

def test_revoked_expired_and_demoted_inviter_cannot_grant_access(staff_client):
 c,h,sent,uid=staff_client;r,token=send(c,h,sent)
 assert c.post('/api/admin/staff-invitations/'+r['id']+'/revoke',headers=h,json={}).status_code==200
 assert c.post('/api/staff-invitations/setup',json={'token':token}).status_code==410
 r,token=send(c,h,sent,'expired@example.com')
 with DB() as s:row=s.get(StaffInvitation,r['id']);row.expires_at=utc()-timedelta(seconds=1);s.commit()
 assert c.post('/api/staff-invitations/setup',json={'token':token}).status_code==410
 r,token=send(c,h,sent,'demoted@example.com')
 with DB() as s:user=s.get(User,uid);user.active=False;s.commit()
 assert c.post('/api/staff-invitations/setup',json={'token':token}).status_code==410

def test_delivery_failures_are_visible_and_codes_are_bounded(staff_client,monkeypatch):
 c,h,sent,uid=staff_client;r,token=send(c,h,sent)
 details=c.post('/api/staff-invitations/setup',json={'token':token}).json();wrong='000000' if get_totp(details['secret'])!='000000' else '111111'
 for _ in range(8):assert c.post('/api/staff-invitations/accept',json={'token':token,'password':'new-password-123','code':wrong}).status_code==400
 assert c.post('/api/staff-invitations/accept',json={'token':token,'password':'new-password-123','code':get_totp(details['secret'])}).status_code==429
 monkeypatch.setattr('app.staff_invitations.email_send',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('provider failed')))
 r=c.post('/api/admin/staff-invitations',headers=h,json={'name':'Failed Mail','email':'failed@example.com','role':'organiser'});assert r.status_code==200 and r.json()['delivery']=='failed'
 listed=c.get('/api/admin/staff-invitations').json();assert next(x for x in listed if x['email']=='failed@example.com')['delivery']=='failed'
 assert all('secret' not in x and 'token_hash' not in x for x in listed)
