import json
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role,PersonIdentity,SiteContent
from app.person_identity import migrate_identities

def test_shared_identity_mentions_permissions_and_publication():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 secret=totp_secret();editor_secret=totp_secret()
 with DB() as s:
  root=User(id=new_id(),name='Same Name',email='identity-root@example.com',pass_hash=ph.hash('test-password-long-123'),totp_secret=secret,active=True)
  editor=User(id=new_id(),name='Same Name',email='identity-editor@example.com',pass_hash=ph.hash('test-password-long-123'),totp_secret=editor_secret,active=True)
  s.add_all([root,editor]);s.flush();s.add(Role(id=new_id(),user_id=root.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit();root_id=root.id;editor_id=editor.id
 with TestClient(app) as c,TestClient(app) as e,TestClient(app) as public:
  def login(client,email,secret):
   r=client.post('/api/admin/login',json={'email':email,'password':'test-password-long-123','totp':get_totp(secret)});assert r.status_code==200;return {'X-CSRF-Token':r.json()['csrf']}
  h=login(c,'identity-root@example.com',secret);eh=login(e,'identity-editor@example.com',editor_secret)
  person={'kind':'person','slug':'original-address','data':{'name':'Same Name','username':'@shared-person','account_id':editor_id,'owner_id':editor_id,'consent':True,'leadership':True}}
  r=c.post('/api/admin/community',json=person,headers=h);assert r.status_code==200,r.text
  pid=r.json()['id'];assert r.json()['draft']['username']=='shared-person'
  # Account association does not add roles or grant a permission.
  with DB() as s:
   assert s.scalar(select(Role.id).where(Role.user_id==editor_id)) is None
   assert s.get(PersonIdentity,pid).account_id==editor_id
  assert public.get('/people/original-address').status_code==404
  duplicate={**person,'slug':'other-address'}
  assert c.post('/api/admin/community',json=duplicate,headers=h).status_code==409
  duplicate['data']={**person['data'],'username':'other-person'}
  assert c.post('/api/admin/community',json=duplicate,headers=h).status_code==409
  duplicate['data'].pop('account_id');r=c.post('/api/admin/community',json=duplicate,headers=h);assert r.status_code==200,r.text
  second=r.json()['id']
  with DB() as s:assert s.get(PersonIdentity,second).account_id is None
  forged={**person,'data':{**person['data'],'username':'stolen-handle'}}
  assert e.put('/api/admin/community/'+pid,json=forged,headers=eh).status_code==403
  assert c.post('/api/admin/community/'+pid+'/publish',headers=h).status_code==200
  person['data']['username']='renamed-person'
  assert c.put('/api/admin/community/'+pid,json=person,headers=h).status_code==200
  assert public.get('/api/community?kind=person').json()[0]['username']=='shared-person'
  project={'kind':'project','slug':'linked-project','data':{'title':'Linked project','team':['@renamed-person'],'consent':True}}
  r=c.post('/api/admin/community',headers=h,json=project);assert r.status_code==200,r.text
  project_id=r.json()['id'];assert r.json()['draft']['team_ids']==[pid]
  assert c.post('/api/admin/community/'+project_id+'/publish',headers=h).status_code==200
  assert 'Same Name' in public.get('/projects/linked-project').text
  project['data']['team']=['@does-not-exist']
  assert c.put('/api/admin/community/'+project_id,headers=h,json=project).status_code==422
  person['data']['username']='final-handle'
  assert c.put('/api/admin/community/'+pid,json=person,headers=h).status_code==200
  assert c.post('/api/admin/community/'+pid+'/publish',headers=h).status_code==200
  page=public.get('/projects/linked-project').text;assert '@final-handle' in page and '/people/original-address' in page
  assert 'Linked project' in public.get('/people/original-address').text
  public_data=public.get('/api/community?kind=person').json()[0]
  assert not set(public_data)&{'account_id','owner_id','editors'}
  assert editor_id not in json.dumps(public_data) and 'identity-editor@example.com' not in json.dumps(public_data)
  directory=c.get('/api/admin/people-directory',headers=h).json();assert any(x['id']==pid and x['username']=='final-handle' for x in directory)
  assert all('email' not in p and 'account_id' not in p for p in directory)
  staff=c.get('/api/admin/people',headers=h).json();assert next(x for x in staff if x['id']==editor_id)['username']=='final-handle'
  # Existing leadership listings can reference the same canonical person.
  legacy={'kind':'faculty','slug':'linked-faculty','data':{'name':'Old duplicated name','profile_id':pid}}
  r=c.post('/api/admin/site/items',headers=h,json=legacy);assert r.status_code==200,r.text
  assert c.post('/api/admin/site/items/'+r.json()['id']+'/publish',headers=h).status_code==200
  linked=public.get('/api/site/public').json()['faculty'][0];assert linked['name']=='Same Name' and linked['profile_url']=='/people/original-address'
  # Removing a team member is explicit and persists.
  project['data'].update(team=[],team_ids=[])
  assert c.put('/api/admin/community/'+project_id,headers=h,json=project).status_code==200
  assert c.post('/api/admin/community/'+project_id+'/publish',headers=h).status_code==200
  assert 'Meet the team' not in public.get('/projects/linked-project').text
  assert c.delete('/api/admin/community/'+second,headers=h).status_code==200
  with DB() as s:assert s.get(PersonIdentity,second) is None
 migrate_identities();migrate_identities()
 with DB() as s:assert s.get(PersonIdentity,pid).username=='final-handle'
