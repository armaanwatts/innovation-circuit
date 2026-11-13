import re,json
from sqlalchemy import select
from fastapi.testclient import TestClient
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role,SiteContent

def test_verified_story_submission_review_privacy_and_publication(monkeypatch):
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine);mail=[]
 monkeypatch.setattr('app.public.email_send',lambda *args,**kwargs:mail.append(args))
 secret=totp_secret()
 with DB() as s:
  root=User(id=new_id(),name='Reviewer',email='reviewer@example.com',pass_hash=ph.hash('test-password-long-123'),totp_secret=secret,active=True);s.add(root);s.flush();s.add(Role(id=new_id(),user_id=root.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 with TestClient(app) as c,TestClient(app) as admin:
  assert c.get('/share-story').status_code==200 and '/share-story' in c.get('/stories').text
  assert 'window.ICOpenProfile?.(person,options.faculty)' in c.get('/').text
  assert c.get('/people/armaan-watts').status_code==200
  start=c.post('/api/stories/verification',json={'email':'writer@example.com'});assert start.status_code==200,start.text
  assert c.post('/api/stories/verification',json={'email':'writer@example.com'}).status_code==429
  code=re.search(r'code is (\d{6})',mail[-1][2]).group(1)
  data={'challenge_id':start.json()['challenge_id'],'code':code,'name':'Community Writer','title':'A real project lesson','body':'We learned to prototype an idea together and test it with people before adding more features.','consent':True}
  assert c.post('/api/stories/submissions',json={**data,'consent':False}).status_code==422
  assert c.post('/api/stories/submissions',json={**data,'code':'not-a-code'}).status_code in (400,422)
  r=c.post('/api/stories/submissions',json=data);assert r.status_code==200,r.text;id=r.json()['reference']
  assert c.post('/api/stories/submissions',json=data).json()['reference']==id
  assert c.get('/api/site/public').json()['story']==[]
  assert c.get('/api/admin/review').status_code==401
  login=admin.post('/api/admin/login',json={'email':'reviewer@example.com','password':'test-password-long-123','totp':get_totp(secret)});h={'X-CSRF-Token':login.json()['csrf']}
  row=next(x for x in admin.get('/api/admin/review').json() if x['id']==id)
  assert row['draft']['author_email']=='writer@example.com'
  endpoint='/api/admin/story-submissions/'+id+'/publish'
  assert admin.post(endpoint,json={},headers=h).status_code==409
  h['X-Content-Version']=row['updated_at']
  approved=admin.post(endpoint,json={'title':'Edited community story','summary':'Learning through prototyping'},headers=h);assert approved.status_code==200,approved.text
  stories=c.get('/api/site/public').json()['story'];assert len(stories)==1 and stories[0]['title']=='Edited community story'
  assert 'writer@example.com' not in json.dumps(stories) and 'author_email' not in json.dumps(stories)
  page=c.get('/stories/'+stories[0]['slug']);assert page.status_code==200 and 'By Community Writer' in page.text and 'writer@example.com' not in page.text
  assert id not in [r['id'] for r in admin.get('/api/admin/review').json()]
  assert admin.post(endpoint,json={},headers=h).status_code==200
  assert len(c.get('/api/site/public').json()['story'])==1
