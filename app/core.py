"""Shared configuration, database, real email, privileged login, and authorisation."""
import base64,hashlib,hmac,json,os,secrets,smtplib,ssl,struct,time,uuid,logging
from datetime import datetime,timedelta,timezone
from email.message import EmailMessage
from email.utils import formataddr,format_datetime,make_msgid,parseaddr
from .mail_templates import render_html_email,ticket_email_parts
from pathlib import Path
from typing import Optional
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from dotenv import load_dotenv
from fastapi import Depends,HTTPException,Request
from sqlalchemy import create_engine,select,event
from sqlalchemy.orm import Session,sessionmaker
from .models import Base,User,Role,RoleDefinition,PermissionOverride,SessionToken,Audit,Notification,utc
ROOT=Path(__file__).resolve().parent.parent
load_dotenv(ROOT/'.env')
from .hosted_config import configure_hosted_defaults
configure_hosted_defaults(os.environ)
DB_URL=os.getenv('DATABASE_URL',f'sqlite:///{ROOT / "data" / "innovation_circuit.db"}')
if DB_URL.startswith('postgres://'): DB_URL='postgresql+psycopg://'+DB_URL[11:]
if DB_URL.startswith('postgresql://'): DB_URL='postgresql+psycopg://'+DB_URL[13:]
if os.getenv('APP_ENV')=='production':
 for name in ('APP_SECRET','JOB_SECRET','RESEND_API_KEY'):
  if os.getenv(name,'').startswith('REPLACE_'):raise RuntimeError(name+' still contains a template placeholder')
 if not DB_URL.startswith('postgresql+psycopg://'):raise RuntimeError('Production requires a PostgreSQL DATABASE_URL')
 if os.getenv('STORAGE_BACKEND')!='cloudinary' or not os.getenv('CLOUDINARY_URL'):raise RuntimeError('Production requires Cloudinary storage')
 if os.getenv('EMAIL_BACKEND')!='resend' or not os.getenv('RESEND_API_KEY'):raise RuntimeError('Production requires Resend HTTPS email')
 if not (os.getenv('PUBLIC_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL','')).startswith('https://'):raise RuntimeError('Production requires an HTTPS PUBLIC_BASE_URL')
 if os.getenv('COOKIE_SECURE','true').lower()!='true':raise RuntimeError('Production requires secure cookies')
 if len(os.getenv('JOB_SECRET',''))<32:raise RuntimeError('Production requires a JOB_SECRET of at least 32 characters')
if DB_URL.startswith('sqlite:///'):
 p=DB_URL[10:];Path(p).parent.mkdir(parents=True,exist_ok=True)
engine=create_engine(DB_URL,pool_pre_ping=True,**({'pool_size':3,'max_overflow':2} if not DB_URL.startswith('sqlite') else {}),connect_args={'check_same_thread':False,'timeout':30} if DB_URL.startswith('sqlite') else {})
DB=sessionmaker(bind=engine,expire_on_commit=False)
SECRET=os.getenv('APP_SECRET','')
if len(SECRET)<32: raise RuntimeError('APP_SECRET must be set to a random secret of at least 32 characters in .env')
ph=PasswordHasher(time_cost=3,memory_cost=65536,parallelism=2)
PUB=(os.getenv('PUBLIC_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL') or 'http://127.0.0.1:8000').rstrip('/')
COOKIE_SECURE=os.getenv('COOKIE_SECURE','true').lower()=='true'

CAPABILITIES={
 'videos.manage':'Manage video library','videos.publish':'Publish video library',
 'projects.edit':'Edit project pages','profiles.edit':'Edit public people profiles','gallery.edit':'Edit website and event galleries',
 'events.create':'Create events','events.edit':'Edit assigned events','events.publish':'Publish events','events.archive':'Archive events','events.delete':'Remove and restore events',
 'registrations.view':'View attendees','registrations.export':'Export attendee records','registrations.manage':'Manage event registrations',
 'checkin.access':'Check in participants','checkin.offline':'Offline check-in','certificates.draft':'Prepare certificates',
 'certificates.issue':'Approve and issue certificates','finance.view':'View finances','finance.manage':'Manage event payments, expenses and budgets',
 'staff.assign':'Assign event staff','permissions.manage':'Change member permissions','people.manage':'Manage staff accounts',
 'audit.view':'View action history','invitations.manage':'Invite participants',
 'content.manage':'Edit main website content','content.publish':'Publish main website content','media.upload':'Upload website images'
}
DEFAULT_ROLES={
 'superadmin':set(CAPABILITIES),
 'leadership':{'content.manage','content.publish','media.upload','events.create','events.edit','events.publish','events.archive','registrations.view','certificates.draft','certificates.issue','audit.view','finance.view'},
 'central_admin':{'content.manage','media.upload','events.create','events.edit','events.publish','events.archive','registrations.view','registrations.manage','checkin.access','checkin.offline','certificates.draft','certificates.issue','people.manage','staff.assign','invitations.manage','audit.view'},
 'division_head':{'events.create','events.edit','registrations.view','invitations.manage','certificates.draft'},
 'organiser':{'events.create','events.edit','registrations.view','registrations.manage','checkin.access','checkin.offline','invitations.manage','certificates.draft'},
 'registration_staff':{'registrations.view','registrations.manage'},
 'checkin_staff':{'checkin.access','checkin.offline'},
 'certificate_manager':{'certificates.draft','certificates.issue','registrations.view'},
 'finance_admin':{'finance.view','finance.manage','registrations.view'},
 'judge':set(),
 'mentor':set(),
}

def hid(value:str)->str:return hmac.new(SECRET.encode(),value.encode(),hashlib.sha256).hexdigest()
def new_id():return str(uuid.uuid4())
def aware(dt):return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt
def unexpired(dt):return not dt or aware(dt)>utc()
def email_send(to:str,subject:str,body:str,*,idempotency_key=None):
 """Send multipart text+HTML over authenticated TLS; return only on SMTP acceptance.

 For security, neither message bodies (OTP codes) nor SMTP passwords are logged.
 """
 if os.getenv('EMAIL_BACKEND','smtp')=='resend':
  from .resend_transport import send
  return send(to,subject,body,idempotency_key=idempotency_key)
 host=os.getenv('SMTP_HOST','').strip()
 raw_from=os.getenv('SMTP_FROM','').strip()
 addr=parseaddr(raw_from)[1]
 if not host or not addr:raise HTTPException(503,'Email delivery is not configured; contact the organiser.')
 if '\n' in to or '\r' in to or '\n' in subject or '\r' in subject:raise HTTPException(400,'Invalid email header')
 msg=EmailMessage()
 msg['To']=to
 msg['From']=formataddr((os.getenv('SMTP_FROM_NAME','The Innovation Circuit').strip(),addr))
 msg['Subject']=subject
 msg['Date']=format_datetime(utc())
 msg['Message-ID']=make_msgid(domain=addr.rsplit('@',1)[-1])
 reply_to=os.getenv('SMTP_REPLY_TO','').strip()
 if reply_to and parseaddr(reply_to)[1]:msg['Reply-To']=reply_to
 clean_body,ticket_png,ticket_ref=ticket_email_parts(body)
 msg.set_content(clean_body)
 msg.add_alternative(render_html_email(subject,body),subtype='html')
 # Email clients (including Gmail) block JavaScript. Instead, attach an animated
 # GIF rendered from the supplied live HTML logo, within the message itself.
 # A static first frame is still visible in clients without GIF animation.
 logo=Path(__file__).resolve().parent/'assets'/'innovation-circuit-logo-email.gif'
 if logo.is_file():
  html_part=msg.get_body(preferencelist=('html',))
  html_part.add_related(logo.read_bytes(),maintype='image',subtype='gif',
                        cid='<ic-logo@theinnovationcircle.online>',
                        filename='innovation-circuit-logo.gif',disposition='inline')

 if ticket_png:
  msg.get_payload()[-1].add_related(ticket_png,maintype='image',subtype='png',cid='<ic-ticket-qr>',filename=ticket_ref+'.png',disposition='inline')

 port=int(os.getenv('SMTP_PORT','587'))
 timeout=max(3,min(60,int(os.getenv('SMTP_TIMEOUT','15'))))
 context=ssl.create_default_context()
 try:
  if port in (465,2465):
   session=smtplib.SMTP_SSL(host,port,timeout=timeout,context=context)
  else:
   session=smtplib.SMTP(host,port,timeout=timeout)
  with session as smtp:
   smtp.ehlo()
   if port not in (465,2465):
    if os.getenv('SMTP_STARTTLS','true').lower()!='true':
     raise HTTPException(503,'Secure SMTP (STARTTLS) must be enabled.')
    smtp.starttls(context=context);smtp.ehlo()
   if os.getenv('SMTP_USER'):
    smtp.login(os.environ['SMTP_USER'],os.getenv('SMTP_PASSWORD',''))
   smtp.send_message(msg)
 except HTTPException:raise
 except (smtplib.SMTPException,OSError,TimeoutError) as exc:
  # Never log credentials, recipient contents or OTP codes.
  logging.getLogger('innovation_circuit.email').warning('SMTP transport error: %s',type(exc).__name__)
  raise HTTPException(503,'Email provider could not accept this message. Please retry or contact the organiser.') from None

def enqueue(s:Session,to:str,subject:str,body:str):
 n=Notification(id=new_id(),recipient=to,subject=subject,body=body,status='pending',attempts=0)
 s.add(n)
 return n
def audit(s:Session,actor:str,action:str,entity:str,details:dict|None=None):
 s.add(Audit(id=new_id(),actor_id=actor,action=action,entity=entity,detail=json.dumps(details or {},default=str)))
def totp_secret():return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')
def get_totp(secret:str,at:int|None=None):
 at=int(time.time()) if at is None else int(at)
 raw=base64.b32decode(secret+'='*((-len(secret))%8))
 digest=hmac.new(raw,struct.pack('>Q',at//30),hashlib.sha1).digest()
 offset=digest[-1]&15
 return f'{(int.from_bytes(digest[offset:offset+4],"big") & 0x7fffffff)%1000000:06d}'
def totp_valid(secret:str,code:str):
 if not code or len(code)!=6 or not code.isdigit():return False
 return any(hmac.compare_digest(get_totp(secret,int(time.time())+30*d),code) for d in (-1,0,1))
def totp_uri(email:str,secret:str):
 from urllib.parse import quote
 return f'otpauth://totp/Innovation%20Circuit:{quote(email)}?secret={secret}&issuer=Innovation%20Circuit&digits=6&period=30'

def request_session(req:Request,s:Session):
 cookie=req.cookies.get('ic_admin_session','')
 if not cookie:return None,None
 token=s.get(SessionToken,hid(cookie))
 if not token or not unexpired(token.expires_at):return None,None
 user=s.get(User,token.user_id)
 if not user or not user.active:return None,None
 return user,token

def login_required(req:Request):
 with DB() as s:
  user,token=request_session(req,s)
  if not user:raise HTTPException(401,'Staff login required')
  return {'id':user.id,'email':user.email,'name':user.name}

def session_csrf(token_hash:str):
 # Session-bound, unguessable and stable across tabs. Never rotate on a GET.
 return hmac.new(SECRET.encode(),('ic-csrf-v1:'+token_hash).encode(),hashlib.sha256).hexdigest()

def require_csrf(req:Request,s:Session,token:SessionToken):
 if req.method not in ('GET','HEAD','OPTIONS'):
  header=req.headers.get('x-csrf-token','')
  if not hmac.compare_digest(hid(header),token.csrf_hash):raise HTTPException(403,'CSRF token missing or invalid')

def removed_role_keys(s:Session):
 from .models import SiteContent
 if 'removed_role_keys' not in s.info:s.info['removed_role_keys']=set(s.scalars(select(SiteContent.slug).where(SiteContent.kind=='removed_role')).all())
 return s.info['removed_role_keys']

def permission_roles(s:Session,user_id:str):
 cache=s.info.setdefault('permission_roles',{})
 if user_id not in cache:cache[user_id]=s.scalars(select(Role).where(Role.user_id==user_id).execution_options(populate_existing=True)).all()
 return cache[user_id]

def permission_overrides(s:Session,user_id:str):
 cache=s.info.setdefault('permission_overrides',{})
 if user_id not in cache:cache[user_id]=s.scalars(select(PermissionOverride).where(PermissionOverride.user_id==user_id).execution_options(populate_existing=True)).all()
 return cache[user_id]

def clear_permission_snapshot(s,*args):
 for key in ('permission_roles','permission_overrides','permission_definitions','removed_role_keys'):s.info.pop(key,None)

# These snapshots live only inside a single DB Session, never across requests.
event.listen(Session,'after_flush',clear_permission_snapshot)
event.listen(Session,'after_commit',clear_permission_snapshot)
event.listen(Session,'after_rollback',clear_permission_snapshot)
@event.listens_for(Session,'do_orm_execute')
def invalidate_permission_bulk_write(state):
 if state.is_update or state.is_delete:clear_permission_snapshot(state.session)

def role_permissions(s:Session,role_name:str):
 if role_name in removed_role_keys(s):return set()
 if role_name in DEFAULT_ROLES:return DEFAULT_ROLES[role_name]
 cache=s.info.setdefault('permission_definitions',{})
 if role_name not in cache:
  definition=s.get(RoleDefinition,role_name)
  try:cache[role_name]=(set(json.loads(definition.permissions_json)) & set(CAPABILITIES)) if definition else set()
  except (ValueError,TypeError):cache[role_name]=set()
 return cache[role_name]

def role_choices(s:Session):
 removed=removed_role_keys(s)
 return [{'key':key,'label':key.replace('_',' ').title(),'description':'Built-in role',
          'permissions':sorted(caps),'built_in':True} for key,caps in DEFAULT_ROLES.items() if key not in removed] + [
          {'key':r.key,'label':r.label,'description':r.description,
           'permissions':sorted(role_permissions(s,r.key)),'built_in':False} for r in s.scalars(select(RoleDefinition).order_by(RoleDefinition.label)).all()]

def is_superadmin(s:Session,user_id:str):
 """Use current, active society roles; never trust a browser-supplied flag."""
 if s.new or s.dirty or s.deleted:s.flush()
 return any(r.role=='superadmin' and r.scope_kind=='society' and unexpired(r.expires_at) for r in permission_roles(s,user_id))

def approve_publication(s:Session,user,entity:str,data:dict,field='consent'):
 """A Superadmin's explicit publish action records their publication approval."""
 if not is_superadmin(s,user.id):return False
 data[field]=True
 audit(s,user.id,'content.superadmin_approval',entity,{'approval':'explicit_publish_action','field':field})
 return True

def permitted(s:Session,user_id:str,capability:str,scope_kind:str='society',scope_id:str='*'):
 """Deny overrides inherited grants. Event/Division grants do not grant society-wide access."""
 if s.new or s.dirty or s.deleted:s.flush()
 roles=permission_roles(s,user_id)
 active=[r for r in roles if unexpired(r.expires_at)]
 if any(r.role=='superadmin' and r.scope_kind=='society' for r in active):return True
 def match(kind,ident):
  if kind=='society':return True
  return scope_kind==kind and (ident==scope_id or ident=='*')
 overrides=permission_overrides(s,user_id)
 matched=[x for x in overrides if x.capability==capability and unexpired(x.expires_at) and match(x.scope_kind,x.scope_id)]
 if any(x.state=='deny' for x in matched):return False
 if any(x.state=='allow' for x in matched):return True
 return any(capability in role_permissions(s,r.role) and match(r.scope_kind,r.scope_id) for r in active)

def require(req:Request,s:Session,cap:str,kind:str='society',ident:str='*'):
 user,token=request_session(req,s)
 if not user:raise HTTPException(401,'Staff login required')
 require_csrf(req,s,token)
 if not permitted(s,user.id,cap,kind,ident):raise HTTPException(403,'Permission denied')
 return user

def public_roles(s:Session,user_id:str):
 rows=s.scalars(select(Role).where(Role.user_id==user_id)).all()
 return [{'id':r.id,'role':r.role,'scope_kind':r.scope_kind,'scope_id':r.scope_id,'expires_at':r.expires_at.isoformat() if r.expires_at else None} for r in rows]
