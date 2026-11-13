import io,json
from PIL import Image
from fastapi.testclient import TestClient
from app.main import app
from app.models import Base,User,Role
from app.core import DB,engine,ph,new_id,totp_secret,get_totp

def test_profile_records_evidence_and_publication_boundaries():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine);secret=totp_secret()
 with DB() as s:
  s.add(User(id='records-root',name='QA',email='records@example.com',pass_hash=ph.hash('profile-records-password'),totp_secret=secret));s.flush();s.add(Role(id=new_id(),user_id='records-root',role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 with TestClient(app) as c,TestClient(app) as public:
  h={'X-CSRF-Token':c.post('/api/admin/login',json={'email':'records@example.com','password':'profile-records-password','totp':get_totp(secret)}).json()['csrf']}
  projects=[]
  for i in range(2):
   r=c.post('/api/admin/community',headers=h,json={'kind':'project','slug':'evidence-project-'+str(i),'data':{'title':'Evidence project '+str(i)}}).json();projects.append(r['id'])
   if i==0:assert c.post('/api/admin/community/'+r['id']+'/publish',headers=h).status_code==200
  data={'name':'Evidence member','bio':'Keep this original biography','projects':'Original project notes','achievements':'Original achievement notes','project_entries':[{'id':'p0','project_id':projects[0],'description':'Built the voting interface','role':'Co-developer'},{'id':'p1','project_id':projects[1],'description':'Secret draft project'}],'achievement_entries':[{'id':'award','title':'Robotics award','description':'Won a university competition','links':[{'url':'https://www.instagram.com/p/example/','label':'Award post'}],'video_urls':['https://youtu.be/dQw4w9WgXcQ']}]}
  payload={'kind':'person','slug':'evidence-member','data':data};r=c.post('/api/admin/community',headers=h,json=payload);assert r.status_code==200,r.text
  id=r.json()['id'];b=io.BytesIO();Image.new('RGB',(240,180),'blue').save(b,format='PNG')
  assert public.post('/api/admin/community/'+id+'/image?slot=achievement:award',files={'file':('award.png',b.getvalue(),'image/png')}).status_code==401
  assert c.post('/api/admin/community/'+id+'/image?slot=achievement:missing',headers=h,files={'file':('award.png',b.getvalue(),'image/png')}).status_code==422
  uploaded=c.post('/api/admin/community/'+id+'/image?slot=achievement:award',headers=h,files={'file':('award.png',b.getvalue(),'image/png')});assert uploaded.status_code==200
  image='/community-media/'+id+'/'+uploaded.json()['draft']['achievement_images']['award']
  assert c.get(image).status_code==200 and public.get(image).status_code==404
  assert c.post('/api/admin/community/'+id+'/publish',headers=h).status_code==200
  result=next(x for x in public.get('/api/community?kind=person').json() if x['id']==id)
  assert len(result['project_entries'])==1 and 'achievement_images' not in result
  page=public.get('/people/evidence-member').text
  for text in ['Keep this original biography','Original project notes','Original achievement notes','Built the voting interface','Robotics award','Award post','achievement-video','/projects/evidence-project-0']:assert text in page
  assert 'Secret draft project' not in page and public.get(image).status_code==200
  data['achievement_entries'][0]['links']=[{'url':'javascript:alert(1)'}]
  assert c.put('/api/admin/community/'+id,headers=h,json=payload).status_code==422
  data['achievement_entries']=[]
  assert c.put('/api/admin/community/'+id,headers=h,json=payload).status_code==200
  assert public.get(image).status_code==200
  assert c.post('/api/admin/community/'+id+'/publish',headers=h).status_code==200
  assert public.get(image).status_code==404
