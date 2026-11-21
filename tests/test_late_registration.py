import csv,io,json
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.core import DB,engine,new_id,ph,utc,get_totp
from app.models import Base,User,Role,Event,TicketCategory,Registration,SiteContent,Notification
from app.public import ticket_from_token

@pytest.fixture
def late_client():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 with DB() as s:
  u=User(id=new_id(),email='lateadmin@example.com',name='Late Admin',pass_hash=ph.hash('secure-password-123'),totp_secret='JBSWY3DPEHPK3PXP',active=True);s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'))
  for slug in ['past-event','other-event']:
   e=Event(id=new_id(),slug=slug,title=slug,category='Talk',start=(utc()-timedelta(days=1)).isoformat(),status='published',published_at=utc()-timedelta(days=2),created_by=u.id,capacity=10,question='Course?');s.add(e);s.flush();s.add(TicketCategory(id=new_id(),event_id=e.id,name='General',price=0,capacity=10,closes_at=(utc()-timedelta(days=1)).isoformat()))
  s.commit()
 with TestClient(app) as c:
  auth=c.post('/api/admin/login',json={'email':'lateadmin@example.com','password':'secure-password-123','totp':get_totp('JBSWY3DPEHPK3PXP')});h={'X-CSRF-Token':auth.json()['csrf']}
  with DB() as s:e=s.scalar(select(Event).where(Event.slug=='past-event'));ticket=s.scalar(select(TicketCategory).where(TicketCategory.event_id==e.id)).id
  yield c,h,ticket

def payload(ticket,**overrides):return {'ticket_id':ticket,'email':'late@example.com','name':'Late Attendee','affiliation':'York','phone':'9999999999','custom_answer':'Computer Science','reason':'Arrived after registration closed','terms_accepted':True,**overrides}

def test_late_registration_preserves_closed_public_flow_and_saved_form(late_client):
 c,h,t=late_client;p=payload(t)
 assert c.post('/api/registrations',json={**p,'event_slug':'past-event','verification_token':'none'}).status_code==409
 assert c.post('/api/admin/events/past-event/staff-registrations',json=p).status_code==403
 result=c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=p);assert result.status_code==200,result.text
 d=result.json();assert d['status']=='confirmed' and d['qr'].startswith('data:image/png;base64,')
 with DB() as s:
  r=s.get(Registration,d['reference']);assert not r.checked_in_at
  snap=s.scalar(select(SiteContent).where(SiteContent.kind=='registration_form',SiteContent.slug==r.reference));saved=json.loads(snap.draft_json)
  assert saved['custom_answer']=='Computer Science' and saved['source']=='staff_registration' and saved['staff_reason']==p['reason'] and saved['terms_accepted']
  assert s.scalar(select(Notification).where(Notification.recipient==p['email']))
 assert c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=p).status_code==409

def test_manual_attendance_and_checked_in_csv(late_client):
 c,h,t=late_client
 d=c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=payload(t,name='=SUM(1,1)')).json()
 c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=payload(t,email='absent@example.com',name='Not Attended'))
 p={'reference':d['reference'],'attended':True,'reason':'Confirmed by registration desk'}
 assert c.post('/api/admin/events/other-event/manual-checkin',headers=h,json=p).status_code==404
 assert c.post('/api/admin/events/past-event/manual-checkin',headers=h,json={**p,'attended':False}).status_code==422
 assert c.post('/api/admin/events/past-event/manual-checkin',headers=h,json=p).json()['result']=='checked_in'
 assert c.post('/api/admin/events/past-event/manual-checkin',headers=h,json=p).json()['result']=='already_checked_in'
 exported=c.get('/api/admin/events/past-event/checked-in.csv');assert exported.status_code==200
 rows=list(csv.reader(io.StringIO(exported.content.decode('utf-8-sig'))));assert len(rows)==2 and rows[1][1]=="'=SUM(1,1)" and rows[1][4]=='Present'
 assert 'Not Attended' not in exported.text and d['reference'] in exported.text
 assert c.get('/api/admin/events/other-event/checked-in.csv').text.count('\n')==1

def test_capacity_payments_and_archived_entry(late_client):
 c,h,t=late_client
 with DB() as s:
  ticket=s.get(TicketCategory,t);ticket.price=5000;s.commit()
 paid=c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=payload(t)).json();assert paid['status']=='pending_payment' and not paid['qr']
 assert c.post('/api/admin/events/past-event/manual-checkin',headers=h,json={'reference':paid['reference'],'reason':'Desk verification','attended':True}).status_code==409
 with DB() as s:
  e=s.scalar(select(Event).where(Event.slug=='past-event'));e.capacity=1;s.commit()
 assert c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=payload(t,email='second@example.com')).status_code==409
 with DB() as s:
  e=s.scalar(select(Event).where(Event.slug=='past-event'));e.capacity=10;e.status='archived';ticket=s.get(TicketCategory,t);ticket.price=0;s.commit()
 archived=c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=payload(t,email='archived@example.com')).json();assert archived['status']=='confirmed'
 assert c.post('/api/admin/events/past-event/manual-checkin',headers=h,json={'reference':archived['reference'],'reason':'Attendance confirmed from desk records','attended':True,'attended_at':(utc()-timedelta(days=1)).isoformat()}).status_code==200

def test_scoped_permissions_and_export_restriction(late_client):
 c,h,t=late_client
 with DB() as s:
  user=s.scalar(select(User).where(User.email=='lateadmin@example.com'));roles=s.scalars(select(Role).where(Role.user_id==user.id)).all()
  for role in roles:s.delete(role)
  s.add(Role(id=new_id(),user_id=user.id,role='registration_staff',scope_kind='event',scope_id='past-event'));s.commit()
 assert c.post('/api/admin/events/past-event/staff-registrations',headers=h,json=payload(t)).status_code==200
 assert c.get('/api/admin/events/past-event/checked-in.csv').status_code==403
 assert c.post('/api/admin/events/other-event/staff-registrations',headers=h,json=payload(t)).status_code==403
