import os,tempfile,io
os.environ.setdefault('APP_SECRET','test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
os.environ['COOKIE_SECURE']='false'
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role,PermissionOverride
from app.videos import provider

def test_provider_allowlist():
 assert provider('https://youtu.be/dQw4w9WgXcQ')['provider']=='youtube'
 assert provider('https://www.youtube.com/shorts/dQw4w9WgXcQ')['aspect']=='9/16'
 assert provider('https://vimeo.com/123456')['provider']=='vimeo'
 assert provider('https://www.instagram.com/reel/Abc_123/')['provider']=='instagram'
 for bad in ['javascript:alert(1)','https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ','https://evil.test/a.mp4','<iframe src=x>','http://vimeo.com/123','https://admin:password@vimeo.com/123']:
  with pytest.raises(HTTPException):provider(bad)

def test_video_and_project_workflows(monkeypatch):
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 secret=totp_secret()
 with DB() as s:
  u=User(id=new_id(),name='Root',email='root@example.com',pass_hash=ph.hash('long-password-123'),totp_secret=secret,active=True);s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 with TestClient(app) as admin,TestClient(app) as public:
  result=admin.post('/api/admin/login',json={'email':'root@example.com','password':'long-password-123','totp':get_totp(secret)})
  h={'X-CSRF-Token':result.json()['csrf']}
  project={'kind':'project','slug':'test-project','data':{'title':'Test Project','description':'ICRICH1:<h2>Safe</h2><script>bad()</script>','consent':True,'homepage':True}}
  created=admin.post('/api/admin/community',headers=h,json=project);assert created.status_code==200,created.text
  pid=created.json()['id'];assert public.get('/projects/test-project').status_code==404
  assert admin.post('/api/admin/community/'+pid+'/publish',headers=h).status_code==200
  content=public.get('/projects/test-project');assert content.status_code==200 and '<h2>Safe</h2>' in content.text and 'bad()' not in content.text
  video={'title':'Demo','url':'https://youtu.be/dQw4w9WgXcQ','targets':['home','project:test-project'],'consent':True}
  assert public.post('/api/admin/videos',json=video).status_code==401
  assert admin.post('/api/admin/videos',json=video).status_code==403
  result=admin.post('/api/admin/videos',headers=h,json=video);assert result.status_code==200,result.text
  vid=result.json()['id'];assert public.get('/api/videos?target=home').json()==[]
  assert public.get('/api/admin/videos/'+vid+'/preview').status_code==403
  assert admin.post('/api/admin/videos/'+vid+'/publish',headers=h).status_code==200
  assert len(public.get('/api/videos?target=project:test-project').json())==1
  changed={**video,'title':'Changed draft'}
  assert admin.put('/api/admin/videos/'+vid,headers=h,json=changed).status_code==200
  assert public.get('/api/videos?target=home').json()[0]['title']=='Demo'
  changed['visibility']='staff';assert admin.put('/api/admin/videos/'+vid,headers=h,json=changed).status_code==200
  assert admin.post('/api/admin/videos/'+vid+'/publish',headers=h).status_code==200
  assert public.get('/api/videos?target=home').json()==[]
  assert len(admin.get('/api/videos?target=home').json())==1
  assert admin.post('/api/admin/videos/'+vid+'/archive',headers=h).status_code==200
  assert admin.get('/api/videos?target=home').json()==[]
  result=admin.post('/api/admin/videos',headers=h,json={'title':'Upload','targets':['gallery'],'consent':True});uid=result.json()['id']
  monkeypatch.setenv('CLOUDINARY_URL','cloudinary://test:test@test')
  import cloudinary.uploader
  monkeypatch.setattr(cloudinary.uploader,'upload',lambda *a,**kw:{'resource_type':'video','format':'mp4','duration':3})
  result=admin.post('/api/admin/videos/'+uid+'/upload',headers=h,files={'file':('bad.mp4',b'<script>evil</script>','video/mp4')});assert result.status_code==415
  result=admin.post('/api/admin/videos/'+uid+'/upload',headers=h,files={'file':('test.mp4',b'\x00\x00\x00\x18ftypisom'+b'\x00'*40,'video/mp4')});assert result.status_code==200,result.text
  assert admin.post('/api/admin/videos/'+uid+'/publish',headers=h).status_code==200
  assert public.get('/api/videos?target=gallery').json()[0]['source'].endswith('/stream')
  secret2=totp_secret()
  with DB() as s:
   u=User(id=new_id(),name='Video Editor',email='video@example.com',pass_hash=ph.hash('long-password-123'),totp_secret=secret2,active=True);s.add(u);s.flush();s.add(PermissionOverride(id=new_id(),user_id=u.id,capability='videos.manage',state='allow',scope_kind='society',scope_id='*'));s.commit()
  with TestClient(app) as video_editor:
   r=video_editor.post('/api/admin/login',json={'email':'video@example.com','password':'long-password-123','totp':get_totp(secret2)});vh={'X-CSRF-Token':r.json()['csrf']}
   assert video_editor.get('/api/admin/videos').status_code==200
   assert video_editor.get('/api/admin/site/items?kind=project').status_code==403
   created=video_editor.post('/api/admin/videos',headers=vh,json=video);assert created.status_code==200
   assert video_editor.post('/api/admin/videos/'+created.json()['id']+'/publish',headers=vh).status_code==403
  diag=admin.get('/api/admin/mail/diagnostics');assert diag.status_code==200 and 'RESEND_API_KEY' not in str(diag.json().keys())
