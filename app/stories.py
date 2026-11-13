"""Verified public story submissions stay private until a publisher approves."""
import json,re
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel,Field,EmailStr
from sqlalchemy import select
from .core import DB,new_id,audit,aware,require
from .models import SiteContent,utc
from .public import issue_code,consume_code,VerifyOTP
from .richtext import clean_story,story_plaintext
router=APIRouter()
class StoryEmail(BaseModel):email:EmailStr
class Submission(VerifyOTP):
 name:str=Field(min_length=2,max_length=160)
 title:str=Field(min_length=3,max_length=180)
 body:str=Field(min_length=30,max_length=20000)
 consent:bool
 website:str=Field(default='',max_length=200) # Honeypot, never displayed publicly.
@router.post('/api/stories/verification')
def story_verification(p:StoryEmail,req:Request):return issue_code(str(p.email),'story','story',req)
@router.post('/api/stories/submissions')
def submit_story(p:Submission):
 if not p.consent:raise HTTPException(422,'Permission to review and publish your story is required')
 if p.website:raise HTTPException(422,'Submission could not be accepted')
 if len(p.name.strip())<2 or len(p.title.strip())<3:raise HTTPException(422,'Please add your name and a descriptive story title')
 body=clean_story(p.body.strip())
 if len(story_plaintext(body))<30:raise HTTPException(422,'Please write at least 30 characters for your story')
 with DB() as s:
  existing=s.scalar(select(SiteContent).where(SiteContent.kind=='story_submission',SiteContent.slug==p.challenge_id))
  if existing:return {'submitted':True,'reference':existing.id}
  challenge=consume_code(s,p,'story')
  row=SiteContent(id=new_id(),kind='story_submission',slug=challenge.id,status='draft',draft_json=json.dumps({'title':p.title.strip(),'body':body,'author_name':p.name.strip(),'author_email':challenge.email,'consent':True,'review_state':'review','submitted_at':utc().isoformat()}),updated_by='public-story')
  s.add(row);audit(s,'public-story','story.submitted',row.id,{});s.commit();return {'submitted':True,'reference':row.id}
class ApprovedStory(BaseModel):
 title:str|None=Field(default=None,min_length=3,max_length=180)
 body:str|None=Field(default=None,min_length=30,max_length=20000)
 summary:str|None=Field(default=None,max_length=1200)
@router.post('/api/admin/story-submissions/{id}/publish')
def publish_story(id:str,p:ApprovedStory,req:Request):
 with DB() as s:
  actor=require(req,s,'content.publish');row=s.scalar(select(SiteContent).where(SiteContent.id==id,SiteContent.kind=='story_submission').with_for_update())
  if not row:raise HTTPException(404,'Submission not found')
  d=json.loads(row.draft_json)
  if row.status=='published':return {'ok':True,'story_id':d['story_id']}
  if req.headers.get('x-content-version')!=aware(row.updated_at).isoformat():raise HTTPException(409,'Submission changed. Reopen it before publishing.')
  if not d.get('consent') or d.get('review_state')!='review':raise HTTPException(409,'Submission is not ready for publication')
  body=clean_story(p.body if p.body is not None else d['body'])
  if len(story_plaintext(body).strip())<30 or len((p.title or d['title']).strip())<3:raise HTTPException(422,'Add a valid title and story before publishing')
  public={'title':p.title or d['title'],'body':body,'summary':p.summary if p.summary is not None else story_plaintext(body)[:260],'image_url':'','division':'','display_order':0,'author_name':d['author_name']}
  slug=re.sub('[^a-z0-9]+','-',public['title'].lower()).strip('-')[:100] or 'student-story'
  story=SiteContent(id=new_id(),kind='story',slug=slug+'-'+row.id[:8],status='published',draft_json=json.dumps(public),published_json=json.dumps(public),updated_by=actor.id)
  s.add(story);d['review_state']='approved';d['story_id']=story.id;row.draft_json=json.dumps(d);row.status='published';row.updated_at=utc();audit(s,actor.id,'story.approved',row.id,{'story_id':story.id});s.commit();return {'ok':True,'story_id':story.id}
@router.get('/share-story',response_class=HTMLResponse)
def share_story():
 from .community import page
 return page('Share your story','''<p class="eyebrow">YOUR VOICE / OUR COMMUNITY</p><h1>Share your story.</h1><p>A project breakthrough, a lesson, a session that stayed with you. Send your story to our editorial team. Nothing is published automatically.</p><form id="storySubmission" class="text" style="display:grid;gap:20px;max-width:740px"><label>Your name<input name="name" required minlength="2" maxlength="160" autocomplete="name"></label><label>Email (private; used for verification)<input name="email" type="email" required autocomplete="email"></label><button type="button" id="storySendCode">Send verification code</button><label>Six-digit email code<input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" required></label><label>Story title<input name="title" required minlength="3" maxlength="180"></label><label>Your story<textarea name="body" rows="12" required minlength="30" maxlength="20000"></textarea></label><label style="position:absolute;left:-9999px" aria-hidden="true">Website<input name="website" tabindex="-1" autocomplete="off"></label><label><input name="consent" type="checkbox" required> I wrote this story, have permission for the information included, and agree to editorial review and public publication under my name. My email stays private.</label><button type="submit">Submit for review</button><p id="storyStatus" role="status" aria-live="polite"></p></form><style>#storySubmission input:not([type=checkbox]),#storySubmission textarea{display:block;width:100%;box-sizing:border-box;padding:14px;border:1px solid #9097aa80;border-radius:10px;background:transparent;color:inherit;font:inherit;margin-top:7px}#storySubmission button{padding:14px 20px;border:1px solid #9097aa80;border-radius:12px;background:var(--acc,#5b5fc7);color:inherit;font:inherit;cursor:pointer}#storySubmission button:disabled{opacity:.5}#storySubmission label{line-height:1.6}</style><script src="/site-assets/story-submission.js?v=20261113-1" defer></script>''')
