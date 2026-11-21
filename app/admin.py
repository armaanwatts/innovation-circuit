"""One scoped event-management workspace; Super Admin manages all permissions directly."""
import base64,csv,hmac,io,json,os,secrets,re
from urllib.parse import quote
from zoneinfo import ZoneInfo
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from fastapi import APIRouter,HTTPException,Request,UploadFile,File,Form
from fastapi.responses import FileResponse,StreamingResponse
from pydantic import BaseModel,Field,EmailStr
from sqlalchemy import select,delete,func,text
from sqlalchemy.orm import Session
from .core import DB,ROOT,PUB,SECRET,CAPABILITIES,DEFAULT_ROLES,ph,totp_valid,totp_secret,totp_uri,request_session,require_csrf,session_csrf,require,permitted,hid,new_id,utc,unexpired,enqueue,email_send,audit,aware,COOKIE_SECURE,role_choices,role_permissions,removed_role_keys,permission_roles
from .models import User,Role,PermissionOverride,SessionToken,Event,TicketCategory,Registration,Invitation,AttendanceSync,Certificate,CertificateTemplate,Audit,Notification,LoginAttempt,RoleDefinition,EventPeopleMigration,EventPerson,SiteContent
from .richtext import clean_story
from .public import as_public_event,lock_event,event_full,event_or_404,qr_token,ticket_from_token,response_reg,categories,count_seats

router=APIRouter(prefix='/api/admin',tags=['management'])
class Login(BaseModel):
 email:EmailStr; password:str;totp:str=Field(pattern=r'^\d{6}$')
class StaffCreate(BaseModel):
 name:str=Field(min_length=2,max_length=160)
 email:EmailStr
 password:str=Field(min_length=12,max_length=120)
 role:str='organiser'
class RoleDefinitionIn(BaseModel):
 name:str=Field(min_length=3,max_length=80)
 description:str=Field(default='',max_length=250)
 permissions:list[str]=Field(default_factory=list,max_length=len(CAPABILITIES))

class RoleIn(BaseModel):
 role:str
 scope_kind:str='society'
 scope_id:str='*'
 expires_at:str|None=None
class OverrideIn(BaseModel):
 capability:str;state:str
 scope_kind:str='society';scope_id:str='*'
 expires_at:str|None=None
class EventPersonIn(BaseModel):
 id:str|None=None
 name:str=Field(min_length=1,max_length=160)
 designation:str=Field(default='',max_length=160)
 organisation:str=Field(default='',max_length=160)
 bio:str=Field(default='',max_length=1200)

class EventIn(BaseModel):
 title:str=Field(min_length=3,max_length=200)
 slug:str=Field(pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$',max_length=150)
 category:str=Field(default='Conversation',max_length=80)
 start:str
 end:str='';duration:str='';location:str='University of York, Mumbai';venue:str='';mode:str='In person'
 capacity:int=Field(default=40,ge=1,le=100000)
 visibility:str='public';eligibility:str='all';invitation_required:bool=False
 description:str='';long:str='';speaker:str='';speakerRole:str='';hosts:list[EventPersonIn]|None=None;speakers:list[EventPersonIn]|None=None;agenda:list=Field(default_factory=list);faqs:list=Field(default_factory=list)
 question:str='';art:str='ai';glyph:str='✳';division:str='general'
 tickets:list[dict]=Field(default_factory=list)
class InvitationIn(BaseModel):
 email:EmailStr
 guest_name:str=Field(default='',max_length=120)
 personal_message:str=Field(default='',max_length=1800)
 important_info:str=Field(default='',max_length=1000)
 host_type:str=Field(default='team',pattern=r'^(team|faculty)$')
 host_name:str=Field(default='The Innovation Circuit Team',max_length=150)
 host_title:str=Field(default='',max_length=160)
 faculty_authorized:bool=False
 hours:int=Field(default=168,ge=1,le=2160)
class CheckIn(BaseModel):
 token:str
 op_id:str|None=None
class SyncIn(BaseModel):
 operations:list[CheckIn]=Field(max_length=100)
class CertificateDraft(BaseModel):
 reference:str
 kind:str=Field(default='Participation',max_length=50)
class FinanceChange(BaseModel):
 reference:str
 action:str
 note:str=Field(default='',max_length=500)


class ProfileUpdate(BaseModel):
 name:str=Field(min_length=2,max_length=160)
class PasswordUpdate(BaseModel):
 current_password:str=Field(max_length=120)
 new_password:str=Field(min_length=12,max_length=120)
 totp:str=Field(pattern=r'^\d{6}$')

def account_session(req,s):
 user,token=request_session(req,s)
 if not user:raise HTTPException(401,'Staff login required')
 require_csrf(req,s,token)
 return user,token

@router.put('/account/profile')
def update_profile(p:ProfileUpdate,req:Request):
 with DB() as s:
  user,token=account_session(req,s)
  name=p.name.strip()
  if len(name)<2:raise HTTPException(422,'Enter your full name (at least 2 characters).')
  user.name=name
  audit(s,user.id,'account.profile_updated',user.id,{})
  s.commit()
  return {'name':name,'email':user.email}

@router.post('/account/password')
def update_password(p:PasswordUpdate,req:Request):
 with DB() as s:
  user,token=account_session(req,s)
  since=utc()-timedelta(minutes=15)
  failures=s.scalar(select(func.count(LoginAttempt.id)).where(LoginAttempt.email==user.email,LoginAttempt.success==False,LoginAttempt.created_at>=since)) or 0
  if failures>=6:raise HTTPException(429,'Too many attempts. Try again in 15 minutes.')
  valid=False
  try:valid=ph.verify(user.pass_hash,p.current_password) and totp_valid(user.totp_secret,p.totp)
  except Exception:pass
  if not valid:
   s.add(LoginAttempt(id=new_id(),email=user.email,ip_hash=hid('ip:'+str(req.client.host if req.client else 'unknown')),success=False));s.commit()
   raise HTTPException(400,'Current password or authenticator code is incorrect.')
  if p.new_password==p.current_password:raise HTTPException(422,'Choose a different new password.')
  user.pass_hash=ph.hash(p.new_password)
  s.execute(delete(SessionToken).where(SessionToken.user_id==user.id))
  audit(s,user.id,'account.password_changed',user.id,{})
  s.commit()
  from fastapi.responses import JSONResponse
  response=JSONResponse({'ok':True})
  response.delete_cookie('ic_admin_session',path='/')
  return response

def authenticator_qr(uri):
 import qrcode
 image=qrcode.make(uri)
 output=io.BytesIO();image.save(output,format='PNG')
 return 'data:image/png;base64,'+base64.b64encode(output.getvalue()).decode('ascii')

@router.post('/login')
def login(p:Login,req:Request):
 with DB() as s:
  email=str(p.email).lower();ip_hash=hid('ip:'+str(req.client.host if req.client else 'unknown'))
  from datetime import timedelta
  from sqlalchemy import func
  since=utc()-timedelta(minutes=15)
  failures=s.scalar(select(func.count(LoginAttempt.id)).where(LoginAttempt.email==email,LoginAttempt.success==False,LoginAttempt.created_at>=since)) or 0
  ip_fails=s.scalar(select(func.count(LoginAttempt.id)).where(LoginAttempt.ip_hash==ip_hash,LoginAttempt.success==False,LoginAttempt.created_at>=since)) or 0
  if failures>=6 or ip_fails>=30:raise HTTPException(429,'Too many login attempts. Try again later.')
  user=s.scalar(select(User).where(User.email==email))
  valid=False
  if user and user.active:
   try:valid=ph.verify(user.pass_hash,p.password) and totp_valid(user.totp_secret,p.totp)
   except Exception:pass
  s.add(LoginAttempt(id=new_id(),email=email,ip_hash=ip_hash,success=valid));s.commit()
  if not valid:raise HTTPException(401,'Invalid credentials or authenticator code')
  raw=secrets.token_urlsafe(42);csrf=session_csrf(hid(raw))
  s.add(SessionToken(token_hash=hid(raw),csrf_hash=hid(csrf),user_id=user.id,expires_at=utc()+timedelta(hours=8)))
  audit(s,user.id,'auth.login','session',{'ip':req.client.host if req.client else ''})
  s.commit()
  from fastapi.responses import JSONResponse
  resp=JSONResponse({'ok':True,'csrf':csrf,'name':user.name,'email':user.email})
  resp.set_cookie('ic_admin_session',raw,secure=COOKIE_SECURE,httponly=True,samesite='lax',path='/',max_age=28800)
  return resp
@router.post('/logout')
def logout(req:Request):
 with DB() as s:
  cookie=req.cookies.get('ic_admin_session','');user,token=request_session(req,s)
  if token:
   from .core import require_csrf
   require_csrf(req,s,token)
   s.delete(token);s.commit()
  from fastapi.responses import JSONResponse
  resp=JSONResponse({'ok':True});resp.delete_cookie('ic_admin_session',path='/');return resp
@router.get('/me')
def me(req:Request):
 with DB() as s:
  u,t=request_session(req,s)
  if not u:raise HTTPException(401,'Please log in')
  roles=permission_roles(s,u.id)
  from .core import hid
  new_csrf=session_csrf(t.token_hash)
  if t.csrf_hash!=hid(new_csrf):t.csrf_hash=hid(new_csrf);s.commit()
  allowed=[k for k in CAPABILITIES if permitted(s,u.id,k)]
  scoped=[{'role':r.role,'scope_kind':r.scope_kind,'scope_id':r.scope_id} for r in roles if unexpired(r.expires_at)]
  definitions=role_choices(s)
  from .core import is_superadmin
  return {'is_superadmin':is_superadmin(s,u.id),'id':u.id,'name':u.name,'email':u.email,'csrf':new_csrf,'roles':scoped,'allowed_society':allowed,'capabilities':CAPABILITIES,'role_options':[r['key'] for r in definitions],'role_definitions':definitions,'removed_roles':[{'key':key,'label':key.replace('_',' ').title()} for key in sorted(removed_role_keys(s))]}
@router.get('/permissions/catalog')
def catalog(req:Request):
 with DB() as s:require(req,s,'permissions.manage');return {'capabilities':CAPABILITIES,'roles':role_choices(s)}
def validated_role_data(p:RoleDefinitionIn):
 label=' '.join(p.name.strip().split())
 key=re.sub(r'[^a-z0-9]+','_',label.lower()).strip('_')
 if not 3<=len(key)<=40 or key in DEFAULT_ROLES or not re.fullmatch(r'[a-z][a-z0-9_]*',key):
  raise HTTPException(400,'Choose a different role name (letters, numbers, spaces)')
 if len(p.permissions)!=len(set(p.permissions)) or any(k not in CAPABILITIES for k in p.permissions):
  raise HTTPException(400,'Role contains unknown or duplicate permissions')
 return key,label,sorted(p.permissions)

@router.get('/role-templates')
def role_templates(req:Request):
 with DB() as s:
  require(req,s,'permissions.manage')
  return {'roles':role_choices(s),'capabilities':CAPABILITIES}

@router.post('/role-templates')
def create_role_template(p:RoleDefinitionIn,req:Request):
 key,label,perms=validated_role_data(p)
 with DB() as s:
  actor=require(req,s,'permissions.manage')
  if s.get(RoleDefinition,key) or s.scalar(select(RoleDefinition).where(func.lower(RoleDefinition.label)==label.lower())):
   raise HTTPException(409,'A role with this name already exists')
  item=RoleDefinition(key=key,label=label,description=p.description.strip(),permissions_json=json.dumps(perms),created_by=actor.id)
  s.add(item);audit(s,actor.id,'role_template.created',key,{'label':label,'permissions':perms});s.commit()
  return {'key':key,'label':label,'permissions':perms}

@router.put('/role-templates/{key}')
def edit_role_template(key:str,p:RoleDefinitionIn,req:Request):
 derived,label,perms=validated_role_data(p)
 with DB() as s:
  actor=require(req,s,'permissions.manage');r=s.get(RoleDefinition,key)
  if not r:raise HTTPException(404,'Custom role not found or built-in role is read-only')
  if key!=derived:raise HTTPException(400,'Role name cannot change after creation; create a new role instead')
  old=role_permissions(s,key)
  r.label=label;r.description=p.description.strip();r.permissions_json=json.dumps(perms);r.updated_at=utc()
  affected=list(set(s.scalars(select(Role.user_id).where(Role.role==key)).all()))
  if affected:s.execute(delete(SessionToken).where(SessionToken.user_id.in_(affected)))
  audit(s,actor.id,'role_template.edited',key,{'before':sorted(old),'after':perms,'affected_staff':len(affected)})
  s.commit();return {'key':key,'label':label,'permissions':perms,'sessions_revoked':len(affected)}

@router.delete('/role-templates/{key}')
def remove_role_template(key:str,req:Request):
 with DB() as s:
  actor=require(req,s,'permissions.manage')
  lock_role_catalog(s)
  if key in DEFAULT_ROLES:
   require_superadmin_role(s,actor)
   if key=='superadmin':raise HTTPException(409,'The Super Admin system role cannot be removed')
   if s.scalar(select(Role.id).where(Role.role==key).limit(1)):raise HTTPException(409,'Role is assigned to staff. Reassign staff and remove every existing assignment before removing this role.')
   if key not in removed_role_keys(s):s.add(SiteContent(id=new_id(),kind='removed_role',slug=key,status='draft',draft_json='{}',updated_by=actor.id))
   audit(s,actor.id,'role_template.built_in_removed',key,{});s.commit();return {'ok':True}
  r=s.get(RoleDefinition,key)
  if not r:raise HTTPException(404,'Custom role not found or built-in role is read-only')
  if s.scalar(select(Role.id).where(Role.role==key).limit(1)):
   raise HTTPException(409,'Role is assigned to staff. Remove those assignments before deleting it.')
  s.delete(r);audit(s,actor.id,'role_template.deleted',key,{'label':r.label});s.commit()
  return {'ok':True}

@router.get('/people')
def people(req:Request):
 with DB() as s:
  from .models import PersonIdentity
  require(req,s,'people.manage');identities={i.account_id:i for i in s.scalars(select(PersonIdentity)).all() if i.account_id};users=s.scalars(select(User).order_by(User.created_at.desc())).all()
  return [{'id':u.id,'name':u.name,'email':u.email,'active':u.active,'username':identities[u.id].username if u.id in identities else '', 'profile_id':identities[u.id].profile_id if u.id in identities else '', 'roles':[{'id':r.id,'role':r.role,'scope_kind':r.scope_kind,'scope_id':r.scope_id,'expires_at':str(r.expires_at or '')} for r in s.scalars(select(Role).where(Role.user_id==u.id))],
   'overrides':[{'capability':x.capability,'state':x.state,'scope_kind':x.scope_kind,'scope_id':x.scope_id} for x in s.scalars(select(PermissionOverride).where(PermissionOverride.user_id==u.id))]} for u in users]
@router.post('/people')
def create_staff(p:StaffCreate,req:Request):
 with DB() as s:
  actor=require(req,s,'permissions.manage')
  lock_role_catalog(s)
  if p.role not in {r['key'] for r in role_choices(s)}:raise HTTPException(400,'Unrecognised or removed role')
  if s.scalar(select(User).where(User.email==str(p.email).lower())):raise HTTPException(409,'Staff email already exists')
  secret=totp_secret();u=User(id=new_id(),email=str(p.email).lower(),name=p.name.strip(),pass_hash=ph.hash(p.password),totp_secret=secret,active=True)
  s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role=p.role,scope_kind='society',scope_id='*'))
  audit(s,actor.id,'staff.create',u.id,{'email':u.email,'role':p.role});s.commit()
  return {'id':u.id,'totp_uri':totp_uri(u.email,secret),'totp_qr':authenticator_qr(totp_uri(u.email,secret)),'warning':'Save authenticator setup securely. It is displayed only once.'}
@router.post('/people/{uid}/active')
def set_active(uid:str,active:bool,req:Request):
 with DB() as s:
  actor=require(req,s,'permissions.manage');u=s.get(User,uid)
  if not u:raise HTTPException(404,'User not found')
  if not active and s.scalar(select(Role).where(Role.user_id==uid,Role.role=='superadmin',Role.scope_kind=='society')):
   others=s.scalars(select(Role).where(Role.role=='superadmin',Role.scope_kind=='society',Role.user_id!=uid)).all()
   if not any(s.get(User,r.user_id).active and unexpired(r.expires_at) for r in others):raise HTTPException(409,'Cannot suspend the last active Super Admin')
  u.active=active
  s.execute(delete(SessionToken).where(SessionToken.user_id==uid))
  audit(s,actor.id,'staff.active',uid,{'active':active});s.commit()
  return {'ok':True}
@router.post('/people/{uid}/roles')
def add_role(uid:str,p:RoleIn,req:Request):
 if p.scope_kind not in ('society','division','event'):raise HTTPException(400,'Invalid scope')
 with DB() as s:
  actor=require(req,s,'permissions.manage')
  lock_role_catalog(s)
  if p.role not in {r['key'] for r in role_choices(s)}:raise HTTPException(400,'Unrecognised or removed role')
  u=s.get(User,uid)
  if not u:raise HTTPException(404,'User not found')
  expiry=None
  if p.expires_at:
   from datetime import datetime
   try:expiry=datetime.fromisoformat(p.expires_at.replace('Z','+00:00'))
   except ValueError:raise HTTPException(400,'Invalid expiration date')
  r=Role(id=new_id(),user_id=uid,role=p.role,scope_kind=p.scope_kind,scope_id=p.scope_id if p.scope_kind!='society' else '*',expires_at=expiry)
  s.add(r);s.execute(delete(SessionToken).where(SessionToken.user_id==uid));audit(s,actor.id,'role.granted',uid,{'role':p.model_dump()});s.commit()
  return {'id':r.id}
@router.delete('/people/{uid}/roles/{rid}')
def delete_role(uid:str,rid:str,req:Request):
 with DB() as s:
  actor=require(req,s,'permissions.manage');role=s.get(Role,rid)
  if not role or role.user_id!=uid:raise HTTPException(404,'Role not found')
  if role.role=='superadmin' and role.scope_kind=='society':
   others=s.scalars(select(Role).where(Role.role=='superadmin',Role.scope_kind=='society',Role.id!=rid)).all()
   if not any(s.get(User,r.user_id).active and unexpired(r.expires_at) for r in others):raise HTTPException(409,'Cannot revoke the last active Super Admin role')
  s.delete(role);s.execute(delete(SessionToken).where(SessionToken.user_id==uid));audit(s,actor.id,'role.revoked',uid,{'role':role.role});s.commit();return {'ok':True}
@router.put('/people/{uid}/permissions')
def override(uid:str,p:OverrideIn,req:Request):
 if p.capability not in CAPABILITIES or p.state not in ('allow','deny','inherit') or p.scope_kind not in ('society','division','event'):raise HTTPException(400,'Invalid permission')
 with DB() as s:
  actor=require(req,s,'permissions.manage')
  if not s.get(User,uid):raise HTTPException(404,'User not found')
  scope=p.scope_id if p.scope_kind!='society' else '*'
  previous=s.scalar(select(PermissionOverride).where(PermissionOverride.user_id==uid,PermissionOverride.capability==p.capability,PermissionOverride.scope_kind==p.scope_kind,PermissionOverride.scope_id==scope))
  old=previous.state if previous else 'inherit'
  if p.state=='inherit':
   if previous:s.delete(previous)
  else:
   if not previous:
    previous=PermissionOverride(id=new_id(),user_id=uid,capability=p.capability,state=p.state,scope_kind=p.scope_kind,scope_id=scope);s.add(previous)
   previous.state=p.state
  s.execute(delete(SessionToken).where(SessionToken.user_id==uid))
  audit(s,actor.id,'permission.changed',uid,{'capability':p.capability,'scope':p.scope_kind+':'+scope,'before':old,'after':p.state});s.commit()
  return {'ok':True,'effective_state':p.state,'sessions_revoked':True}

def event_access(req,s,e:Event,cap:str):
 u,t=request_session(req,s)
 if not u:raise HTTPException(401,'Login required')
 from .core import require_csrf
 require_csrf(req,s,t)
 if not (permitted(s,u.id,cap) or permitted(s,u.id,cap,'division',e.division) or permitted(s,u.id,cap,'event',e.slug)):
  raise HTTPException(403,'No permission for this event')
 return u

def validate_limits(s,e,d):
 if d.get('capacity',e.capacity)<count_seats(s,e.id):raise HTTPException(409,'Event capacity cannot be below confirmed attendees and active payment reservations')
 for item in d.get('ticket_quotas',[]):
  ticket=s.get(TicketCategory,item['id'])
  if not ticket or ticket.event_id!=e.id:raise HTTPException(409,'Ticket categories changed. Reopen the event editor')
  if item['capacity']<count_seats(s,e.id,ticket.id):raise HTTPException(409,'Ticket quota cannot be below confirmed attendees and active payment reservations')

def apply_limits(s,e,d):
 validate_limits(s,e,d)
 for item in d.get('ticket_quotas',[]):s.get(TicketCategory,item['id']).capacity=item['capacity']

def event_payload(p:EventIn):
 from datetime import datetime
 if p.visibility not in ('public','unlisted','private'):raise HTTPException(400,'Invalid visibility')
 if p.eligibility not in ('all','york','invite'):raise HTTPException(400,'Invalid eligibility')
 if len(p.agenda)>30 or len(p.faqs)>30 or len(p.tickets)>20:raise HTTPException(400,'Too many event fields')
 if (p.hosts is not None and len(p.hosts)>100) or (p.speakers is not None and len(p.speakers)>100):raise HTTPException(400,'Maximum 100 hosts or speakers per event')
 try:
  starts=datetime.fromisoformat(p.start.replace('Z','+00:00'))
  if p.end and datetime.fromisoformat(p.end.replace('Z','+00:00'))<=starts:raise ValueError('End precedes start')
 except Exception:raise HTTPException(400,'Use a valid start date and a later end date')
 for t in p.tickets:
  try:
   assert t.get('name') and len(str(t['name']))<=100
   assert 0<=float(t.get('price',0))<=1000000
   assert 1<=int(t.get('capacity',0))<=100000
   assert t.get('payment_method','manual') in ('manual','gateway')
  except (AssertionError,ValueError,TypeError):raise HTTPException(400,'Invalid ticket category, price, quota or payment method')
 d=p.model_dump()
 try:
  from .richtext import story_plaintext
  d['long']=clean_story(d.get('long',''));d['description']=story_plaintext(d.get('description',''))
 except ValueError as exc:raise HTTPException(400,str(exc))
 return d
def populate(e:Event,d:dict):
 for attr in ('title','slug','category','start','end','duration','location','venue','mode','capacity','visibility','eligibility','invitation_required','description','long','speaker','question','art','glyph','division'):
  if attr in d:setattr(e,attr,d[attr])
 if 'speakerRole' in d:e.speaker_role=d['speakerRole']
 if 'agenda' in d:e.agenda_json=json.dumps(d['agenda'])
 if 'faqs' in d:e.faqs_json=json.dumps(d['faqs'])

def admin_event_data(s,e):
 d=as_public_event(s,e)
 d.update({'status':e.status,'division':e.division,'version':e.version,'pending_revision':bool(e.pending_json),'created_by':e.created_by,'registrations_count':s.scalar(select(func.count(Registration.reference)).where(Registration.event_id==e.id))})
 return d
@router.get('/events')
def list_admin_events(req:Request,include_removed:bool=False):
 with DB() as s:
  u,t=request_session(req,s)
  if not u:raise HTTPException(401,'Login required')
  es=s.scalars(select(Event).order_by(Event.created_at.desc())).all()
  result=[]
  for e in es:
   allowed={c:any(permitted(s,u.id,c,k,v) for k,v in [('society','*'),('division',e.division),('event',e.slug)]) for c in ('events.edit','events.publish','events.archive','events.delete','registrations.view','registrations.export','registrations.manage','checkin.access','certificates.draft','certificates.issue','finance.view','invitations.manage')}
   # Removed events are visible only when explicitly requested by a member allowed to restore them.
   if e.status=='deleted' and (not include_removed or not allowed['events.delete']):continue
   if any(allowed.values()):
    item=admin_event_data(s,e)
    item['allowed_actions']=allowed
    if e.pending_json and (allowed['events.edit'] or allowed['events.publish']):item['pending_data']=json.loads(e.pending_json)
    result.append(item)
  return result
@router.post('/events')
def create_event(p:EventIn,req:Request):
 d=event_payload(p)
 with DB() as s:
  actor=require(req,s,'events.create','division',p.division)
  if s.scalar(select(Event).where(Event.slug==p.slug)):raise HTTPException(409,'Event slug already exists')
  e=Event(id=new_id(),slug=p.slug,title=p.title,category=p.category,start=p.start,capacity=p.capacity,created_by=actor.id)
  populate(e,d);s.add(e);s.flush()
  s.add(EventPeopleMigration(event_id=e.id))
  from .event_people import sync_people
  sync_people(s,e,d,actor.id)
  if p.speakers is None and p.speaker.strip():
   # Backward compatibility for older integrations that still submit the legacy field.
   s.add(EventPerson(id=new_id(),event_id=e.id,kind='speaker',position=0,name=p.speaker.strip(),designation=p.speakerRole.strip(),organisation=''))
  for t in p.tickets or [{'name':'General admission','price':0,'capacity':p.capacity}]:
   try:price=int(round(float(t.get('price',0))*100));capacity=int(t.get('capacity',p.capacity))
   except (ValueError,TypeError):raise HTTPException(400,'Invalid ticket price or capacity')
   if price<0 or capacity<1:raise HTTPException(400,'Invalid ticket price or capacity')
   s.add(TicketCategory(id=new_id(),event_id=e.id,name=str(t['name'])[:100],price=price,capacity=capacity,description=str(t.get('description',''))[:240],payment_method=t.get('payment_method','manual') if t.get('payment_method','manual') in ('manual','gateway') else 'manual'))
  audit(s,actor.id,'event.created',e.slug);s.commit()
  return admin_event_data(s,e)
@router.put('/events/{slug}')
def edit_event(slug:str,p:EventIn,req:Request):
 d=event_payload(p)
 if slug!=p.slug:raise HTTPException(400,'Changing the event URL is not supported')
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'events.edit')
  if e.status=='deleted':raise HTTPException(409,'Restore this event before editing')
  lock_event(s,e.id)
  if s.scalar(select(func.count(Registration.reference)).where(Registration.event_id==e.id)) and p.tickets:
   existing=categories(s,e)
   key=lambda name,price,method:(name,price,method)
   before={key(t.name,t.price,t.payment_method):t for t in existing}
   incoming=[(key(str(t['name'])[:100],int(round(float(t.get('price',0))*100)),t.get('payment_method','manual')),int(t.get('capacity',e.capacity))) for t in p.tickets]
   if len(before)!=len(existing) or len(incoming)!=len(existing) or {k for k,_ in incoming}!=set(before):raise HTTPException(409,'After registration starts, keep ticket category names, prices and payment methods unchanged. Quotas can still be edited.')
   d['ticket_quotas']=[{'id':before[k].id,'capacity':capacity} for k,capacity in incoming if before[k].capacity!=capacity]
   p.tickets=[]
  validate_limits(s,e,d)
  major=['start','end','venue','location','capacity','visibility','eligibility','invitation_required']
  def changed(k):
   before,after=getattr(e,k),d[k]
   if k in ('start','end') and before and after:
    try:return datetime.fromisoformat(before.replace('Z','+00:00'))!=datetime.fromisoformat(after.replace('Z','+00:00'))
    except ValueError:pass
   return before!=after
  major_change=e.status=='published' and (any(changed(k) for k in major) or bool(d.get('ticket_quotas')))
  if major_change:
   e.pending_json=json.dumps(d);audit(s,actor.id,'event.revision_requested',e.slug,{'version':e.version})
  else:
   apply_limits(s,e,d);populate(e,d);e.version+=1
   from .event_people import sync_people
   sync_people(s,e,d,actor.id)
   if p.tickets:
    for t in categories(s,e):s.delete(t)
    s.flush()
    for t in p.tickets:
     s.add(TicketCategory(id=new_id(),event_id=e.id,name=str(t['name'])[:100],price=int(round(float(t.get('price',0))*100)),capacity=int(t.get('capacity',e.capacity)),description=str(t.get('description',''))[:240],payment_method=t.get('payment_method','manual')))
   audit(s,actor.id,'event.edited',e.slug,{'version':e.version})
  s.commit();return admin_event_data(s,e)
@router.post('/events/{slug}/submit')
def submit(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'events.edit')
  if e.status=='deleted':raise HTTPException(409,'Restore this event before submitting')
  if e.status=='published':raise HTTPException(409,'Already published; submit a revision instead')
  e.status='submitted';audit(s,actor.id,'event.submitted',slug);s.commit();return {'ok':True}
@router.post('/events/{slug}/publish')
def publish(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'events.publish')
  if e.status=='deleted':raise HTTPException(409,'Restore the removed event before publishing it')
  if e.pending_json:
   lock_event(s,e.id);d=json.loads(e.pending_json);apply_limits(s,e,d);populate(e,d);e.pending_json='';e.version+=1
   from .event_people import sync_people
   sync_people(s,e,d,actor.id)
  e.status='published';e.published_at=utc()
  audit(s,actor.id,'event.published',slug,{'version':e.version});s.commit();return admin_event_data(s,e)
@router.post('/events/{slug}/archive')
def archive(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'events.archive')
  e.status='archived';audit(s,actor.id,'event.archived',slug);s.commit();return {'ok':True}

@router.post('/events/{slug}/delete')
def remove_event(slug:str,req:Request):
 """Recoverable removal retains tickets, finance, attendance and audit history."""
 with DB() as s:
  e=event_or_404(s,slug,False)
  actor=event_access(req,s,e,'events.delete')
  if e.status=='deleted':return {'ok':True,'status':'deleted','already_removed':True}
  previous_status=e.status
  count=int(s.scalar(select(func.count(Registration.reference)).where(Registration.event_id==e.id)) or 0)
  e.status='deleted'
  e.pending_json=''  # pending revisions must not be silently applied on restore
  audit(s,actor.id,'event.removed',slug,{'previous_status':previous_status,'registrations_retained':count})
  s.commit()
  return {'ok':True,'status':'deleted','registrations_retained':count,'message':'Event removed from listings and active management. Registration and audit records remain.'}

@router.post('/events/{slug}/restore')
def restore_event(slug:str,req:Request):
 """Restore removed event to draft; re-publishing needs leadership approval."""
 with DB() as s:
  e=event_or_404(s,slug,False)
  actor=event_access(req,s,e,'events.delete')
  if e.status!='deleted':raise HTTPException(409,'Only removed events can be restored')
  e.status='draft'
  audit(s,actor.id,'event.restored',slug,{'restored_to':'draft'})
  s.commit()
  return {'ok':True,'status':'draft','message':'Event restored as a draft. Approval is required to publish again.'}

@router.get('/events/{slug}/registrations')
def attendees(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'registrations.view')
  from .registration_records import allowed,records
  detailed=any(allowed(s,actor,e,cap) for cap in ('registrations.manage','finance.view','registrations.export'))
  return records(s,e,detailed)
@router.get('/events/{slug}/roster')
def checkin_roster(slug:str,req:Request):
 """Check-in staff receive only attendance-essential fields, never email or phone."""
 with DB() as s:
  event=event_or_404(s,slug,False)
  event_access(req,s,event,'checkin.access')
  tickets={t.id:t.name for t in categories(s,event)}
  rows=s.scalars(select(Registration).where(Registration.event_id==event.id,
       Registration.status.in_(['confirmed','checked_in'])).order_by(Registration.name)).all()
  return {'event':event.slug,'name':event.title,
          'counts':{'confirmed':sum(r.status=='confirmed' for r in rows),'checked_in':sum(r.status=='checked_in' for r in rows)},
          'entries':[{'reference':r.reference,'name':r.name,'status':r.status,
                      'ticket':tickets.get(r.ticket_id,'Ticket'),
                      'checked_in_at':r.checked_in_at.isoformat() if r.checked_in_at else None} for r in rows]}

@router.get('/events/{slug}/invitations')
def invitation_list(slug:str,req:Request):
 """Delivery history visible only to staff permitted to invite for this event."""
 with DB() as s:
  e=event_or_404(s,slug,False)
  event_access(req,s,e,'invitations.manage')
  invites=s.scalars(select(Invitation).where(Invitation.event_id==e.id).order_by(Invitation.expires_at.desc())).all()
  result=[]
  for inv in invites:
   item=s.scalar(select(Notification).where(Notification.dedupe_key=='invite:'+inv.id))
   result.append({'id':inv.id,'email':inv.email,'expires_at':inv.expires_at.isoformat(),
                  'redeemed':bool(inv.redeemed_by),'delivery':item.status if item else 'unknown',
                  'last_error':'Email delivery pending; check the email worker.' if item and item.status=='failed' else ''})
  return result

@router.post('/events/{slug}/invitations')
def invite(slug:str,p:InvitationIn,req:Request):
 """Compose a personal, email-bound invitation and attempt immediate SMTP delivery.

 A retryable notification is retained if the SMTP provider is temporarily unavailable.
 The registration link includes the invitation only in the hash fragment, and the
 ticket still requires verification of the SAME email address.
 """
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'invitations.manage')
  if e.status!='published':raise HTTPException(409,'Publish this event before inviting guests')
  if p.host_type=='faculty' and not p.faculty_authorized:
   raise HTTPException(400,'Confirm you are authorised to send an invitation on behalf of this faculty member')
  sender=(p.host_name or '').strip()
  if p.host_type=='faculty' and len(sender)<3:raise HTTPException(400,'Enter the faculty member’s name')
  if not sender:sender='The Innovation Circuit Team'
  guest=(p.guest_name or '').strip()
  if guest and len(guest)<2:raise HTTPException(400,'Guest name must contain at least two characters')
  code=secrets.token_urlsafe(24)
  email=str(p.email).lower()
  expires=utc()+timedelta(hours=p.hours)
  inv=Invitation(id=new_id(),event_id=e.id,email=email,code_hash=hid(code),expires_at=expires,redeemed_by='')
  url=f'{PUB}/events#/register/{quote(e.slug,safe="")}?invite={quote(code,safe="")}&email={quote(email,safe="")}'
  try:
   event_at=datetime.fromisoformat(e.start.replace('Z','+00:00'))
   if event_at.tzinfo is None:event_at=event_at.replace(tzinfo=ZoneInfo('Asia/Kolkata'))
   when=event_at.astimezone(ZoneInfo('Asia/Kolkata')).strftime('%A, %d %B %Y at %I:%M %p IST')
  except (ValueError,TypeError):when=e.start or 'Details shared by the organisers'
  salutation='Dear '+(guest if guest else 'Guest')+','
  opening=(p.personal_message or '').strip() or ('Join us for a relaxed conversation with the founders of DomAIyn Labs — part founder story, part open brainstorming, and a chance to share questions and ideas together.' if 'domaiyn' in e.title.lower() else 'We are bringing curious minds together for an open conversation, fresh perspectives, and ideas worth exploring. We would love for you to be part of it.')
  extra=(p.important_info or '').strip()
  details='\n'.join([
    'Event: '+e.title,
    'Date and time: '+when,
    'Venue: '+('Online — joining details will be shared' if e.mode=='Online' and not e.venue else e.venue or e.location or 'See event page'),
    'Format: '+(e.mode or 'In person'),
    *(['Speaker / host: '+e.speaker] if e.speaker else [])])
  signoff='\n'.join([sender,*( [p.host_title.strip()] if p.host_title.strip() else []),'The Innovation Circuit · University of York, Mumbai'])
  body=(f'{salutation}\n\n'
       f'{opening}\n\n'
       f'SPECIAL INVITATION FROM {sender}\n\n'
       f'YOUR EVENT DETAILS\n{details}\n\n'
       +(f'IMPORTANT INFORMATION\n{extra}\n\n' if extra else '')
       +f'YOUR PRIVATE REGISTRATION LINK\n{url}\n\n'
       +f'This invitation is reserved for {email}. Your email address must be verified when registering.\n'
       +f'Invitation expires: {expires.strftime("%d %B %Y at %H:%M UTC")}.\n'
       +'Please do not forward this invitation; it only works with the invited email address.\n\n'
       +'Warm regards,\n'+signoff+'\n')
  subject=f'A special invitation: {e.title} | Innovation Circuit'
  s.add(inv)
  job=enqueue(s,email,subject,body)
  job.dedupe_key='invite:'+inv.id
  # Reserve the outbox job while SMTP is attempted to avoid a race with the worker.
  job.status='sending';job.attempts=1;job.next_retry_at=utc()+timedelta(minutes=15)
  audit(s,actor.id,'invitation.created',slug,{'email':email,'guest_name':guest,'host_type':p.host_type,
          'sender':sender,'faculty_authorized':p.faculty_authorized,'expires_at':expires.isoformat()})
  s.commit()
  job_id=job.id
 try:
  email_send(email,subject,body)
  delivered=True
 except Exception:
  delivered=False
 with DB() as s:
  job=s.get(Notification,job_id)
  if job:
   job.status='sent' if delivered else 'failed'
   if delivered:job.sent_at=utc();job.last_error=''
   else:job.next_retry_at=utc()+timedelta(minutes=1);job.last_error='SMTP delivery failed; queued for retry'
   audit(s,actor.id,'invitation.sent' if delivered else 'invitation.delivery_failed',slug,{'email':email})
   s.commit()
 return {'ok':True,'email':email,'invitation_code':code,'registration_link':url,
         'delivery':'sent' if delivered else 'queued_retry',
         'message':'Invitation sent to '+email if delivered else 'Invitation was saved, but email delivery failed. Check Resend/SMTP and run worker.sh to retry.',
         'warning':'The configured PUBLIC_BASE_URL is local; guests outside your local network cannot open this registration link.' if PUB.startswith(('http://127.0.0.1','http://localhost','http://192.168.')) else None}

def attend(s,e,r,actor,op_id):
 if r.event_id!=e.id:return 'wrong_event'
 if r.status not in ('confirmed','checked_in'):return 'not_confirmed'
 if r.checked_in_at:return 'already_checked_in'
 r.checked_in_at=utc();r.status='checked_in';audit(s,actor.id,'attendance.checked_in',r.reference,{'event':e.slug,'operation':op_id})
 return 'checked_in'
@router.post('/events/{slug}/checkin')
def checkin(slug:str,p:CheckIn,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'checkin.access')
  if p.op_id:
   previous=s.get(AttendanceSync,p.op_id)
   if previous:return {'result':previous.result,'operation':p.op_id,'duplicate_operation':True}
  if e.status in ('deleted','archived'):raise HTTPException(409,'This event is no longer accepting check-ins')
  code=p.token.strip()
  if not code:raise HTTPException(400,'Enter a QR credential or registration reference')
  if re.fullmatch(r'IC-[A-Fa-f0-9]{12}',code,re.IGNORECASE):
   r=s.get(Registration,code.upper())
   if not r:raise HTTPException(404,'Registration ID not found. Check the IC- reference in the attendee email.')
   method='manual_reference'
  else:
   r=ticket_from_token(s,code)
   method='signed_qr'
  result=attend(s,e,r,actor,p.op_id)
  if p.op_id:s.add(AttendanceSync(op_id=p.op_id,event_id=e.id,user_id=actor.id,reference=r.reference,result=result))
  s.commit();return {'result':result,'reference':r.reference,'name':r.name,'method':method}
@router.get('/events/{slug}/offline-roster')
def offline_roster(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'checkin.offline')
  if e.status in ('deleted','archived'):raise HTTPException(409,'This event no longer accepts check-ins')
  rs=s.scalars(select(Registration).where(Registration.event_id==e.id,Registration.status=='confirmed')).all()
  from hashlib import sha256
  result={'event_slug':slug,'expires_at':(utc()+timedelta(hours=4)).isoformat(),'entries':[{'digest':sha256(('IC-EVENT-TICKET:'+qr_token(r,e,s)).encode()).hexdigest(),'reference':r.reference,'name':r.name} for r in rs], 'note':'Offline scans are provisional until the server accepts them. Never store these rosters indefinitely.'}
  s.commit();return result
@router.post('/events/{slug}/sync-checkin')
def sync_checkins(slug:str,p:SyncIn,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'checkin.offline');out=[]
  if e.status in ('deleted','archived'):raise HTTPException(409,'This event is no longer accepting check-ins')
  for op in p.operations:
   if not op.op_id or not re.fullmatch(r'[a-zA-Z0-9-]{8,40}',op.op_id):
    out.append({'op_id':op.op_id,'result':'invalid_op_id'});continue
   existing=s.get(AttendanceSync,op.op_id)
   if existing:out.append({'op_id':op.op_id,'result':existing.result});continue
   try:
    code=op.token.strip()
    if re.fullmatch(r'IC-[A-Fa-f0-9]{12}',code,re.IGNORECASE):
     r=s.get(Registration,code.upper())
     if not r:raise HTTPException(404,'Invalid registration reference')
    else:r=ticket_from_token(s,code)
    result=attend(s,e,r,actor,op.op_id)
    s.add(AttendanceSync(op_id=op.op_id,event_id=e.id,user_id=actor.id,reference=r.reference,result=result))
   except HTTPException:result='invalid_ticket'
   out.append({'op_id':op.op_id,'result':result})
  s.commit();return {'results':out}
@router.get('/events/{slug}/stats')
def stats(slug:str,req:Request):
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'registrations.view')
  rs=s.scalars(select(Registration).where(Registration.event_id==e.id)).all()
  by={}
  for r in rs:by[r.status]=by.get(r.status,0)+1
  return {'event':e.title,'capacity':e.capacity,'total':len(rs),'by_status':by,'checked_in':sum(bool(r.checked_in_at) for r in rs)}
@router.get('/audit')
def read_audit(req:Request):
 with DB() as s:
  require(req,s,'audit.view');rows=s.scalars(select(Audit).order_by(Audit.created_at.desc()).limit(150)).all()
  return [{'action':x.action,'actor_id':x.actor_id,'entity':x.entity,'detail':x.detail,'at':x.created_at.isoformat()} for x in rows]
@router.get('/notifications')
def notifications(req:Request):
 with DB() as s:
  require(req,s,'audit.view');rows=s.scalars(select(Notification).order_by(Notification.created_at.desc()).limit(100)).all()
  return [{'id':n.id,'to':n.recipient,'subject':n.subject,'status':n.status,'attempts':n.attempts,'last_error':n.last_error} for n in rows]


def lock_role_catalog(s):
 # Serialise role assignment and removal across PostgreSQL workers.
 if s.bind.dialect.name=='postgresql':s.execute(text('SELECT pg_advisory_xact_lock(761309812)'))
 s.info.pop('removed_role_keys',None)

def require_superadmin_role(s,actor):
 if not any(r.role=='superadmin' and r.scope_kind=='society' and unexpired(r.expires_at) for r in s.scalars(select(Role).where(Role.user_id==actor.id)).all()):raise HTTPException(403,'Only Super Admin can remove or restore built-in roles')

@router.post('/role-templates/{key}/restore')
def restore_builtin_role(key:str,req:Request):
 with DB() as s:
  actor=require(req,s,'permissions.manage');require_superadmin_role(s,actor);lock_role_catalog(s)
  if key not in DEFAULT_ROLES:raise HTTPException(404,'Built-in role not found')
  row=s.scalar(select(SiteContent).where(SiteContent.kind=='removed_role',SiteContent.slug==key))
  if row:s.delete(row)
  audit(s,actor.id,'role_template.built_in_restored',key,{});s.commit();return {'ok':True}
