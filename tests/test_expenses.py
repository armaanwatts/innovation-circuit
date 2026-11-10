import uuid,io
from PIL import Image
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.core import DB,engine,new_id,ph,totp_secret,get_totp
from app.models import Base,User,Role,SiteContent

@pytest.fixture(autouse=True)
def reset_expense_tests():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 yield
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)

def test_private_scoped_expenses_budget_versions_exports_and_totals():
 secrets={}
 with DB() as s:
  for email,role,scope in [('finance@example.com','superadmin','*'),('viewer@example.com','leadership','*'),('scoped@example.com','finance_admin','ledger-event'),('outsider@example.com','organiser','*')]:
   secret=totp_secret();secrets[email]=secret;u=User(id=new_id(),name=email,email=email,pass_hash=ph.hash('long-test-password-123'),totp_secret=secret,active=True);s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role=role,scope_kind='event' if scope!='*' else 'society',scope_id=scope))
  s.commit()
 def login(c,email):return {'X-CSRF-Token':c.post('/api/admin/login',json={'email':email,'password':'long-test-password-123','totp':get_totp(secrets[email])}).json()['csrf']}
 with TestClient(app) as root,TestClient(app) as viewer,TestClient(app) as scoped,TestClient(app) as outsider,TestClient(app) as public:
  h=login(root,'finance@example.com');vh=login(viewer,'viewer@example.com');sh=login(scoped,'scoped@example.com');oh=login(outsider,'outsider@example.com')
  for slug in ['ledger-event','other-event']:
   assert root.post('/api/admin/events',headers=h,json={'slug':slug,'title':'Ledger event','start':'2027-01-01T12:00:00+05:30'}).status_code==200
  base='/api/admin/events/ledger-event';payload={'title':'Refreshments','category':'Food & refreshments','amount':'1250.25','incurred_on':'2026-11-10','status':'paid','vendor':'=BAD()','notes':'Private financial note','request_id':str(uuid.uuid4())}
  assert public.get(base+'/expenses').status_code==401
  assert outsider.get(base+'/expenses').status_code==403
  assert scoped.get('/api/admin/events/other-event/expenses').status_code==403
  assert root.post(base+'/expenses',json=payload).status_code==403
  assert viewer.post(base+'/expenses',headers=vh,json=payload).status_code==403
  made=scoped.post(base+'/expenses',headers=sh,json=payload);assert made.status_code==200,made.text
  row=made.json();assert row['amount_paise']==125025
  assert scoped.post(base+'/expenses',headers=sh,json=payload).json()['id']==row['id']
  assert scoped.post(base+'/expenses',headers=sh,json={**payload,'amount':'1.00'}).status_code==409

  image=io.BytesIO();Image.new('RGB',(100,80),'white').save(image,format='PNG');receipt=base+'/expenses/'+row['id']+'/receipt'
  assert public.get(receipt).status_code==401
  assert outsider.get(receipt).status_code==403
  assert scoped.post(receipt,headers=sh,files={'file':('fake.png',b'<script>bad</script>','image/png')}).status_code==409
  assert scoped.post(receipt,headers={**sh,'X-Content-Version':row['version']},files={'file':('fake.png',b'<script>bad</script>','image/png')}).status_code==415
  upload=scoped.post(receipt,headers={**sh,'X-Content-Version':row['version']},files={'file':('receipt.png',image.getvalue(),'image/png')});assert upload.status_code==200,upload.text
  receipt_row=upload.json();assert receipt_row['receipt_name'].endswith('.webp')
  assert 'no-store' in viewer.get(receipt).headers['cache-control']
  assert viewer.get(receipt).content.startswith(b'RIFF')
  assert scoped.get('/api/admin/events/other-event/expenses/'+row['id']+'/receipt').status_code==403
  assert viewer.delete(receipt,headers=vh).status_code==403
  assert scoped.delete(receipt,headers={**sh,'X-Content-Version':row['version']}).status_code==409
  row=receipt_row
  for amount in ['0','-2','1.001','NaN']:
   assert root.post(base+'/expenses',headers=h,json={**payload,'amount':amount,'request_id':str(uuid.uuid4())}).status_code==422
  assert root.put(base+'/expense-budget',headers=h,json={'amount':'2000.00'}).status_code==200
  pending=root.post(base+'/expenses',headers=h,json={**payload,'title':'Equipment hire','amount':'500.10','category':'Equipment','status':'pending','request_id':str(uuid.uuid4())}).json()
  result=viewer.get(base+'/expenses').json();summary=result['summary'];assert summary['total_paise']==175035 and summary['paid_paise']==125025 and summary['pending_paise']==50010 and summary['remaining_paise']==24965
  assert not result['can_manage']
  assert len(result['items'])==2
  changed={**payload,'title':'Updated refreshments','amount':'1300.00'}
  updated=root.put(base+'/expenses/'+row['id'],headers={**h,'X-Content-Version':row['version']},json=changed);assert updated.status_code==200,updated.text
  assert updated.json()['receipt_name']==row['receipt_name']
  assert root.put(base+'/expenses/'+row['id'],headers={**h,'X-Content-Version':row['version']},json=changed).status_code==409
  assert scoped.post('/api/admin/events/other-event/expenses/'+row['id']+'/void',headers=sh).status_code==403
  exported=viewer.get(base+'/expenses.csv');assert exported.status_code==200 and 'attachment' in exported.headers['content-disposition'] and "'=BAD()" in exported.text and '1300.00' in exported.text
  assert outsider.get(base+'/expenses.csv').status_code==403
  assert root.post(base+'/expenses/'+pending['id']+'/void',headers={**h,'X-Content-Version':pending['version']}).status_code==200
  summary=root.get(base+'/expenses').json()['summary'];assert summary['total_paise']==130000 and summary['pending_paise']==0
  assert root.post('/api/admin/site/items/'+row['id']+'/publish',headers=h).status_code==404
  general='/api/admin/finance/general/expenses'
  assert scoped.get('/api/admin/finance/overview').status_code==403
  assert scoped.get(general).status_code==403
  assert viewer.post(general,headers=vh,json=payload).status_code==403
  g=root.post(general,headers=h,json={**payload,'amount':'250.50','category':'Subscriptions & software','request_id':str(uuid.uuid4())});assert g.status_code==200,g.text
  general_row=g.json();assert general_row['event_id'] is None
  general_receipt=general+'/'+general_row['id']+'/receipt'
  gup=root.post(general_receipt,headers={**h,'X-Content-Version':general_row['version']},files={'file':('invoice.png',image.getvalue(),'image/png')});assert gup.status_code==200,gup.text
  general_row=gup.json();assert root.get(general_receipt).status_code==200
  assert scoped.get(general_receipt).status_code==403
  other=root.post('/api/admin/events/other-event/expenses',headers=h,json={**payload,'amount':'100.00','request_id':str(uuid.uuid4())});assert other.status_code==200
  overview=viewer.get('/api/admin/finance/overview').json()
  assert overview['general_paise']==25050 and overview['events_paise']==140000 and overview['total_paise']==165050
  assert overview['total_paise']==overview['paid_paise']+overview['pending_paise']
  combined=viewer.get('/api/admin/finance/expenses.csv');assert combined.status_code==200 and 'General society' in combined.text and '250.50' in combined.text and '1300.00' in combined.text
  assert scoped.get('/api/admin/finance/expenses.csv').status_code==403
  assert len(root.get(general).json()['items'])==1
  assert len(root.get(base+'/expenses').json()['items'])==2
  assert 'general-society-expenses.csv' in root.get('/api/admin/finance/general/expenses.csv').headers['content-disposition']
  edit=root.put(general+'/'+general_row['id'],headers={**h,'X-Content-Version':general_row['version']},json={**payload,'amount':'300.00'});assert edit.status_code==200
  assert root.put(general+'/'+general_row['id'],headers={**h,'X-Content-Version':general_row['version']},json=payload).status_code==409
  assert root.put(general+'/'+row['id'],headers={**h,'X-Content-Version':row['version']},json=payload).status_code==404
  assert root.post(general+'/'+general_row['id']+'/void',headers={**h,'X-Content-Version':edit.json()['version']}).status_code==200
  assert root.get('/api/admin/finance/overview').json()['total_paise']==140000
  removed=root.delete(receipt,headers={**h,'X-Content-Version':updated.json()['version']});assert removed.status_code==200
  assert root.get(receipt).status_code==404
  assert root.get(general_receipt).status_code==200 # voided receipts remain available to authorised finance viewers
  assert row['id'] not in str(public.get('/api/site/public').json())
  assert 'Private financial note' not in str(public.get('/api/community').json())
  assert 'Private financial note' not in root.get('/api/admin/audit').text
 with DB() as s:assert s.scalar(select(SiteContent).where(SiteContent.kind=='expense_revision')) is not None
