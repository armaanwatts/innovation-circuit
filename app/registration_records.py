"""Private submitted-form snapshots and scoped attendee roster exports."""
import csv,io,json
from fastapi import APIRouter,Request
from fastapi.responses import Response
from sqlalchemy import select
from .core import DB,new_id,utc,aware,permitted,audit
from .models import SiteContent,Registration,TicketCategory
FORM_KIND='registration_form'
TERMS='I confirm that my details are correct and agree to the event registration and cancellation terms.'
router=APIRouter(prefix='/api/admin/events',tags=['attendee records'])

def save_form(s,r,e,t,p,inv=None):
 data={'name':r.name,'email':r.email,'affiliation':r.affiliation,'phone':r.phone,'custom_question':e.question,'custom_answer':r.custom_answer,'event_title':e.title,'event_slug':e.slug,'event_start':e.start,'event_location':e.location,'ticket_price_paise':t.price,'ticket_id':t.id,'ticket_name':t.name,'marketing_consent':r.consent,'terms_accepted':p.terms_accepted,'terms_text':TERMS if p.terms_accepted is not None else None,'invitation_used':bool(inv),'submitted_at':utc().isoformat()}
 s.add(SiteContent(id=new_id(),kind=FORM_KIND,slug=r.reference,status='draft',draft_json=json.dumps(data),published_json='{}',updated_by='registration-service'))

def allowed(s,actor,e,cap):return any(permitted(s,actor.id,cap,k,v) for k,v in [('society','*'),('division',e.division),('event',e.slug)])

def records(s,e,detailed):
 rs=s.scalars(select(Registration).where(Registration.event_id==e.id).order_by(Registration.created_at.desc())).all()
 tickets={t.id:t.name for t in s.scalars(select(TicketCategory).where(TicketCategory.event_id==e.id)).all()}
 snapshots={r.slug:json.loads(r.draft_json) for r in s.scalars(select(SiteContent).where(SiteContent.kind==FORM_KIND,SiteContent.slug.in_([r.reference for r in rs]))).all()} if detailed and rs else {}
 result=[]
 for r in rs:
  saved=snapshots.get(r.reference)
  item={'reference':r.reference,'name':r.name,'email':r.email if detailed else r.email[0]+'***@'+r.email.split('@')[-1],'status':r.status,'ticket_id':r.ticket_id,'ticket_name':tickets.get(r.ticket_id,'Ticket'),'created_at':aware(r.created_at).isoformat(),'checked_in_at':aware(r.checked_in_at).isoformat() if r.checked_in_at else None,'affiliation':r.affiliation if detailed else None,'can_view_details':detailed}
  if detailed:item.update(phone=r.phone,custom_answer=r.custom_answer,custom_question=saved.get('custom_question','') if saved else None,marketing_consent=r.consent,marketing_consent_at=aware(r.consent_at).isoformat() if r.consent_at else None,terms_accepted=saved.get('terms_accepted') if saved else None,terms_text=saved.get('terms_text') if saved else None,form_snapshot=saved)
  result.append(item)
 return result

def csv_safe(value):
 value='' if value is None else str(value)
 return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else value

@router.get('/{slug}/registrations.csv')
def export_roster(slug:str,req:Request):
 from .admin import event_access
 from .public import event_or_404
 with DB() as s:
  e=event_or_404(s,slug,False);actor=event_access(req,s,e,'registrations.export');items=records(s,e,True)
  out=io.StringIO();writer=csv.writer(out);writer.writerow(['Event','Registration reference','Name','Email','College / organisation','Phone','Ticket','Registration status','Custom question','Custom answer','Future updates consent','Terms accepted','Terms text shown','Registered at (UTC)','Checked in at (UTC)'])
  for r in items:writer.writerow([csv_safe(v) for v in [e.title,r['reference'],r['name'],r['email'],r['affiliation'],r['phone'],r['ticket_name'],r['status'],r['custom_question'] if r['custom_question'] is not None else 'Question wording not recorded for this older registration',r['custom_answer'],'Yes' if r['marketing_consent'] else 'No','Not recorded' if r['terms_accepted'] is None else 'Yes' if r['terms_accepted'] else 'No',r['terms_text'],r['created_at'],r['checked_in_at']]])
  audit(s,actor.id,'registration.roster_exported',e.slug,{'rows':len(items)});s.commit()
  return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="{e.slug}-attendee-roster.csv"','Cache-Control':'no-store'})
