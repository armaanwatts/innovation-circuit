"""Isolated integration tests: no seeded runtime events and no actual email delivery."""
import io,os,re,tempfile
os.environ['APP_SECRET']='test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789'
os.environ['DATABASE_URL']='sqlite:///'+tempfile.mktemp(prefix='ic-full-test-',suffix='.db')
os.environ['COOKIE_SECURE']='false'
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from app.main import app
from app.core import DB,engine,ph,new_id,totp_secret,get_totp
from app.models import Base,User,Role,Event,Registration
from app.public import qr_token
import app.public as public

emails=[]
def fake_send(email,subject,body):emails.append((email,subject,body))

def setup_module(module):public.email_send=fake_send

def test_everything():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 with TestClient(app) as c:
  assert c.get('/api/events').json()==[]
  home=c.get('/').text;assert 'href="/gallery">Gallery' in home and 'href="#moments">Gallery' not in home
  assert c.get('/gallery').status_code==200
  assert c.get('/api/admin/events').status_code==401
  secret=totp_secret();user=User(id=new_id(),email='root@york.ac.uk',name='Root Admin',pass_hash=ph.hash('supersecret-password-123'),totp_secret=secret)
  with DB() as s:
   s.add(user);s.flush();s.add(Role(id=new_id(),user_id=user.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
  bad=c.post('/api/admin/login',json={'email':'root@york.ac.uk','password':'supersecret-password-123','totp':'000000'})
  assert bad.status_code==401
  login=c.post('/api/admin/login',json={'email':'root@york.ac.uk','password':'supersecret-password-123','totp':get_totp(secret)})
  assert login.status_code==200,login.text
  headers={'X-CSRF-Token':login.json()['csrf']}
  data={'slug':'founder-dialogue','title':'Founder Dialogue','category':'Guest lecture','start':'2027-05-24T13:30:00+05:30','capacity':2,'venue':'Gateway Suite','location':'University of York, Mumbai','question':'What would you like to learn?','description':'Candid conversation with founders','long':'Real organiser-authored event','speaker':'Guest speaker','division':'ai','tickets':[{'name':'General admission','price':0,'capacity':2,'payment_method':'manual'}]}
  draft=c.post('/api/admin/events',json=data,headers=headers)
  assert draft.status_code==200,draft.text
  slug=draft.json()['slug'];assert c.get('/api/events').json()==[]
  pub=c.post('/api/admin/events/'+slug+'/publish',json={},headers=headers)
  assert pub.status_code==200,pub.text
  published=c.get('/api/events').json()
  assert len(published)==1 and published[0]['title']=='Founder Dialogue'
  ticket=published[0]['tickets'][0]['id']
  def register(email):
   otp=c.post('/api/otp/start',json={'email':email,'event_slug':slug});assert otp.status_code==200,otp.text
   challenge=otp.json()['id'];code=re.search(r'code is (\d{6})',emails[-1][2]).group(1)
   proof=c.post('/api/otp/verify',json={'challenge_id':challenge,'code':code});assert proof.status_code==200,proof.text
   r=c.post('/api/registrations',json={'event_slug':slug,'ticket_id':ticket,'verification_token':proof.json()['verification_token'],'email':email,'name':'Real Person','affiliation':'York Mumbai','phone':'+910000000000','custom_answer':'=TEST()\nAI security','marketing_consent':False,'terms_accepted':True})
   assert r.status_code==200,r.text
   return r.json()
  first=register('first@samplemail.com');second=register('second@samplemail.com');third=register('third@samplemail.com')
  assert first['status']==second['status']=='confirmed';assert third['status']=='waitlisted'
  assert first['qr'].startswith('data:image/png;base64,')
  increased={**data,'capacity':4,'tickets':[{**data['tickets'][0],'capacity':4}]}
  limit_edit=c.put('/api/admin/events/'+slug,headers=headers,json=increased);assert limit_edit.status_code==200,limit_edit.text
  assert limit_edit.json()['pending_revision'] is True
  assert c.get('/api/events/'+slug).json()['tickets'][0]['capacity']==2
  approved=c.post('/api/admin/events/'+slug+'/publish',headers=headers,json={});assert approved.status_code==200,approved.text
  new_ticket=c.get('/api/events/'+slug).json()['tickets'][0]
  assert new_ticket['id']==ticket and new_ticket['capacity']==4
  assert c.put('/api/admin/events/'+slug,headers=headers,json={**increased,'capacity':1}).status_code==409
  assert c.put('/api/admin/events/'+slug,headers=headers,json={**increased,'tickets':[{**increased['tickets'][0],'capacity':1}]}).status_code==409
  assert c.put('/api/admin/events/'+slug,headers=headers,json={**increased,'tickets':[{**increased['tickets'][0],'price':5}]}).status_code==409

  saved_rows=c.get('/api/admin/events/'+slug+'/registrations').json()
  saved=next(r for r in saved_rows if r['reference']==first['reference'])
  assert saved['affiliation']=='York Mumbai' and saved['phone']=='+910000000000'
  assert saved['custom_answer']=='=TEST()\nAI security' and saved['custom_question']=='What would you like to learn?'
  assert saved['terms_accepted'] is True and saved['marketing_consent'] is False
  assert 'verification_token' not in saved['form_snapshot'] and 'invitation_code' not in saved['form_snapshot']
  with DB() as s:
   e=s.scalar(select(Event).where(Event.slug==slug));e.question='Changed later';s.commit()
  assert c.get('/api/admin/events/'+slug+'/registrations').json()[0]['custom_question']=='What would you like to learn?'
  roster_csv=c.get('/api/admin/events/'+slug+'/registrations.csv');assert roster_csv.status_code==200 and "'=TEST()" in roster_csv.text and 'York Mumbai' in roster_csv.text
  with DB() as s:
   viewer=User(id=new_id(),email='limited@example.com',name='Limited viewer',pass_hash=ph.hash('viewer-password-123'),totp_secret=secret);s.add(viewer);s.flush();s.add(Role(id=new_id(),user_id=viewer.id,role='certificate_manager',scope_kind='society',scope_id='*'));s.commit()
  with TestClient(app) as limited:
   assert limited.post('/api/admin/login',json={'email':'limited@example.com','password':'viewer-password-123','totp':get_totp(secret)}).status_code==200
   restricted=limited.get('/api/admin/events/'+slug+'/registrations').json()[0]
   assert not restricted['can_view_details'] and 'phone' not in restricted and 'custom_answer' not in restricted and 'form_snapshot' not in restricted
   assert limited.get('/api/admin/events/'+slug+'/registrations.csv').status_code==403
  with TestClient(app) as anonymous:assert anonymous.get('/api/admin/events/'+slug+'/registrations.csv').status_code==401

  lookup=c.post('/api/tickets/retrieve/start',json={'email':'first@samplemail.com','reference':first['reference']})
  assert lookup.status_code==200
  code=re.search(r'code is (\d{6})',emails[-1][2]).group(1)
  retrieved=c.post('/api/tickets/retrieve/verify',json={'challenge_id':lookup.json()['id'],'code':code})
  assert retrieved.status_code==200 and retrieved.json()['reference']==first['reference']
  with DB() as s:
   reg=s.get(Registration,first['reference']);eve=s.scalar(select(Event).where(Event.slug==slug));raw='IC-EVENT-TICKET:'+qr_token(reg,eve)
  ci=c.post('/api/admin/events/'+slug+'/checkin',json={'token':raw},headers=headers)
  assert ci.status_code==200 and ci.json()['result']=='checked_in',ci.text
  duplicate=c.post('/api/admin/events/'+slug+'/checkin',json={'token':raw},headers=headers)
  assert duplicate.status_code==200 and duplicate.json()['result']=='already_checked_in'
  roster=c.get('/api/admin/events/'+slug+'/offline-roster')
  assert roster.status_code==200 and len(roster.json()['entries'])==1 # second confirmed, first already checked in
  qr=Image.new('RGB',(1200,800),'white');b=io.BytesIO();qr.save(b,format='PNG')
  up=c.post('/api/admin/events/'+slug+'/certificate-template',headers=headers,files={'file':('clean-background.png',b.getvalue(),'image/png')},data={'name_y':'50'})
  assert up.status_code==200,up.text
  certificate_roster=c.get('/api/admin/events/'+slug+'/certificates').json()
  assert [r['reference'] for r in certificate_roster['checked_in']]==[first['reference']]
  assert certificate_roster['can_issue'] is True
  assert c.post('/api/admin/events/'+slug+'/certificates/draft',json={'reference':second['reference']},headers=headers).status_code==409
  draftcert=c.post('/api/admin/events/'+slug+'/certificates/draft',json={'reference':first['reference'],'kind':'Participation'},headers=headers)
  assert draftcert.status_code==200,draftcert.text
  certcode=draftcert.json()['code']
  assert c.get('/api/certificates/verify/'+certcode).json()['valid'] is False
  preview=c.get('/api/admin/certificates/'+certcode+'/preview')
  assert preview.status_code==200 and preview.content.startswith(b'%PDF')
  with DB() as s:
   r=s.get(Registration,first['reference']);r.status='cancelled';s.commit()
  assert c.get('/api/admin/events/'+slug+'/certificates').json()['checked_in']==[]
  assert c.post('/api/admin/certificates/'+certcode+'/issue',json={},headers=headers).status_code==409
  with DB() as s:
   r=s.get(Registration,first['reference']);r.status='checked_in';s.commit()
  issued=c.post('/api/admin/certificates/'+certcode+'/issue',json={},headers=headers)
  assert issued.status_code==200,issued.text
  assert c.get('/api/certificates/verify/'+certcode).json()['valid'] is True
  assert c.post('/api/admin/certificates/'+certcode+'/issue',json={},headers=headers).status_code==409
  assert c.get('/api/admin/events/'+slug+'/certificates').json()['certificates'][0]['status']=='issued'
  leader=c.post('/api/admin/site/items',headers=headers,json={'kind':'leadership','slug':'portrait-test','data':{'name':'Portrait Test','position':'President','photo_url':''}}).json()
  assert c.post('/api/admin/site/items/'+leader['id']+'/publish',headers=headers,json={}).status_code==200
  leader=next(r for r in c.get('/api/admin/site/items?kind=leadership').json() if r['id']==leader['id'])
  saved_draft=c.put('/api/admin/site/items/'+leader['id'],headers=headers,json={'kind':'leadership','slug':'portrait-test','data':{**leader['draft'],'name':'Private draft name'}});assert saved_draft.status_code==200
  leader=saved_draft.json()
  portrait=io.BytesIO();Image.new('RGB',(200,300),'blue').save(portrait,format='PNG')
  replacement=c.post('/api/admin/site/items/'+leader['id']+'/portrait',headers={**headers,'X-Content-Version':leader['updated_at']},files={'file':('portrait.png',portrait.getvalue(),'image/png')});assert replacement.status_code==200,replacement.text
  leader=replacement.json();public_photo=next(r for r in c.get('/data/members.json').json() if r['name']=='Portrait Test')['photo_url'];assert public_photo.startswith('/media/') and c.get(public_photo).status_code==200
  assert c.delete('/api/admin/site/items/'+leader['id']+'?permanent=true&confirm_slug=wrong',headers={**headers,'X-Content-Version':leader['updated_at']}).status_code==422
  assert c.delete('/api/admin/site/items/'+leader['id']+'?permanent=true&confirm_slug=portrait-test',headers={**headers,'X-Content-Version':leader['updated_at']}).status_code==200
  assert c.get('/data/members.json').json()==[] # deleting the last entry must not resurrect hardcoded fallback people
  public_profile=c.post('/api/admin/community',headers=headers,json={'kind':'person','slug':'permanent-person','data':{'name':'Permanent Test','leadership':True,'consent':True}});assert public_profile.status_code==200,public_profile.text
  profile=public_profile.json();profile=c.post('/api/admin/community/'+profile['id']+'/publish',headers=headers,json={}).json()
  assert c.delete('/api/admin/community/'+profile['id']+'?permanent=true&confirm_slug=permanent-person',headers={**headers,'X-Content-Version':profile['updated_at']}).status_code==200
  assert c.get('/people/permanent-person').status_code==404
  assert c.get('/data/members.json').json()==[]
  person=c.post('/api/admin/people',json={'name':'Event Staff','email':'staff@york.ac.uk','password':'staffpassword-123456','role':'checkin_staff'},headers=headers)
  assert person.status_code==200,person.text
  uid=person.json()['id']
  deny=c.put('/api/admin/people/'+uid+'/permissions',json={'capability':'checkin.access','state':'deny','scope_kind':'society','scope_id':'*'},headers=headers)
  assert deny.status_code==200,deny.text
  allstaff=c.get('/api/admin/people');assert allstaff.status_code==200
  from app.core import permitted
  with DB() as s:assert not permitted(s,uid,'checkin.access')
  allow=c.put('/api/admin/people/'+uid+'/permissions',json={'capability':'checkin.access','state':'allow'},headers=headers)
  assert allow.status_code==200
  with DB() as s:assert permitted(s,uid,'checkin.access')

def test_private_invitation_and_payment():
 emails.clear()
 with TestClient(app) as c:
  with DB() as s:
   admin=s.scalar(select(User).where(User.email=='root@york.ac.uk'))
   # Retrieve bootstrap user TOTP secret from test DB
   admin_secret=admin.totp_secret
  session=c.post('/api/admin/login',json={'email':'root@york.ac.uk','password':'supersecret-password-123','totp':get_totp(admin_secret)})
  headers={'X-CSRF-Token':session.json()['csrf']}
  ev={'slug':'closed-briefing','title':'Confidential Industry Briefing','category':'Private session','start':'2027-06-21T10:00:00+05:30','capacity':5,'visibility':'private','eligibility':'invite','tickets':[{'name':'Invited attendee','price':399,'capacity':5,'payment_method':'manual'}]}
  assert c.post('/api/admin/events',json=ev,headers=headers).status_code==200
  assert c.post('/api/admin/events/closed-briefing/publish',json={},headers=headers).status_code==200
  assert all(x['slug']!='closed-briefing' for x in c.get('/api/events').json())
  detail=c.get('/api/events/closed-briefing').json();assert detail['title']=='Invitation-only event';assert detail['tickets'][0]['price']==399
  inv=c.post('/api/admin/events/closed-briefing/invitations',headers=headers,json={'email':'invitee@samplemail.com'})
  assert inv.status_code==200,inv.text
  otp=c.post('/api/otp/start',json={'email':'invitee@samplemail.com','event_slug':'closed-briefing'})
  code=re.search(r'code is (\d{6})',emails[-1][2]).group(1)
  proof=c.post('/api/otp/verify',json={'challenge_id':otp.json()['id'],'code':code}).json()['verification_token']
  base={'event_slug':'closed-briefing','ticket_id':detail['tickets'][0]['id'],'verification_token':proof,'email':'invitee@samplemail.com','name':'Invited Person'}
  forbidden=c.post('/api/registrations',json=base)
  assert forbidden.status_code==403
  paid=c.post('/api/registrations',json={**base,'invitation_code':inv.json()['invitation_code']})
  assert paid.status_code==200,paid.text
  assert paid.json()['status']=='pending_payment' and not paid.json()['qr']
  settled=c.post('/api/admin/events/closed-briefing/finance/action',headers=headers,json={'reference':paid.json()['reference'],'action':'confirm_manual'})
  assert settled.status_code==200,settled.text
  assert settled.json()['status']=='confirmed'

def test_permissions_and_revision_security():
 with TestClient(app) as c:
  with DB() as s:
   admin=s.scalar(select(User).where(User.email=='root@york.ac.uk'));secret=admin.totp_secret
   root_role=s.scalar(select(Role).where(Role.user_id==admin.id,Role.role=='superadmin'))
  logged=c.post('/api/admin/login',json={'email':'root@york.ac.uk','password':'supersecret-password-123','totp':get_totp(secret)})
  assert logged.status_code==200
  # Refreshing another tab must not invalidate an already-open form.
  old_csrf=logged.json()['csrf']
  me=c.get('/api/admin/me');assert me.status_code==200 and me.json()['csrf']==old_csrf
  stale=c.post('/api/admin/events/founder-dialogue/submit',json={},headers={'X-CSRF-Token':'forged-token'})
  assert stale.status_code==403
  headers={'X-CSRF-Token':me.json()['csrf']}
  for _ in range(3):assert c.get('/api/admin/me').json()['csrf']==old_csrf
  staff={'name':'New staff','email':'new-staff@example.com','password':'new-staff-password-123','role':'organiser'}
  assert c.post('/api/admin/people',json=staff).status_code==403
  created_staff=c.post('/api/admin/people',json=staff,headers={'X-CSRF-Token':old_csrf})
  assert created_staff.status_code==200,created_staff.text
  # Protect against inadvertently leaving no active Super Admin.
  protected=c.delete('/api/admin/people/'+admin.id+'/roles/'+root_role.id,headers=headers)
  assert protected.status_code==409
  current=c.get('/api/admin/events').json()
  ev=next(e for e in current if e['slug']=='founder-dialogue')
  assert ev['allowed_actions']['events.publish']
  details={k:ev[k] for k in ['title','slug','category','start','end','duration','location','venue','mode','capacity','visibility','eligibility','invitation_required','description','long','speaker','speakerRole','agenda','faqs','question','art','glyph','division']}
  details['tickets']=[{'name':x['name'],'price':x['price'],'capacity':x['capacity'],'payment_method':x['payment_method']} for x in ev['tickets']]
  details['venue']='Newly proposed venue'
  details['start']='2026-11-20T08:00:00+00:00'
  update=c.put('/api/admin/events/founder-dialogue',json=details,headers=headers)
  assert update.status_code==200,update.text
  assert update.json()['pending_revision'] is True
  assert c.get('/api/events/founder-dialogue').json()['venue']=='Gateway Suite'
  reopened=next(x for x in c.get('/api/admin/events').json() if x['slug']=='founder-dialogue')
  assert reopened['pending_data']['start']==details['start']
  approve=c.post('/api/admin/events/founder-dialogue/publish',json={},headers=headers)
  assert approve.status_code==200
  assert c.get('/api/events/founder-dialogue').json()['venue']=='Newly proposed venue'
  assert c.get('/api/events/founder-dialogue').json()['start']==details['start']
  assert '/events' in c.get('/').text
  assert 'id="events-empty"' in c.get('/').text
  assert c.get('/certificates/verify/not-a-real-cert').status_code==200
