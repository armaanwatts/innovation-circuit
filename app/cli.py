from .core import aware
"""CLI for initial Super Admin provisioning and SMTP outbox delivery."""
import argparse,getpass,os,time
from urllib.parse import urlsplit
from datetime import datetime,timedelta,timezone
from sqlalchemy import select
from .core import DB,engine,ph,new_id,totp_secret,totp_uri,email_send,utc,enqueue
from .models import Base,User,Role,Notification,Event,Registration

def bootstrap():
 Base.metadata.create_all(engine)
 with DB() as s:
  existing=s.scalar(select(Role).where(Role.role=='superadmin',Role.scope_kind=='society'))
  if existing:
   print('A Super Admin role is already present. No automatic administrator account will be created.')
   return
  email=input('Super Admin email: ').strip().lower()
  name=input('Super Admin full name: ').strip()
  if not email or '@' not in email or len(name)<2:raise SystemExit('Enter a valid name and email.')
  pwd=getpass.getpass('New Super Admin password (minimum 12 characters): ')
  confirmation=getpass.getpass('Confirm password: ')
  if len(pwd)<12 or pwd!=confirmation:raise SystemExit('Password was too short or did not match.')
  secret=totp_secret();u=User(id=new_id(),email=email,name=name,pass_hash=ph.hash(pwd),totp_secret=secret,active=True)
  s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'))
  s.commit()
  print('\n=== AUTHENTICATOR ENROLMENT — KEEP PRIVATE ===')
  print('Add the following URI or the secret in your authenticator app:')
  print(totp_uri(email,secret))
  print('Recovery requires privileged database access. Store this setup securely.\n')

def reminders(s):
 # Queue exactly one 24-hour reminder per confirmed registration.
 from sqlalchemy import and_
 now=utc()
 es=s.scalars(select(Event).where(Event.status=='published')).all()
 for e in es:
  try:begin=datetime.fromisoformat(e.start.replace('Z','+00:00'))
  except Exception:continue
  if begin.tzinfo is None:begin=begin.replace(tzinfo=timezone.utc)
  if not (now<begin<=now+timedelta(hours=24)):continue
  regs=s.scalars(select(Registration).where(Registration.event_id==e.id,Registration.status.in_(['confirmed','checked_in']))).all()
  for r in regs:
   key=f'reminder:{e.id}:{r.reference}:24hr'
   existing=s.scalar(select(Notification).where(Notification.dedupe_key==key))
   if not existing:
    job=enqueue(s,r.email,'Reminder · '+e.title,f'Your Innovation Circuit event {e.title} starts on {e.start}.\n\nRegistration reference: {r.reference}.\nBring your confirmed QR ticket and check organiser updates for venue details.')
    job.dedupe_key=key
 s.commit()

def deliver(once=True):
 from .jobs import process_queue
 Base.metadata.create_all(engine)
 while True:
  result=process_queue()
  if once:print(result);return
  time.sleep(30)


def mail_check():
 host=os.getenv('SMTP_HOST','').strip()
 sender=os.getenv('SMTP_FROM','').strip()
 base=os.getenv('PUBLIC_BASE_URL','http://127.0.0.1:8000').strip()
 parsed=urlsplit(base)
 safe_host=parsed.hostname or '(missing)'
 print('SMTP host:',host or '(not configured)')
 print('SMTP port:',os.getenv('SMTP_PORT','587'))
 print('Sender:',sender or '(not configured)')
 print('Public website host:',safe_host)
 if parsed.scheme!='https' or safe_host in ('localhost','127.0.0.1','0.0.0.0') or safe_host.startswith(('192.168.','10.')):
  print('WARNING: invitation and certificate links require a public HTTPS domain before sending to external guests.')
 backend=os.getenv('EMAIL_BACKEND','smtp')
 print('Email transport:',backend)
 if not sender or (not os.getenv('RESEND_API_KEY') if backend=='resend' else not host):raise SystemExit('Email configuration incomplete. See .env.example')
 print('Configuration check finished. This does not test delivery or inbox placement.')

def mail_test(recipient):
 if not recipient or '@' not in recipient:raise SystemExit('Provide a valid test recipient with --to')
 email_send(recipient,'Innovation Circuit · Test email',
            'Hello,\n\nThis is a delivery test from The Innovation Circuit.\n\nIf you received it, your email provider accepted the message and sent it to this mailbox.\n\nThe Innovation Circuit')
 print('Email provider accepted the test message for:',recipient)
 print('Check the inbox and spam folder, and review actual delivery in Resend.')

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('command',choices=['bootstrap','worker','worker-once','mail-check','mail-test']);parser.add_argument('--to',default='');a=parser.parse_args()
 if a.command=='bootstrap':bootstrap()
 elif a.command=='mail-check':mail_check()
 elif a.command=='mail-test':mail_test(a.to)
 else:deliver(once=a.command=='worker-once')
