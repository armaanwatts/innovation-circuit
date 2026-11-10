"""Private, partial event-form progress; never exposed through public CMS feeds."""
import json
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select
from .core import DB,new_id
from .models import SiteContent,utc
from .community import actor
router=APIRouter()
FIELDS={'title','slug','category','division','start','end','duration','mode','location','venue','visibility','eligibility','capacity','invitation_required','description','long','speaker','speakerRole','agenda','faqs','question','tickets'}
class Progress(BaseModel):data:dict=Field(default_factory=dict,max_length=40)
@router.get('/api/admin/form-drafts/event')
def read(req:Request):
 with DB() as s:
  u=actor(req,s);r=s.scalar(select(SiteContent).where(SiteContent.kind=='form_draft',SiteContent.slug==u.id+'-event'))
  return {'data':json.loads(r.draft_json) if r else {},'saved_at':r.updated_at.isoformat() if r else None}
@router.put('/api/admin/form-drafts/event')
def save(p:Progress,req:Request):
 if any(k not in FIELDS or not isinstance(v,str) or len(v)>30000 for k,v in p.data.items()) or len(json.dumps(p.data))>65000:raise HTTPException(422,'Invalid event draft fields')
 with DB() as s:
  u=actor(req,s);r=s.scalar(select(SiteContent).where(SiteContent.kind=='form_draft',SiteContent.slug==u.id+'-event'))
  if not r:r=SiteContent(id=new_id(),kind='form_draft',slug=u.id+'-event',updated_by=u.id,status='draft');s.add(r)
  r.draft_json=json.dumps(p.data);r.updated_at=utc();s.commit();return {'ok':True,'saved_at':r.updated_at.isoformat()}
@router.delete('/api/admin/form-drafts/event')
def clear(req:Request):
 with DB() as s:
  u=actor(req,s);r=s.scalar(select(SiteContent).where(SiteContent.kind=='form_draft',SiteContent.slug==u.id+'-event'))
  if r:s.delete(r);s.commit()
 return {'ok':True}
