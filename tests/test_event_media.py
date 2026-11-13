"""Isolated functional tests for event cover/gallery, moderation and history."""
import io, os, tempfile, uuid
os.environ['APP_SECRET']='test-media-secret-abcdefghijklmnopqrstuvwxyz-0123456789'
os.environ['DATABASE_URL']='sqlite:///'+tempfile.mktemp(prefix='ic-media-',suffix='.db')
os.environ['COOKIE_SECURE']='false'
from PIL import Image
from fastapi.testclient import TestClient
from app.main import app
from app.models import Base,User,Role,EventMedia
from app.core import DB,engine,ph,new_id,totp_secret,get_totp
from sqlalchemy import select

def image_bytes(ext='PNG'):
 im=Image.new('RGB',(800,500),(43,74,116));b=io.BytesIO();im.save(b,format=ext);return b.getvalue()

def test_media_end_to_end():
 Base.metadata.create_all(engine)
 with TestClient(app) as c:
  assert c.get('/api/admin/events/unknown/media').status_code==404
  secret=totp_secret()
  with DB() as s:
   s.add(User(id='media_root',email='photo-admin@sample.org',name='Media Admin',pass_hash=ph.hash('secure-test-password-123'),totp_secret=secret));s.flush()
   s.add(Role(id=new_id(),user_id='media_root',role='superadmin',scope_kind='society',scope_id='*'));s.commit()
  login=c.post('/api/admin/login',json={'email':'photo-admin@sample.org','password':'secure-test-password-123','totp':get_totp(secret)})
  assert login.status_code==200,login.text
  headers={'X-CSRF-Token':login.json()['csrf']}
  event=c.post('/api/admin/events',headers=headers,json={'title':'University Workshop','slug':'university-workshop','category':'Workshop','start':'2027-12-12T10:00:00+05:30','division':'ai'})
  assert event.status_code==200,event.text
  base='/api/admin/events/university-workshop/media'
  anonymous=TestClient(app)
  assert anonymous.get(base).status_code==401
  anonymous.close()
  gallery=c.post(base,headers=headers,files={'file':('photo.png',image_bytes(),'image/png')},data={'kind':'gallery','caption':'Students at the session','alt_text':'Students attending a workshop','consent_confirmed':'true'})
  assert gallery.status_code==200,gallery.text
  g=gallery.json()['id'];assert gallery.json()['status']=='draft'
  assert c.get(f'/api/events/university-workshop/media/{g}').status_code==404
  assert c.get(f'{base}/{g}/file').content[:3]==b'\xff\xd8\xff'
  assert c.get('/api/events').json()==[]
  pub=c.post('/api/admin/events/university-workshop/publish',headers=headers)
  assert pub.status_code==200
  info=c.get('/api/events/university-workshop').json()
  assert info['gallery']==[] and info['cover_url'] is None
  assert c.get(f'/api/events/university-workshop/media/{g}').status_code==404
  approve=c.post(f'{base}/{g}/publish',headers=headers)
  assert approve.status_code==200,approve.text
  info=c.get('/api/events/university-workshop').json()
  assert len(info['gallery'])==1 and info['gallery'][0]['caption']=='Students at the session'
  assert c.get(f'/api/events/university-workshop/media/{g}').status_code==200
  change=c.put(f'{base}/{g}',headers=headers,json={'caption':'A meaningful discussion','alt_text':'Students joining a discussion'})
  assert change.status_code==200
  assert c.get('/api/events/university-workshop').json()['gallery'][0]['caption']=='A meaningful discussion'
  cover=c.post(base,headers=headers,files={'file':('cover.png',image_bytes(),'image/png')},data={'kind':'cover','caption':'Official event poster','alt_text':'Decorative Innovation Circuit cover','consent_confirmed':'true'})
  assert cover.status_code==200
  cid=cover.json()['id']
  assert c.post(f'{base}/{cid}/publish',headers=headers).status_code==200
  assert c.get('/api/events/university-workshop').json()['cover_url'].endswith(cid)
  new_cover=c.post(base,headers=headers,files={'file':('cover2.png',image_bytes(),'image/png')},data={'kind':'cover','consent_confirmed':'true'})
  assert new_cover.status_code==200
  second=new_cover.json()['id']
  assert c.post(f'{base}/{second}/publish',headers=headers).status_code==200
  assert c.get(f'/api/events/university-workshop/media/{cid}').status_code==404
  assert c.get('/api/events/university-workshop').json()['cover_url'].endswith(second)
  remove_pub=c.delete(f'{base}/{g}',headers=headers)
  assert remove_pub.status_code==409
  assert c.post(f'{base}/{g}/hide',headers=headers).status_code==200
  assert c.get(f'/api/events/university-workshop/media/{g}').status_code==404
  invalid=c.post(base,headers=headers,files={'file':('bad.png',b'<script>alert(1)</script>','image/png')},data={'kind':'gallery','consent_confirmed':'true'})
  assert invalid.status_code==415
  no_consent=c.post(base,headers=headers,files={'file':('valid.png',image_bytes(),'image/png')},data={'kind':'gallery'})
  assert no_consent.status_code==200 # Superadmin approval is recorded by the upload action.
  draft=c.post(base,headers=headers,files={'file':('draft.png',image_bytes(),'image/png')},data={'kind':'gallery','consent_confirmed':'true'})
  did=draft.json()['id'];assert c.delete(f'{base}/{did}',headers=headers).status_code==200
  assert c.get(f'{base}/{did}/file').status_code==404
  # Past events retain public gallery links if archived after publication.
  assert c.post('/api/admin/events/university-workshop/archive',headers=headers).status_code==200
  assert c.get('/api/events/university-workshop').status_code==200
  assert c.get(f'/api/events/university-workshop/media/{second}').status_code==200
  # Private events do not expose approved media through public URLs.
  other=c.post('/api/admin/events',headers=headers,json={'title':'Private Session','slug':'private-session','category':'Private','start':'2027-12-13T10:00:00+05:30','visibility':'private'})
  assert other.status_code==200,other.text
  assert c.post('/api/admin/events/private-session/publish',headers=headers).status_code==200
  uploaded=c.post('/api/admin/events/private-session/media',headers=headers,files={'file':('private.jpg',image_bytes('JPEG'),'image/jpeg')},data={'kind':'gallery','consent_confirmed':'true'})
  assert uploaded.status_code==200,uploaded.text
  m=uploaded.json()['id']
  assert c.post(f'/api/admin/events/private-session/media/{m}/publish',headers=headers).status_code==200
  assert c.get(f'/api/events/private-session/media/{m}').status_code==404
  assert c.get('/api/events/private-session').json()['title']=='Invitation-only event'
  assert c.post('/api/admin/events/university-workshop/delete',headers=headers).status_code==200
  assert c.get(f'/api/events/university-workshop/media/{second}').status_code==404

