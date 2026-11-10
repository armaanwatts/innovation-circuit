import os,tempfile,io
os.environ.setdefault('APP_SECRET','test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789')
os.environ.setdefault('DATABASE_URL','sqlite:///'+tempfile.mktemp(suffix='.db'))
os.environ['COOKIE_SECURE']='false'
from fastapi.testclient import TestClient
from PIL import Image
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role,Event

def test_profiles_gallery_scope_and_draft_privacy():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 users=[]
 with DB() as s:
  for name in ['root','editor','outsider']:
   secret=totp_secret();u=User(id=new_id(),name=name,email=name+'@example.com',pass_hash=ph.hash('password-for-test-123'),totp_secret=secret,active=True)
   s.add(u);s.flush();users.append((u.id,secret))
   if name=='root':s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'))
  s.commit()
 def login(c,index):
  result=c.post('/api/admin/login',json={'email':['root','editor','outsider'][index]+'@example.com','password':'password-for-test-123','totp':get_totp(users[index][1])});assert result.status_code==200
  return {'X-CSRF-Token':result.json()['csrf']}
 with TestClient(app) as root,TestClient(app) as editor,TestClient(app) as outsider,TestClient(app) as public:
  rh=login(root,0);eh=login(editor,1);oh=login(outsider,2)
  payload={'kind':'person','slug':'test-person','data':{'name':'Original','owner_id':users[1][0],'consent':True,'homepage':True,'bio':'<script>alert(1)</script>'}}
  row=root.post('/api/admin/community',headers=rh,json=payload).json();id=row['id']
  assert public.get('/people/test-person').status_code==404
  assert len(editor.get('/api/admin/community').json()['items'])==1
  assert outsider.get('/api/admin/community').json()['items']==[]
  assert editor.put('/api/admin/community/'+id,json=payload).status_code==403
  assert outsider.put('/api/admin/community/'+id,headers=oh,json=payload).status_code==403
  assert editor.put('/api/admin/community/'+id,headers=eh,json=payload).status_code==200
  assert editor.post('/api/admin/community/'+id+'/publish',headers=eh).status_code==403
  assert editor.post('/api/admin/review/'+id+'/submit',headers=eh).status_code==200
  assert outsider.get('/api/admin/review').json()==[]
  assert root.get('/api/admin/review').json()[0]['id']==id
  assert root.post('/api/admin/review/'+id+'/return',headers=rh,json={'note':'Please expand your bio'}).status_code==200
  assert outsider.get('/api/admin/community/'+id+'/history').status_code==403
  bad={**payload,'data':{**payload['data'],'owner_id':users[2][0]}}
  assert editor.put('/api/admin/community/'+id,headers=eh,json=bad).status_code==403
  assert root.post('/api/admin/community/'+id+'/publish',headers=rh).status_code==200
  page=public.get('/people/test-person');assert page.status_code==200 and '<script>alert(1)</script>' not in page.text
  published=public.get('/api/community').json()[0];assert 'owner_id' not in published and 'editors' not in published
  payload['data']['name']='Draft name';assert editor.put('/api/admin/community/'+id,headers=eh,json=payload).status_code==200
  assert public.get('/api/community').json()[0]['name']=='Original'
  gallery=root.post('/api/admin/community',headers=rh,json={'kind':'gallery','slug':'test-photo','data':{'title':'Our event','alt':'People building','consent':True,'homepage':True}}).json();gid=gallery['id']
  assert root.post('/api/admin/community/'+gid+'/publish',headers=rh).status_code==422
  buf=io.BytesIO();Image.new('RGB',(80,60),'blue').save(buf,format='PNG')
  upload=root.post('/api/admin/community/'+gid+'/image',headers=rh,files={'file':('photo.png',buf.getvalue(),'image/png')});assert upload.status_code==200,upload.text
  path='/community-media/'+gid+'/'+upload.json()['draft']['image']
  assert public.get(path).status_code==404
  assert root.get(path).status_code==200
  assert outsider.post('/api/admin/community/'+gid+'/image',headers=oh,files={'file':('photo.png',buf.getvalue(),'image/png')}).status_code==403
  assert root.post('/api/admin/community/'+gid+'/publish',headers=rh).status_code==200
  assert public.get(path).status_code==200
  assert public.get('/gallery').status_code==200
  assert root.post('/api/admin/site/items/'+gid+'/archive',headers=rh).status_code==404
  assert root.post('/api/admin/community/'+gid+'/archive',headers=rh).status_code==200
  assert public.get(path).status_code==404
  assert public.get('/api/community?kind=gallery').json()==[]
