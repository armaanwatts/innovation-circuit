import json,io
from datetime import timedelta
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp,utc,is_superadmin
from app.models import Base,User,Role,Audit,SiteContent

def test_automatic_approval_is_superadmin_only_and_audited():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine);accounts={}
 with DB() as s:
  for name,role in [('root','superadmin'),('publisher','leadership')]:
   secret=totp_secret();accounts[name]=secret
   s.add(User(id=name,name=name,email=name+'@approve.example.com',pass_hash=ph.hash('publication-test-password'),totp_secret=secret));s.flush()
   s.add(Role(id=new_id(),user_id=name,role=role,scope_kind='society',scope_id='*'))
  s.commit()
 with TestClient(app) as root,TestClient(app) as publisher,TestClient(app) as public:
  def login(c,name):
   r=c.post('/api/admin/login',json={'email':name+'@approve.example.com','password':'publication-test-password','totp':get_totp(accounts[name])});assert r.status_code==200
   return {'X-CSRF-Token':r.json()['csrf']}
  rh=login(root,'root');phh=login(publisher,'publisher')
  assert root.get('/api/admin/me').json()['is_superadmin'] is True
  assert publisher.get('/api/admin/me').json()['is_superadmin'] is False
  person={'kind':'person','slug':'approval-person','data':{'name':'Approval person','bio':'Story','consent':False}}
  row=root.post('/api/admin/community',headers=rh,json=person).json();id=row['id']
  assert publisher.post('/api/admin/community/'+id+'/publish',headers=phh).status_code==422
  assert root.post('/api/admin/community/'+id+'/publish',headers=rh).status_code==200
  assert public.get('/people/approval-person').status_code==200
  assert root.put('/api/admin/community/'+id,headers=rh,json=person).status_code==200
  assert root.post('/api/admin/community/'+id+'/publish',headers=rh).status_code==200
  with DB() as s:
   assert len(s.scalars(select(Audit).where(Audit.entity==id,Audit.action=='content.superadmin_approval')).all())==2
  v=root.post('/api/admin/videos',headers=rh,json={'title':'Approval video','url':'https://www.youtube.com/watch?v=dQw4w9WgXcQ','targets':['home'],'consent':False}).json()
  assert publisher.post('/api/admin/videos/'+v['id']+'/publish',headers=phh).status_code==422
  assert root.post('/api/admin/videos/'+v['id']+'/publish',headers=rh).status_code==200
  event=root.post('/api/admin/events',headers=rh,json={'title':'Approval session','slug':'approval-session','start':'2027-01-01T10:00:00+05:30'}).json();assert event.get('slug')=='approval-session'
  image=io.BytesIO();Image.new('RGB',(400,300),'blue').save(image,format='PNG')
  base='/api/admin/events/approval-session/media'
  assert publisher.post(base,headers=phh,files={'file':('photo.png',image.getvalue(),'image/png')}).status_code==400
  upload=root.post(base,headers=rh,files={'file':('photo.png',image.getvalue(),'image/png')});assert upload.status_code==200,upload.text
  # An expired Superadmin role must not retain automatic-approval status.
  with DB() as s:
   role=s.scalar(select(Role).where(Role.user_id=='root'));role.expires_at=utc()-timedelta(minutes=1);s.commit()
  assert root.get('/api/admin/me').json()['is_superadmin'] is False
  with DB() as s:assert not is_superadmin(s,'root')
