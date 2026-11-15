import os,tempfile
os.environ.setdefault('APP_SECRET','test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
os.environ['COOKIE_SECURE']='false'
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role

@pytest.fixture(autouse=True)
def isolate_content_tests():
 yield
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)

def test_pages_settings_social_and_preserved_project_fields():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine);secret=totp_secret()
 with DB() as s:
  u=User(id=new_id(),name='Root',email='content@example.com',pass_hash=ph.hash('long-password-123'),totp_secret=secret,active=True);s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 with TestClient(app) as c:
  login=c.post('/api/admin/login',json={'email':'content@example.com','password':'long-password-123','totp':get_totp(secret)});h={'X-CSRF-Token':login.json()['csrf']}
  page={'kind':'page','slug':'about','data':{'title':'About us','body':'ICRICH1:<h2>Our story</h2><script>bad()</script>'}}
  made=c.post('/api/admin/site/items',headers=h,json=page);assert made.status_code==200,made.text
  id=made.json()['id'];fallback=c.get('/about',follow_redirects=False)
  assert fallback.status_code==307 and fallback.headers['location']=='/#about'
  divisions=c.get('/divisions',follow_redirects=False)
  assert divisions.status_code==307 and divisions.headers['location']=='/#disciplines'
  assert c.post('/api/admin/site/items/'+id+'/publish',headers={**h,'X-Content-Version':made.json()['updated_at']}).status_code==200
  result=c.get('/about');assert result.status_code==200 and '<h2>Our story</h2>' in result.text and 'bad()' not in result.text
  for kind,path in [('division','/divisions/ai'),('story','/stories/ai'),('announcement','/announcements/ai')]:
   made=c.post('/api/admin/site/items',headers=h,json={'kind':kind,'slug':'ai','data':{'title':kind,'body':'Details'}});assert made.status_code==200,made.text
   assert c.post('/api/admin/site/items/'+made.json()['id']+'/publish',headers=h).status_code==200
   assert c.get(path).status_code==200
  assert c.put('/api/admin/form-drafts/event',headers=h,json={'data':{'title':'Partial event'}}).status_code==200
  assert c.get('/api/admin/form-drafts/event').json()['data']['title']=='Partial event'
  assert c.put('/api/admin/form-drafts/event',headers=h,json={'data':{'password':'do not store'}}).status_code==422
  assert c.delete('/api/admin/form-drafts/event',headers=h).status_code==200
  assert c.get('/api/admin/form-drafts/event').json()['data']=={}
  for bad in ['javascript:alert(1)','http://unsafe.example']:
   assert c.post('/api/admin/site/items',headers=h,json={'kind':'settings','slug':'cta','data':{'key':'hero_cta_url','value':bad}}).status_code==422
  social={'kind':'social','slug':'our-post','data':{'title':'Our reel','platform':'instagram','url':'https://www.instagram.com/reel/Abc123/','homepage':'no','featured':'yes'}}
  made=c.post('/api/admin/site/items',headers=h,json=social);assert made.status_code==200,made.text
  id=made.json()['id'];assert c.post('/api/admin/site/items/'+id+'/publish',headers=h).status_code==200
  assert c.get('/data/social.json').json()['posts']==[]
  social['data']['homepage']='yes';assert c.put('/api/admin/site/items/'+id,headers=h,json=social).status_code==200
  assert c.post('/api/admin/site/items/'+id+'/publish',headers=h).status_code==200
  assert len(c.get('/data/social.json').json()['posts'])==1
  project=c.post('/api/admin/community',headers=h,json={'kind':'project','slug':'my-project','data':{'title':'Project','mentor':'Faculty Mentor','consent':True}}).json()
  legacy={'kind':'project','slug':'my-project','data':{'title':'Updated','description':'Details'}}
  assert c.put('/api/admin/site/items/'+project['id'],headers=h,json=legacy).status_code==200
  assert c.post('/api/admin/site/items/'+project['id']+'/publish',headers={**h,'X-Content-Version':project['updated_at']}).status_code==409
  assert c.post('/api/admin/site/items/'+project['id']+'/publish',headers=h).status_code==200
  public_project=c.get('/api/site/public').json()['project'][0]
  assert 'owner_id' not in public_project and 'editors' not in public_project and 'review_note' not in public_project
  assert 'Faculty Mentor' in c.get('/projects/my-project').text

def test_approved_profile_identity_propagates_to_linked_event_after_rename():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine);secret=totp_secret()
 with DB() as s:
  u=User(id=new_id(),name='Root',email='relations@example.com',pass_hash=ph.hash('long-password-123'),totp_secret=secret,active=True);s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 with TestClient(app) as c:
  login=c.post('/api/admin/login',json={'email':'relations@example.com','password':'long-password-123','totp':get_totp(secret)});h={'X-CSRF-Token':login.json()['csrf']}
  event={'title':'Linked event','slug':'linked-event','category':'Workshop','start':'2027-05-24T13:30:00+05:30','capacity':40,'speakers':[{'name':'Original Member','designation':'Speaker'}],'tickets':[{'name':'General','capacity':40,'price':0,'payment_method':'manual'}]}
  created=c.post('/api/admin/events',headers=h,json=event);assert created.status_code==200,created.text
  assert c.post('/api/admin/events/linked-event/publish',headers=h).status_code==200
  person={'kind':'person','slug':'original-member','data':{'name':'Original Member','position':'Division Lead','events':['linked-event'],'consent':True}}
  profile=c.post('/api/admin/community',headers=h,json=person);assert profile.status_code==200,profile.text
  id=profile.json()['id'];assert c.post('/api/admin/community/'+id+'/publish',headers=h).status_code==200
  detail=c.get('/api/events/linked-event').json();assert detail['speakers'][0]['designation']=='Division Lead'
  person['data']['name']='Updated Member'
  assert c.put('/api/admin/community/'+id,headers=h,json=person).status_code==200
  assert c.post('/api/admin/community/'+id+'/publish',headers=h).status_code==200
  detail=c.get('/api/events/linked-event').json();assert detail['speakers'][0]['name']=='Updated Member'
  assert detail['speakers'][0]['profile_url']=='/people/original-member'
