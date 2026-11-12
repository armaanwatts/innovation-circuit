from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp,role_permissions
from app.models import Base,User,Role,PermissionOverride,Audit

def test_builtin_removal_is_superadmin_only_and_preserves_assignments():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 users=[]
 with DB() as s:
  for name in ('root','access-manager','assigned'):
   secret=totp_secret();u=User(id=new_id(),name=name,email=name+'@roles.example.com',pass_hash=ph.hash('test-password-long-123'),totp_secret=secret,active=True);s.add(u);s.flush();users.append((u.id,secret))
  s.add(Role(id=new_id(),user_id=users[0][0],role='superadmin',scope_kind='society',scope_id='*'))
  s.add(PermissionOverride(id=new_id(),user_id=users[1][0],capability='permissions.manage',state='allow',scope_kind='society',scope_id='*'))
  role=Role(id=new_id(),user_id=users[2][0],role='mentor',scope_kind='event',scope_id='test-event');s.add(role);s.commit();rid=role.id
 with TestClient(app) as root,TestClient(app) as manager:
  def login(c,name,secret):
   r=c.post('/api/admin/login',json={'email':name+'@roles.example.com','password':'test-password-long-123','totp':get_totp(secret)});assert r.status_code==200;return {'X-CSRF-Token':r.json()['csrf']}
  h=login(root,'root',users[0][1]);mh=login(manager,'access-manager',users[1][1])
  assert manager.delete('/api/admin/role-templates/finance_admin',headers=mh).status_code==403
  assert root.delete('/api/admin/role-templates/finance_admin').status_code==403
  assert root.delete('/api/admin/role-templates/superadmin',headers=h).status_code==409
  assert root.delete('/api/admin/role-templates/mentor',headers=h).status_code==409
  with DB() as s:assert s.get(Role,rid) is not None
  assert root.delete('/api/admin/role-templates/finance_admin',headers=h).status_code==200
  me=root.get('/api/admin/me').json();assert 'finance_admin' not in me['role_options'] and any(r['key']=='finance_admin' for r in me['removed_roles'])
  with DB() as s:assert not role_permissions(s,'finance_admin')
  grant={'role':'finance_admin','scope_kind':'society','scope_id':'*'}
  assert root.post('/api/admin/people/'+users[2][0]+'/roles',json=grant,headers=h).status_code==400
  assert root.post('/api/admin/people',json={'name':'Never created','email':'never-created@roles.example.com','password':'test-password-long-123','role':'finance_admin'},headers=h).status_code==400
  assert manager.post('/api/admin/role-templates/finance_admin/restore',headers=mh).status_code==403
  assert root.post('/api/admin/role-templates/finance_admin/restore',headers=h).status_code==200
  assert 'finance_admin' in root.get('/api/admin/me').json()['role_options']
  with DB() as s:assert 'finance.manage' in role_permissions(s,'finance_admin')
  assert root.delete('/api/admin/people/'+users[2][0]+'/roles/'+rid,headers=h).status_code==200
  assert root.delete('/api/admin/role-templates/mentor',headers=h).status_code==200
  assert root.delete('/api/admin/people/'+users[0][0]+'/roles/'+next(r['id'] for p in root.get('/api/admin/people').json() if p['id']==users[0][0] for r in p['roles']),headers=h).status_code==409
 with TestClient(app) as restarted:
  h=login(restarted,'root',users[0][1]);assert 'mentor' not in restarted.get('/api/admin/me').json()['role_options']
 with DB() as s:
  assert s.scalar(select(User.id).where(User.email=='never-created@roles.example.com')) is None
  assert s.scalar(select(Audit.id).where(Audit.action=='role_template.built_in_removed'))
