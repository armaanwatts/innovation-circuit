import uuid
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
  for amount in ['0','-2','1.001','NaN']:
   assert root.post(base+'/expenses',headers=h,json={**payload,'amount':amount,'request_id':str(uuid.uuid4())}).status_code==422
  assert root.put(base+'/expense-budget',headers=h,json={'amount':'2000.00'}).status_code==200
  pending=root.post(base+'/expenses',headers=h,json={**payload,'title':'Equipment hire','amount':'500.10','category':'Equipment','status':'pending','request_id':str(uuid.uuid4())}).json()
  result=viewer.get(base+'/expenses').json();summary=result['summary'];assert summary['total_paise']==175035 and summary['paid_paise']==125025 and summary['pending_paise']==50010 and summary['remaining_paise']==24965
  assert not result['can_manage']
  assert len(result['items'])==2
  changed={**payload,'title':'Updated refreshments','amount':'1300.00'}
  updated=root.put(base+'/expenses/'+row['id'],headers={**h,'X-Content-Version':row['version']},json=changed);assert updated.status_code==200,updated.text
  assert root.put(base+'/expenses/'+row['id'],headers={**h,'X-Content-Version':row['version']},json=changed).status_code==409
  assert scoped.post('/api/admin/events/other-event/expenses/'+row['id']+'/void',headers=sh).status_code==403
  exported=viewer.get(base+'/expenses.csv');assert exported.status_code==200 and 'attachment' in exported.headers['content-disposition'] and "'=BAD()" in exported.text and '1300.00' in exported.text
  assert outsider.get(base+'/expenses.csv').status_code==403
  assert root.post(base+'/expenses/'+pending['id']+'/void',headers={**h,'X-Content-Version':pending['version']}).status_code==200
  summary=root.get(base+'/expenses').json()['summary'];assert summary['total_paise']==130000 and summary['pending_paise']==0
  assert root.post('/api/admin/site/items/'+row['id']+'/publish',headers=h).status_code==404
  assert row['id'] not in str(public.get('/api/site/public').json())
  assert 'Private financial note' not in str(public.get('/api/community').json())
  assert 'Private financial note' not in root.get('/api/admin/audit').text
 with DB() as s:assert s.scalar(select(SiteContent).where(SiteContent.kind=='expense_revision')) is not None
