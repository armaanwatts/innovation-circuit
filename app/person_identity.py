"""Unique handles and stable profile references, separate from authorization."""
import json,re
from fastapi import HTTPException
from sqlalchemy import select
from .models import PersonIdentity,SiteContent,User

def normalize(value):
 if not isinstance(value,str):raise HTTPException(422,'Username must be text')
 value=value.strip().removeprefix('@').lower()
 if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',value) or not 2<=len(value)<=150:
  raise HTTPException(422,'Use 2–150 lowercase letters, numbers and single hyphens for the username')
 return value

def identity(s,row,data,can_assign):
 current=s.get(PersonIdentity,row.id)
 username=normalize(data.get('username') or (current.username if current else row.slug))
 account=data.get('account_id',current.account_id if current else None) or None
 if not can_assign and ((current and username!=current.username) or account!=(current.account_id if current else None)):
  raise HTTPException(403,'Only a website manager can change usernames or linked accounts')
 duplicate=s.scalar(select(PersonIdentity).where(PersonIdentity.username==username,PersonIdentity.profile_id!=row.id))
 # Page addresses are reserved too, so imported and older profiles keep deterministic handles.
 reserved=s.scalar(select(SiteContent.id).where(SiteContent.kind=='person',SiteContent.slug==username,SiteContent.id!=row.id))
 if duplicate or reserved:raise HTTPException(409,'That username already belongs to another profile')
 if account:
  if not isinstance(account,str) or not s.get(User,account):raise HTTPException(422,'Linked account not found')
  if s.scalar(select(PersonIdentity).where(PersonIdentity.account_id==account,PersonIdentity.profile_id!=row.id)):
   raise HTTPException(409,'That account is already connected to another profile')
 if not current:current=PersonIdentity(profile_id=row.id,username=username,account_id=account);s.add(current)
 else:current.username=username;current.account_id=account
 data['username']=username
 data.pop('account_id',None)
 return current

def migrate_identities():
 from .core import DB
 with DB() as s:
  for row in s.scalars(select(SiteContent).where(SiteContent.kind=='person')).all():
   if not s.get(PersonIdentity,row.id):s.add(PersonIdentity(profile_id=row.id,username=row.slug))
  s.commit()

def selectable(s,u,row):
 from .community import allowed
 d=json.loads(row.published_json or '{}')
 return (row.status=='published' and d.get('consent') and d.get('visible',True)) or allowed(s,u,row) or allowed(s,u,row,True)

def directory(s,u):
 from .community import manager,allowed
 assign=manager(s,u);result=[]
 for row in s.scalars(select(SiteContent).where(SiteContent.kind=='person')).all():
  if not selectable(s,u,row):continue
  ident=s.get(PersonIdentity,row.id)
  d=json.loads((row.draft_json if assign or allowed(s,u,row) else row.published_json) or '{}')
  result.append({'id':row.id,'slug':row.slug,'username':ident.username if ident else row.slug,'name':d.get('name',''),'position':d.get('position',''),'published':row.status=='published' and bool(json.loads(row.published_json or '{}').get('consent'))})
 return sorted(result,key=lambda p:(p['name'].lower(),p['username']))

def team_ids(s,u,values):
 if not isinstance(values,list) or len(values)>100 or any(not isinstance(v,str) for v in values):raise HTTPException(422,'Invalid project team')
 result=[]
 for value in values:
  if value.startswith('@'):
   ident=s.scalar(select(PersonIdentity).where(PersonIdentity.username==normalize(value)))
   row=s.get(SiteContent,ident.profile_id) if ident else s.scalar(select(SiteContent).where(SiteContent.kind=='person',SiteContent.slug==normalize(value)))
  else:
   row=s.get(SiteContent,value)
   if not row:row=s.scalar(select(SiteContent).where(SiteContent.kind=='person',SiteContent.slug==value))
  if not row or row.kind!='person' or not selectable(s,u,row):raise HTTPException(422,'Select an available person from the @username suggestions')
  if row.id not in result:result.append(row.id)
 return result

def validate_placement_link(s,kind,data):
 if kind not in ('leadership','faculty') or not data.get('profile_id'):return
 row=s.get(SiteContent,data['profile_id'])
 if not row or row.kind!='person':raise HTTPException(422,'Choose an existing person from the @username suggestions')
