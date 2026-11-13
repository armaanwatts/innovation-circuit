from fastapi.testclient import TestClient
from app.main import app
from app.core import DB,engine,utc
from app.models import Base,Event,User

def test_gallery_public_fallback_and_event_isolation():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 with DB() as s:
  s.add(User(id="gallery-root",email="gallery@example.com",name="QA",pass_hash="unused",totp_secret="unused"));s.flush()
  for slug,status,visibility in [('open','published','public'),('secret','published','private'),('draft','draft','public')]:
   s.add(Event(id=slug,slug=slug,title=slug,category='Session',start='2027-01-01',status=status,visibility=visibility,created_by='gallery-root',published_at=utc() if status=='published' else None))
  s.commit()
 with TestClient(app) as c:
  rows=c.get('/api/gallery').json()
  assert any(x['kind']=='person' and x['image_url'] for x in rows)
  assert {x['event_slug'] for x in rows if x['kind']=='event'}=={'open'}
  filtered=c.get('/api/gallery?event=open').json()
  assert filtered and all(x['event_slug']=='open' for x in filtered)
  assert c.get('/api/gallery?event=secret').status_code==404
  assert c.get('/api/gallery?event=draft').status_code==404
  assert 'No published photos yet' not in c.get('/gallery').text
  portrait=next(x for x in rows if x['image_url'].startswith('/gallery-source/'))
  image=c.get(portrait['image_url']);assert image.status_code==200 and image.headers['content-type'].startswith('image/')
  assert c.get('/gallery-source/people/nonexistent').status_code==404

def test_gallery_categories_include_original_team_without_leaking_drafts():
 import json
 from app.models import SiteContent,Audit
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 with DB() as s:
  s.add(User(id='gallery-root',email='gallery@example.com',name='QA',pass_hash='unused',totp_secret='unused'));s.flush()
  s.add(SiteContent(id='public-president',kind='person',slug='armaan-watts',status='published',published_json=json.dumps({'name':'Armaan Watts','leadership':True,'consent':True}),draft_json=json.dumps({'name':'Private draft name','bio':'secret biography'}),updated_by='gallery-root'))
  s.add(SiteContent(id='draft-member',kind='person',slug='shantanu-mohape',status='draft',draft_json=json.dumps({'name':'PRIVATE UNAPPROVED NAME','photo_url':'https://private.invalid/image.png'}),updated_by='gallery-root'))
  s.commit()
 with TestClient(app) as c:
  leadership=c.get('/api/gallery?category=leadership').json()
  assert len(leadership)==11
  assert any(x['title']=='Shantanu Mohape' for x in leadership)
  assert 'PRIVATE UNAPPROVED NAME' not in json.dumps(leadership) and 'secret biography' not in json.dumps(leadership)
  assert len(c.get('/api/gallery?category=faculty').json())==5
  assert c.get('/api/gallery?category=invalid').status_code==422
  html=c.get('/gallery?category=leadership').text
  assert 'Leadership' in html and 'Faculty' in html and 'Projects' in html and 'aria-current="page"' in html
  # A removed original profile must not reappear through the baseline fallback.
  with DB() as s:
   s.add(Audit(id='removed-person',actor_id='gallery-root',action='community.profile_permanently_deleted',entity='deleted',detail=json.dumps({'slug':'shantanu-mohape'})));s.commit()
  assert not any(x['title']=='Shantanu Mohape' for x in c.get('/api/gallery?category=leadership').json())
