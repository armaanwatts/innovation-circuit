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
