"""Shared review inbox without changing published content while drafts are reviewed."""
import json
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select
from .core import DB,audit
from .models import SiteContent,utc
from .community import actor,allowed,manager
from .cms import record,KINDS
router=APIRouter()
CONTENT=set(KINDS)|{'person','gallery','video','story_submission'}
def access(s,u,r,publish=False):
 if r.kind in ('person','project','gallery'):return allowed(s,u,r,publish)
 from .core import permitted
 return permitted(s,u.id,'content.publish' if publish else 'content.manage') or r.kind=='video' and permitted(s,u.id,'videos.publish' if publish else 'videos.manage')
def find(s,id):
 r=s.get(SiteContent,id)
 if not r or r.kind not in CONTENT:raise HTTPException(404,'Content not found')
 return r
@router.get('/api/admin/review')
def inbox(req:Request):
 with DB() as s:
  u=actor(req,s);result=[]
  for r in s.scalars(select(SiteContent).where(SiteContent.kind.in_(CONTENT))).all():
   d=json.loads(r.draft_json or '{}')
   if d.get('review_state')=='review' and access(s,u,r,True):result.append(record(r))
  return result
@router.post('/api/admin/review/{id}/submit')
def submit(id:str,req:Request):
 with DB() as s:
  u=actor(req,s);r=find(s,id)
  if not access(s,u,r):raise HTTPException(403,'Editing permission required')
  d=json.loads(r.draft_json);d['review_state']='review';d['review_note']='';r.draft_json=json.dumps(d);r.updated_at=utc();audit(s,u.id,'content.submitted',id,{'kind':r.kind});s.commit();return record(r)
class ReviewNote(BaseModel):note:str=Field(min_length=1,max_length=1000)
@router.post('/api/admin/review/{id}/return')
def return_draft(id:str,p:ReviewNote,req:Request):
 with DB() as s:
  u=actor(req,s);r=find(s,id)
  if not access(s,u,r,True):raise HTTPException(403,'Publishing permission required')
  d=json.loads(r.draft_json);d['review_state']='changes_requested';d['review_note']=p.note;r.draft_json=json.dumps(d);r.updated_at=utc();audit(s,u.id,'content.changes_requested',id,{});s.commit();return record(r)
