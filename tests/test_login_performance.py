from fastapi.testclient import TestClient
from sqlalchemy import event,select
from app.main import app
from app.core import DB,engine,ph,new_id,get_totp,permitted
from app.models import Base,User,Role,Event,PermissionOverride,RoleDefinition

def test_permission_query_budget_and_snapshot_invalidation():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 with DB() as s:
  root=User(id=new_id(),name='Root',email='performance@example.com',pass_hash=ph.hash('test-password-long-123'),totp_secret='JBSWY3DPEHPK3PXP',active=True)
  member=User(id=new_id(),name='Desk',email='desk-performance@example.com',pass_hash=ph.hash('test-password-long-123'),totp_secret='JBSWY3DPEHPK3PXP',active=True);s.add_all([root,member]);s.flush();root_id=root.id;member_id=member.id
  s.add(Role(id=new_id(),user_id=root.id,role='superadmin',scope_kind='society',scope_id='*'));s.add(Role(id=new_id(),user_id=member.id,role='checkin_staff',scope_kind='society',scope_id='*'))
  s.add(PermissionOverride(id=new_id(),user_id=member.id,capability='checkin.access',state='deny',scope_kind='event',scope_id='event-one'))
  s.add(PermissionOverride(id=new_id(),user_id=member.id,capability='finance.view',state='allow',scope_kind='event',scope_id='event-one'))
  for i in range(8):s.add(Event(id=new_id(),slug='perf-'+str(i),title='Performance fixture',category='Session',created_by=root.id,start='2027-01-01T10:00:00Z',capacity=10))
  s.commit()
 with DB() as s:
  assert not permitted(s,member_id,'checkin.access','event','event-one')
  assert permitted(s,member_id,'checkin.access','event','event-two')
  assert permitted(s,member_id,'finance.view','event','event-one')
  assert not permitted(s,member_id,'finance.view','event','event-two')
  role=s.scalar(select(Role).where(Role.user_id==member_id));s.delete(role)
  assert not permitted(s,member_id,'checkin.access','event','event-two')
  s.rollback();assert permitted(s,member_id,'checkin.access','event','event-two')
  s.add(RoleDefinition(key='fixture_role',label='Fixture role',permissions_json='["projects.edit"]',created_by=root_id));s.add(Role(id=new_id(),user_id=member_id,role='fixture_role',scope_kind='society',scope_id='*'));s.flush()
  assert permitted(s,member_id,'projects.edit')
  definition=s.get(RoleDefinition,'fixture_role');definition.permissions_json='[]'
  assert not permitted(s,member_id,'projects.edit')
  s.rollback()
 queries=[]
 def count(conn,cursor,statement,*args):queries.append(statement)
 event.listen(engine,'before_cursor_execute',count)
 try:
  with TestClient(app) as c:
   result=c.post('/api/admin/login',json={'email':'performance@example.com','password':'test-password-long-123','totp':get_totp('JBSWY3DPEHPK3PXP')});assert result.status_code==200
   for _ in range(2):
    queries.clear();assert c.get('/api/admin/me').status_code==200
    assert len(queries)<=8
    assert sum('FROM roles' in q for q in queries)==1 # Fresh check on EACH request.
   queries.clear();r=c.get('/api/admin/events');assert r.status_code==200 and len(r.json())==8
   assert sum('FROM roles' in q for q in queries)==1
 finally:event.remove(engine,'before_cursor_execute',count)
