"""Private, scoped event expense ledger. Existing payment settlement stays separate."""
import csv,io,json,uuid,re
from datetime import date
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter,Request,HTTPException,UploadFile,File
from fastapi.responses import Response,FileResponse
from pydantic import BaseModel,Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from . import storage
from PIL import Image,ImageOps,UnidentifiedImageError
from .core import ROOT,DB,new_id,utc,aware,audit,permitted,require
from .models import SiteContent,Registration,TicketCategory,Event
from .public import event_or_404
from .admin import event_access
router=APIRouter(prefix='/api/admin',tags=['event expenses'])
CATEGORIES=['Venue','Food & refreshments','Travel','Equipment','Printing & marketing','Speaker & guests','Prizes','Subscriptions & software','Administration','Society supplies','Other']
class ExpenseIn(BaseModel):
 title:str=Field(min_length=2,max_length=180)
 category:Literal['Venue','Food & refreshments','Travel','Equipment','Printing & marketing','Speaker & guests','Prizes','Subscriptions & software','Administration','Society supplies','Other']='Other'
 amount:Decimal=Field(gt=0,le=100000000,max_digits=11,decimal_places=2)
 incurred_on:date
 status:Literal['pending','paid']='paid'
 vendor:str=Field(default='',max_length=180)
 paid_by:str=Field(default='',max_length=150)
 payment_method:Literal['Cash','UPI','Bank transfer','Card','Other']='UPI'
 reference:str=Field(default='',max_length=180)
 notes:str=Field(default='',max_length=2000)
 request_id:uuid.UUID|None=None
class BudgetIn(BaseModel):
 amount:Decimal=Field(ge=0,le=100000000,max_digits=11,decimal_places=2)

def expense_scope(s,slug):
 if slug is None:
  from types import SimpleNamespace
  return SimpleNamespace(id=None,slug=None,title='General society expenses',division=None)
 return event_or_404(s,slug,False)

def expense_access(req,s,e,cap):
 return require(req,s,cap) if e.id is None else event_access(req,s,e,cap)

def expense_data(p,e):
 d=p.model_dump(mode='json',exclude={'request_id','amount'});d.update(event_id=e.id,amount_paise=int(p.amount*100));return d

def record(r):
 return {'id':r.id,**json.loads(r.draft_json),'version':aware(r.updated_at).isoformat()}

def rows(s,e):
 # Financial records are never published or included in public CMS queries.
 return [r for r in s.scalars(select(SiteContent).where(SiteContent.kind=='event_expense')).all() if json.loads(r.draft_json).get('event_id')==e.id]

def can_manage(s,u,e):
 if e.id is None:return permitted(s,u.id,'finance.manage')
 return any(permitted(s,u.id,'finance.manage',k,v) for k,v in [('society','*'),('division',e.division),('event',e.slug)])

def get_expense(s,e,id):
 r=s.scalar(select(SiteContent).where(SiteContent.id==id,SiteContent.kind=='event_expense').with_for_update())
 if not r or json.loads(r.draft_json).get('event_id')!=e.id:raise HTTPException(404,'Expense not found for this event')
 return r

def check_version(req,r):
 if req.headers.get('x-content-version')!=aware(r.updated_at).isoformat():raise HTTPException(409,'This expense changed. Refresh and review it before saving.')

def budget_row(s,e):return s.scalar(select(SiteContent).where(SiteContent.kind=='event_budget',SiteContent.slug==e.id))

@router.get('/events/{slug}/expenses')
def ledger(slug:str,req:Request):
 with DB() as s:
  e=expense_scope(s,slug);u=expense_access(req,s,e,'finance.view')
  entries=sorted([record(r) for r in rows(s,e)],key=lambda d:(d['incurred_on'],d['id']),reverse=True)
  active=[d for d in entries if d['status']!='void'];paid=sum(d['amount_paise'] for d in active if d['status']=='paid');total=sum(d['amount_paise'] for d in active)
  budget=budget_row(s,e) if e.id is not None else None;budget_paise=json.loads(budget.draft_json)['amount_paise'] if budget else None
  tickets={t.id:t.price for t in s.scalars(select(TicketCategory).where(TicketCategory.event_id==e.id)).all()}
  income=sum(tickets.get(r.ticket_id,0) for r in s.scalars(select(Registration).where(Registration.event_id==e.id,Registration.status.in_(['confirmed','checked_in']))).all())
  by_category=[{'category':c,'amount_paise':sum(d['amount_paise'] for d in active if d['category']==c)} for c in CATEGORIES]
  dates=sorted({d['incurred_on'] for d in active});timeline=[{'date':day,'amount_paise':sum(d['amount_paise'] for d in active if d['incurred_on']==day)} for day in dates]
  return {'event':e.title,'event_slug':e.slug,'currency':'INR','can_manage':can_manage(s,u,e),'categories':CATEGORIES,'items':entries,'summary':{'budget_paise':budget_paise,'budget_version':aware(budget.updated_at).isoformat() if budget else '', 'total_paise':total,'paid_paise':paid,'pending_paise':total-paid,'remaining_paise':budget_paise-total if budget_paise is not None else None,'ticket_income_paise':income,'net_cash_paise':income-paid},'by_category':by_category,'timeline':timeline,'income_note':'Ticket income is based on currently confirmed/checked-in registrations and configured ticket prices; it is not a bank reconciliation.'}

@router.post('/events/{slug}/expenses')
def add_expense(slug:str,p:ExpenseIn,req:Request):
 with DB() as s:
  e=expense_scope(s,slug);u=expense_access(req,s,e,'finance.manage');d=expense_data(p,e)
  key=str(p.request_id or uuid.uuid4());existing=s.scalar(select(SiteContent).where(SiteContent.kind=='event_expense',SiteContent.slug==key))
  if existing:
   if json.loads(existing.draft_json)!=d:raise HTTPException(409,'This submission was already used for another expense')
   return record(existing)
  r=SiteContent(id=new_id(),kind='event_expense',slug=key,status='draft',draft_json=json.dumps(d),updated_by=u.id);s.add(r);audit(s,u.id,'expense.created',r.id,{'event':e.slug})
  try:s.commit()
  except IntegrityError:s.rollback();raise HTTPException(409,'Expense already submitted. Refresh the ledger.')
  return record(r)

@router.put('/events/{slug}/expenses/{id}')
def edit_expense(slug:str,id:str,p:ExpenseIn,req:Request):
 with DB() as s:
  e=expense_scope(s,slug);u=expense_access(req,s,e,'finance.manage');r=get_expense(s,e,id);check_version(req,r)
  old=json.loads(r.draft_json)
  if old['status']=='void':raise HTTPException(409,'Voided expenses cannot be edited')
  d=expense_data(p,e)
  if old.get('receipt_name'):d['receipt_name']=old['receipt_name']
  r.draft_json=json.dumps(d);r.updated_at=utc();r.updated_by=u.id
  history=SiteContent(id=new_id(),kind='expense_revision',slug=new_id(),status='draft',draft_json=json.dumps({'expense_id':id,'event_id':e.id,'before':old,'after':d}),updated_by=u.id);s.add(history)
  audit(s,u.id,'expense.edited',id,{'event':e.slug,'fields':[k for k in d if d[k]!=old.get(k)]});s.commit();return record(r)

@router.post('/events/{slug}/expenses/{id}/void')
def void_expense(slug:str,id:str,req:Request):
 with DB() as s:
  e=expense_scope(s,slug);u=expense_access(req,s,e,'finance.manage');r=get_expense(s,e,id);check_version(req,r)
  d=json.loads(r.draft_json);d['status']='void';r.draft_json=json.dumps(d);r.updated_at=utc();r.updated_by=u.id
  audit(s,u.id,'expense.voided',id,{'event':e.slug});s.commit();return record(r)

@router.put('/events/{slug}/expense-budget')
def save_budget(slug:str,p:BudgetIn,req:Request):
 with DB() as s:
  e=expense_scope(s,slug);u=expense_access(req,s,e,'finance.manage');r=budget_row(s,e)
  if r:check_version(req,r)
  else:r=SiteContent(id=new_id(),kind='event_budget',slug=e.id,status='draft',updated_by=u.id);s.add(r)
  r.draft_json=json.dumps({'event_id':e.id,'amount_paise':int(p.amount*100)});r.updated_at=utc();r.updated_by=u.id
  audit(s,u.id,'expense.budget_updated',e.slug,{'event':e.slug})
  try:s.commit()
  except IntegrityError:s.rollback();raise HTTPException(409,'Budget changed. Refresh and review.')
  return {'ok':True}

def csv_safe(v):
 value=str(v)
 return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else value

@router.get('/events/{slug}/expenses.csv')
def export_expenses(slug:str,req:Request):
 with DB() as s:
  e=expense_scope(s,slug);u=expense_access(req,s,e,'finance.view');items=sorted([record(r) for r in rows(s,e)],key=lambda d:(d['incurred_on'],d['id']))
  out=io.StringIO();writer=csv.writer(out);writer.writerow(['Event','Expense ID','Date','Description','Category','Amount (INR)','Status','Vendor','Paid by','Payment method','Receipt / reference','Notes'])
  for d in items:writer.writerow([csv_safe(v) for v in [e.title,d['id'],d['incurred_on'],d['title'],d['category'],f"{d['amount_paise']/100:.2f}",d['status'],d['vendor'],d['paid_by'],d['payment_method'],d['reference'],d['notes']]])
  audit(s,u.id,'expense.exported',e.slug or 'society-general',{'rows':len(items)});s.commit()
  return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="{e.slug or 'general-society'}-expenses.csv"','Cache-Control':'no-store'})

# General expenses use the same private ledger, with no event association.
@router.get('/finance/general/expenses')
def general_ledger(req:Request):return ledger(None,req)
@router.post('/finance/general/expenses')
def general_add(p:ExpenseIn,req:Request):return add_expense(None,p,req)
@router.put('/finance/general/expenses/{id}')
def general_edit(id:str,p:ExpenseIn,req:Request):return edit_expense(None,id,p,req)
@router.post('/finance/general/expenses/{id}/void')
def general_void(id:str,req:Request):return void_expense(None,id,req)
@router.get('/finance/general/expenses.csv')
def general_export(req:Request):return export_expenses(None,req)

@router.get('/finance/overview')
def finance_overview(req:Request):
 with DB() as s:
  u=require(req,s,'finance.view')
  entries=[record(r) for r in s.scalars(select(SiteContent).where(SiteContent.kind=='event_expense')).all()]
  active=[d for d in entries if d['status']!='void']
  general=sum(d['amount_paise'] for d in active if d.get('event_id') is None)
  total=sum(d['amount_paise'] for d in active)
  events={e.id:e for e in s.scalars(select(Event)).all()}
  breakdown=[{'name':'General society expenses','event_slug':None,'amount_paise':general}]
  for eid in sorted({d['event_id'] for d in active if d.get('event_id')},key=str):
   e=events.get(eid)
   breakdown.append({'name':e.title if e else 'Archived event','event_slug':e.slug if e else None,'amount_paise':sum(d['amount_paise'] for d in active if d.get('event_id')==eid)})
  return {'total_paise':total,'general_paise':general,'events_paise':total-general,'paid_paise':sum(d['amount_paise'] for d in active if d['status']=='paid'),'pending_paise':sum(d['amount_paise'] for d in active if d['status']=='pending'),'breakdown':breakdown}

@router.get('/finance/expenses.csv')
def export_all_expenses(req:Request):
 with DB() as s:
  u=require(req,s,'finance.view')
  events={e.id:e.title for e in s.scalars(select(Event)).all()}
  items=sorted([record(r) for r in s.scalars(select(SiteContent).where(SiteContent.kind=='event_expense')).all()],key=lambda d:(d['incurred_on'],d['id']))
  out=io.StringIO();writer=csv.writer(out);writer.writerow(['Scope','Event','Expense ID','Date','Description','Category','Amount (INR)','Status','Vendor','Paid by','Payment method','Receipt / reference','Notes'])
  for d in items:
   eid=d.get('event_id')
   writer.writerow([csv_safe(v) for v in ['Event' if eid else 'General society',events.get(eid,'Archived event') if eid else '',d['id'],d['incurred_on'],d['title'],d['category'],f"{d['amount_paise']/100:.2f}",d['status'],d['vendor'],d['paid_by'],d['payment_method'],d['reference'],d['notes']]])
  audit(s,u.id,'expense.exported','society-all',{'rows':len(items)});s.commit()
  return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="society-all-expenses.csv"','Cache-Control':'no-store'})

RECEIPTS=ROOT/'data'/'expense-receipts'
def receipt_row(s,e,id,req,cap):
 u=expense_access(req,s,e,cap);r=get_expense(s,e,id)
 return u,r

def save_receipt(slug,id,req,file):
 with DB() as s:
  e=expense_scope(s,slug);u,r=receipt_row(s,e,id,req,'finance.manage');check_version(req,r)
  d=json.loads(r.draft_json)
  if d['status']=='void':raise HTTPException(409,'Voided expenses cannot be edited')
  raw=file.file.read(6*1024*1024+1)
  if len(raw)>6*1024*1024:raise HTTPException(413,'Maximum receipt image size is 6 MB')
  try:
   with Image.open(io.BytesIO(raw)) as im:
    if im.format not in ('JPEG','PNG','WEBP'):raise HTTPException(415,'Use JPEG, PNG or WebP')
    if im.width*im.height>16_000_000:raise HTTPException(413,'Maximum image size is 16 megapixels')
    im=ImageOps.exif_transpose(im);im.thumbnail((2400,2400));out=io.BytesIO();im.convert('RGB').save(out,format='WEBP',quality=90)
  except (UnidentifiedImageError,ValueError,OSError,Image.DecompressionBombError):raise HTTPException(415,'Invalid receipt image')
  name=uuid.uuid4().hex+'.webp';RECEIPTS.mkdir(parents=True,exist_ok=True);path=RECEIPTS/name;path.write_bytes(out.getvalue())
  try:storage.persist(path)
  except Exception:path.unlink(missing_ok=True);raise
  d['receipt_name']=name;r.draft_json=json.dumps(d);r.updated_at=utc();r.updated_by=u.id
  audit(s,u.id,'expense.receipt_updated',id,{'event':e.slug});s.commit();return record(r)

def view_receipt(slug,id,req):
 with DB() as s:
  e=expense_scope(s,slug);u,r=receipt_row(s,e,id,req,'finance.view');name=json.loads(r.draft_json).get('receipt_name','')
  if not re.fullmatch(r'[a-f0-9]{32}\.webp',name):raise HTTPException(404,'Receipt image not found')
  path=RECEIPTS/name
  if not storage.exists(path):raise HTTPException(404,'Receipt image not found')
  return FileResponse(storage.local_path(path),media_type='image/webp',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

def remove_receipt(slug,id,req):
 with DB() as s:
  e=expense_scope(s,slug);u,r=receipt_row(s,e,id,req,'finance.manage');check_version(req,r);d=json.loads(r.draft_json)
  if d['status']=='void':raise HTTPException(409,'Voided expenses cannot be edited')
  d.pop('receipt_name',None);r.draft_json=json.dumps(d);r.updated_at=utc();r.updated_by=u.id
  audit(s,u.id,'expense.receipt_removed',id,{'event':e.slug});s.commit();return record(r)

@router.post('/events/{slug}/expenses/{id}/receipt')
def event_receipt_upload(slug:str,id:str,req:Request,file:UploadFile=File(...)):return save_receipt(slug,id,req,file)
@router.get('/events/{slug}/expenses/{id}/receipt')
def event_receipt_view(slug:str,id:str,req:Request):return view_receipt(slug,id,req)
@router.delete('/events/{slug}/expenses/{id}/receipt')
def event_receipt_remove(slug:str,id:str,req:Request):return remove_receipt(slug,id,req)
@router.post('/finance/general/expenses/{id}/receipt')
def general_receipt_upload(id:str,req:Request,file:UploadFile=File(...)):return save_receipt(None,id,req,file)
@router.get('/finance/general/expenses/{id}/receipt')
def general_receipt_view(id:str,req:Request):return view_receipt(None,id,req)
@router.delete('/finance/general/expenses/{id}/receipt')
def general_receipt_remove(id:str,req:Request):return remove_receipt(None,id,req)
