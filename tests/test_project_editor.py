import io,json
from PIL import Image
from fastapi.testclient import TestClient
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role,SiteContent

def test_project_images_team_credits_and_publishing():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 secret=totp_secret()
 with DB() as s:
  s.add(User(id='project-root',name='QA',email='project-root@example.com',pass_hash=ph.hash('long-project-test-password'),totp_secret=secret));s.flush()
  s.add(Role(id=new_id(),user_id='project-root',role='superadmin',scope_kind='society',scope_id='*'));s.commit()
 with TestClient(app) as c,TestClient(app) as public:
  login=c.post('/api/admin/login',json={'email':'project-root@example.com','password':'long-project-test-password','totp':get_totp(secret)});assert login.status_code==200
  h={'X-CSRF-Token':login.json()['csrf']}
  ids=[]
  for i in range(2):
   row=c.post('/api/admin/community',headers=h,json={'kind':'person','slug':'project-person-'+str(i),'data':{'name':'Contributor '+str(i),'consent':True,'bio':'PRIVATE BIO NOT APPROVED','public_email':'private@example.com'}}).json();ids.append(row['id'])
   if not i:assert c.post('/api/admin/community/'+row['id']+'/publish',headers=h).status_code==200
  data={'title':'A project','description':'The project story.\n\nA second paragraph.','features':'- Feature one\n- Feature two','consent':True,'team_ids':ids}
  r=c.post('/api/admin/community',headers=h,json={'kind':'project','slug':'visual-project','data':data});assert r.status_code==200,r.text
  row=r.json();id=row['id'];base='/api/admin/community/'+id+'/project-images'
  image=io.BytesIO();Image.new('RGB',(640,400),'purple').save(image,format='PNG')
  assert public.post(base,files={'file':('test.png',image.getvalue(),'image/png')}).status_code==401
  assert c.post(base,files={'file':('test.png',image.getvalue(),'image/png')}).status_code==403
  assert c.post(base,headers=h,files={'file':('test.png',b'bad','image/png')}).status_code==415
  uploaded=[]
  for i in range(2):
   result=c.post(base,headers=h,files={'file':('test.png',image.getvalue(),'image/png')},data={'alt':'Screenshot '+str(i),'caption':'Caption '+str(i)});assert result.status_code==200,result.text
   row=result.json();uploaded=row['draft']['project_images']
  urls=['/community-media/'+id+'/'+x['file'] for x in uploaded]
  assert c.get(urls[0]).status_code==200 and public.get(urls[0]).status_code==404
  assert c.post(base+'/order',headers=h,json={'ids':[uploaded[0]['id']]}).status_code==409
  ordered=[uploaded[1]['id'],uploaded[0]['id']]
  row=c.post(base+'/order',headers=h,json={'ids':ordered}).json()
  assert c.post('/api/admin/community/'+id+'/publish',headers={**h,'X-Content-Version':'stale'}).status_code==409
  assert c.post('/api/admin/community/'+id+'/publish',headers={**h,'X-Content-Version':row['updated_at']}).status_code==200
  page=public.get('/projects/visual-project');assert page.status_code==200
  assert 'Contributor 0' in page.text and 'Contributor 1' in page.text
  assert '/people/project-person-0' in page.text and '/people/project-person-1' not in page.text
  assert 'PRIVATE BIO NOT APPROVED' not in page.text and 'private@example.com' not in page.text
  assert 'project-page.css' in page.text and '<li>Feature one</li>' in page.text
  assert public.get(urls[0]).status_code==200
  assert public.get('/people/project-person-1').status_code==404
  pub=next(x for x in public.get('/api/community?kind=project').json() if x['id']==id)
  assert [x['id'] for x in pub['project_gallery']]==ordered and 'project_images' not in pub and 'team_credits' not in pub
  assert public.get('/api/gallery?category=projects').json()
  # Draft metadata edits and removals do not change the published snapshot.
  assert c.put(base+'/'+uploaded[0]['id'],headers=h,json={'alt':'Changed screenshot','caption':'New caption'}).status_code==200
  assert 'New caption' not in public.get('/projects/visual-project').text
  row=c.delete(base+'/'+uploaded[1]['id'],headers=h).json()
  assert public.get(urls[1]).status_code==200
  # Ordinary field saves preserve gallery files and ignore forged filenames.
  update=c.put('/api/admin/community/'+id,headers=h,json={'kind':'project','slug':'visual-project','data':{**data,'project_images':[{'file':'forged.webp'}]}})
  assert update.status_code==200 and len(update.json()['draft']['project_images'])==1
  assert c.post('/api/admin/community/'+id+'/publish',headers=h).status_code==200
  assert public.get(urls[1]).status_code==404
  assert c.post('/api/admin/community/'+id+'/archive',headers=h).status_code==200
  assert public.get(urls[0]).status_code==404
