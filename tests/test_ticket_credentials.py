import base64,json
from datetime import timedelta
import pytest,httpx
from fastapi import HTTPException
from sqlalchemy import select
from app import core,public,resend_transport
from app.core import DB,engine,new_id,utc,ph
from app.models import Base,User,Event,TicketCategory,Registration,SiteContent,Notification
from app.ticket_credentials import credential,queue_ticket,process_reissue_campaigns
from app.mail_templates import ticket_email_parts,render_html_email

@pytest.fixture(autouse=True)
def isolated():
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
 yield
 Base.metadata.drop_all(engine);Base.metadata.create_all(engine)

def test_stored_qr_survives_secret_change_and_email_contains_same_saved_qr(monkeypatch):
 with DB() as s:
  u=User(id=new_id(),email='owner@example.com',name='Owner',totp_secret='JBSWY3DPEHPK3PXP',pass_hash=ph.hash('long-password'));s.add(u);s.flush()
  e=Event(id=new_id(),slug='persistent-qr',title='Persistent QR',category='Talk',start='2026-11-20T08:00:00Z',created_by=u.id);s.add(e);s.flush()
  t=TicketCategory(id=new_id(),event_id=e.id,name='General',price=0,capacity=20);s.add(t);s.flush()
  r=Registration(reference='IC-0123456789AB',event_id=e.id,ticket_id=t.id,email='guest@example.com',name='Guest',status='confirmed');s.add(r);s.flush()
  data=credential(s,r);token='IC-EVENT-TICKET:'+public.qr_token(r,e,s);image=public.qr_image(r,e,s)
  assert image=='data:image/png;base64,'+data['qr_png']
  n=queue_ticket(s,r,e);assert n.recipient==r.email
  assert queue_ticket(s,r,e) is n
  s.commit();reference=r.reference
 with DB() as s:
  r=s.get(Registration,reference);e=s.get(Event,r.event_id)
  assert public.ticket_from_token(s,token).reference==reference
  monkeypatch.setattr(core,'SECRET','entirely-different-secret-abcdefghijklmnopqrstuvwxyz')
  assert public.ticket_from_token(s,token).reference==reference
  assert public.qr_token(r,e,s)==token.split(':',1)[1]
  assert public.qr_image(r,e,s)==image
  with pytest.raises(HTTPException):public.ticket_from_token(s,token[:-1]+('B' if token[-1]!='B' else 'A'))
  plain,png,ref=ticket_email_parts(n.body);assert ref==reference and png==base64.b64decode(data['qr_png'])
  assert 'TICKET_QR:' not in plain and data['token'] not in plain
  assert 'cid:ic-ticket-qr' in render_html_email(n.subject,n.body)
  assert data['token'] not in render_html_email(n.subject,n.body)
 captured={}
 monkeypatch.setenv('RESEND_API_KEY','test');monkeypatch.setenv('SMTP_FROM','events@example.com')
 def post(url,**kw):
  captured.update(kw);return httpx.Response(200,json={'id':'ticket-test'},request=httpx.Request('POST',url))
 monkeypatch.setattr(resend_transport.httpx,'post',post)
 resend_transport.send(n.recipient,n.subject,n.body,idempotency_key='test-ticket')
 attachments=captured['json']['attachments'];qr=next(a for a in attachments if a['content_id']=='ic-ticket-qr')
 assert qr['filename']==reference+'.png' and qr['content']==data['qr_png']
 assert data['token'] not in captured['json']['text']
 with DB() as s:
  s.add(Registration(reference='IC-0123456789AC',event_id=r.event_id,ticket_id=r.ticket_id,email='cancelled@example.com',name='Cancelled',status='cancelled'))
  s.add(Registration(reference='IC-0123456789AD',event_id=r.event_id,ticket_id=r.ticket_id,email='future@example.com',name='Future',status='confirmed',created_at=utc()+timedelta(days=1)))
  s.add(SiteContent(id=new_id(),kind='ticket_reissue_campaign',slug='test-reissue',status='draft',updated_by='test',draft_json=json.dumps({'event_slug':'persistent-qr','cutoff':utc().isoformat()})))
  s.commit()
 process_reissue_campaigns();process_reissue_campaigns()
 with DB() as s:
  jobs=s.scalars(select(Notification).where(Notification.dedupe_key=='ticket-qr/test-reissue/'+reference)).all()
  assert len(jobs)==1 and jobs[0].recipient=='guest@example.com'
  assert s.scalar(select(SiteContent).where(SiteContent.kind=='ticket_reissue_campaign')).status=='processed'
