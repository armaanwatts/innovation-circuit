"""Paid ticket settlement: manual finance verification and optional Razorpay gateway."""
import hashlib,hmac,json,os
from datetime import timedelta
from fastapi import APIRouter,HTTPException,Request
from pydantic import BaseModel,Field
from sqlalchemy import select
from sqlalchemy.orm import Session
import httpx
from .core import DB,utc,unexpired,hid,enqueue,audit,require
from .models import Event,TicketCategory,Registration,PaymentSession
from .public import count_seats,event_or_404,lock_event,response_reg
router=APIRouter(prefix='/api',tags=['payments'])

def gateway_keys():
 key=os.getenv('RAZORPAY_KEY_ID','');secret=os.getenv('RAZORPAY_KEY_SECRET','')
 if not key or not secret:raise HTTPException(503,'Online payment is not configured')
 return key,secret

def gateway_call(method,path,json_data=None):
 key,secret=gateway_keys()
 try:
  with httpx.Client(timeout=12) as client:
   r=client.request(method,'https://api.razorpay.com/v1/'+path,auth=(key,secret),json=json_data)
   r.raise_for_status();return r.json()
 except Exception:raise HTTPException(502,'Payment provider is temporarily unavailable')
class Checkout(BaseModel):
 payment_session:str
class Verify(BaseModel):
 payment_session:str
 razorpay_order_id:str
 razorpay_payment_id:str
 razorpay_signature:str

def checkout_access(s,token):
 record=s.get(PaymentSession,hid(token))
 if not record or not unexpired(record.expires_at):raise HTTPException(403,'Checkout session expired; retrieve your registration again')
 reg=s.get(Registration,record.reference)
 if not reg or reg.status!='pending_payment' or not unexpired(reg.payment_expires_at):raise HTTPException(409,'Payment reservation expired or already completed')
 cat=s.get(TicketCategory,reg.ticket_id)
 if cat.payment_method!='gateway':raise HTTPException(400,'This ticket requires manual payment verification')
 return reg,cat
@router.post('/payments/order')
def start_checkout(p:Checkout):
 with DB() as s:
  r,t=checkout_access(s,p.payment_session)
  if r.order_id:
   order={'id':r.order_id,'amount':t.price}
  else:
   order=gateway_call('POST','orders',{'amount':t.price,'currency':'INR','receipt':r.reference,'notes':{'reference':r.reference}})
   r.order_id=order['id'];s.commit()
  return {'order_id':order['id'],'key_id':gateway_keys()[0],'amount':t.price,'currency':'INR','reference':r.reference,'name':'Innovation Circuit'}

def confirm_payment(s,r,paid_id,source):
 if r.status in ('confirmed','checked_in'):return
 if r.status!='pending_payment' or not unexpired(r.payment_expires_at):raise HTTPException(409,'Reservation has expired')
 r.status='confirmed';r.payment_ref=paid_id;r.payment_expires_at=None
 e=s.get(Event,r.event_id)
 enqueue(s,r.email,'Innovation Circuit · Payment confirmed',f'Your payment for {e.title} is confirmed. Your ticket reference is {r.reference}. Retrieve your QR ticket with email verification.\n{os.getenv("PUBLIC_BASE_URL","http://127.0.0.1:8000")}/events#/tickets')
 audit(s,'payment-provider','payment.confirmed',r.reference,{'provider':source,'payment_id':paid_id})
@router.post('/payments/verify')
def verify_checkout(p:Verify):
 key,secret=gateway_keys()
 with DB() as s:
  r,t=checkout_access(s,p.payment_session)
  expected=hmac.new(secret.encode(),f'{p.razorpay_order_id}|{p.razorpay_payment_id}'.encode(),hashlib.sha256).hexdigest()
  if not hmac.compare_digest(expected,p.razorpay_signature):raise HTTPException(403,'Payment signature invalid')
  if p.razorpay_order_id!=r.order_id:raise HTTPException(403,'Payment order mismatch')
  remote=gateway_call('GET','payments/'+p.razorpay_payment_id)
  if remote.get('order_id')!=r.order_id or remote.get('status')!='captured' or remote.get('currency')!='INR' or remote.get('amount')!=t.price:raise HTTPException(409,'Payment has not been captured or amount mismatch')
  confirm_payment(s,r,p.razorpay_payment_id,'checkout');s.commit();return {'status':r.status,'reference':r.reference}
@router.post('/payments/webhook')
async def payment_webhook(req:Request):
 key,secret=gateway_keys()
 hook_secret=os.getenv('RAZORPAY_WEBHOOK_SECRET','')
 if not hook_secret:raise HTTPException(503,'Webhook secret is not configured')
 body=await req.body()
 expected=hmac.new(hook_secret.encode(),body,hashlib.sha256).hexdigest()
 if not hmac.compare_digest(expected,req.headers.get('x-razorpay-signature','')):raise HTTPException(403,'Invalid webhook signature')
 try:data=json.loads(body)
 except Exception:raise HTTPException(400,'Invalid webhook body')
 if data.get('event')!='payment.captured':return {'ok':True}
 payment=data.get('payload',{}).get('payment',{}).get('entity',{})
 order_id=payment.get('order_id');payment_id=payment.get('id')
 if not order_id or not payment_id:return {'ok':True}
 with DB() as s:
  r=s.scalar(select(Registration).where(Registration.order_id==order_id))
  if not r or r.status in ('confirmed','checked_in'):return {'ok':True}
  t=s.get(TicketCategory,r.ticket_id)
  if payment.get('amount')!=t.price or payment.get('currency')!='INR':raise HTTPException(409,'Payment mismatch')
  if unexpired(r.payment_expires_at):
   confirm_payment(s,r,payment_id,'webhook');s.commit()
  else:
   # Operational reconciliation needed: captured payment after hold expiry.
   audit(s,'payment-provider','payment.late_capture',r.reference,{'payment_id':payment_id});s.commit()
  return {'ok':True}

@router.get('/admin/events/{slug}/finance')
def finance_list(slug:str,req:Request):
 from .admin import event_access
 with DB() as s:
  e=event_or_404(s,slug,False);event_access(req,s,e,'finance.view')
  rs=s.scalars(select(Registration).where(Registration.event_id==e.id)).all()
  return [{'reference':r.reference,'email':r.email,'name':r.name,'status':r.status,'amount_paise':s.get(TicketCategory,r.ticket_id).price,'payment_ref':r.payment_ref} for r in rs]
class FinanceAction(BaseModel):
 reference:str
 action:str=Field(pattern='^(confirm_manual|cancel)$')
 reason:str=Field(default='',max_length=500)
@router.post('/admin/events/{slug}/finance/action')
def action(slug:str,p:FinanceAction,req:Request):
 from .admin import event_access
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'finance.manage')
  lock_event(s,e.id)
  r=s.get(Registration,p.reference);t=s.get(TicketCategory,r.ticket_id) if r else None
  if not r or r.event_id!=e.id:raise HTTPException(404,'Registration unavailable')
  if p.action=='confirm_manual':
   if r.status!='pending_payment' or t.payment_method!='manual':raise HTTPException(409,'Registration is not pending manual payment')
   if not unexpired(r.payment_expires_at):raise HTTPException(409,'Payment deadline expired')
   r.status='confirmed';r.payment_ref='manual:'+actor.id;r.payment_expires_at=None
   enqueue(s,r.email,'Innovation Circuit · Registration confirmed',f'Your manual payment has been verified. Your ticket reference is {r.reference}.')
  elif p.action=='cancel':
   if r.status in ('cancelled','checked_in'):raise HTTPException(409,'Cannot cancel registration')
   if not p.reason.strip():raise HTTPException(400,'Cancellation requires a reason')
   if t.price>0 and r.payment_ref and not r.payment_ref.startswith('manual:'):
    raise HTTPException(409,'Online paid bookings require payment-provider refund processing before cancellation')
   r.status='cancelled';r.payment_expires_at=None
   enqueue(s,r.email,'Innovation Circuit · Registration cancelled',f'Your registration {r.reference} for {e.title} was cancelled. Reason: {p.reason}. If a payment was made, contact the event organiser regarding applicable refund arrangements.')
  audit(s,actor.id,'finance.'+p.action,r.reference,{'reason':p.reason});s.commit();return {'reference':r.reference,'status':r.status}
