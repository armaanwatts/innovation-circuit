import os
from . import storage
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from .core import ROOT,engine
from .models import Base
from .public import router as public_router
from .admin import router as admin_router
from .finance import router as finance_router
from .certificates import router as certificates_router
from .cms import router as cms_router
from .media import router as media_router
from .event_people import router as event_people_router, migrate_legacy_people

@asynccontextmanager
async def lifecycle(app:FastAPI):
 # Bootstraps schema on a new installation. Apply migrations and test backups
 # before upgrading an existing production database.
 Base.metadata.create_all(engine)
 from .person_identity import migrate_identities
 migrate_identities()
 migrate_legacy_people()
 from .ticket_credentials import process_reissue_campaigns
 process_reissue_campaigns()
 retry_task=None
 if os.getenv('AUTO_DRAIN_OUTBOX','false').lower()=='true':
  import asyncio,logging
  async def drain_existing_mail():
   from .jobs import process_queue
   try:
    for _ in range(5):
     result=await asyncio.to_thread(process_queue)
     if not result.get('processed'):break
   except Exception:logging.getLogger(__name__).error('Startup mail retry failed; review email diagnostics')
  retry_task=asyncio.create_task(drain_existing_mail())
 try:yield
 finally:
  if retry_task and not retry_task.done():
   retry_task.cancel()
   try:await retry_task
   except asyncio.CancelledError:pass
app=FastAPI(title='Innovation Circuit — Integrated Website and Events',docs_url=None,redoc_url=None,lifespan=lifecycle)
app.include_router(public_router)
app.include_router(admin_router)
from .staff_invitations import router as staff_invitations_router
app.include_router(staff_invitations_router)
from .registration_records import router as registration_records_router
app.include_router(registration_records_router)
from .late_registration import router as late_registration_router
app.include_router(late_registration_router)
app.include_router(finance_router)
from .expenses import router as expense_router
app.include_router(expense_router)
app.include_router(certificates_router)
app.include_router(cms_router)
from .stories import router as stories_router
app.include_router(stories_router)
from .community import router as community_router
app.include_router(community_router)
from .mail_admin import router as mail_admin_router
app.include_router(mail_admin_router)
from .videos import router as videos_router
app.include_router(videos_router)
from .account_recovery import router as recovery_router
app.include_router(recovery_router)
from .review import router as review_router
app.include_router(review_router)
from .form_drafts import router as form_drafts_router
app.include_router(form_drafts_router)
from .mail_receipts import router as receipts_router
app.include_router(receipts_router)
app.include_router(media_router)
app.include_router(event_people_router)
app.mount('/site-assets',StaticFiles(directory=str(ROOT/'static'/'cms')),name='site-cms-assets')
app.mount('/assets',StaticFiles(directory=str(ROOT/'static'/'assets')),name='assets')
@app.get('/',include_in_schema=False)
def home():
 from fastapi.responses import HTMLResponse
 # Each deployment must load its current CMS bundle, including existing browsers.
 version=os.getenv('RENDER_GIT_COMMIT','20261110-poster')
 source=(ROOT/'static'/'index.html').read_text(encoding='utf-8')
 source=source.replace('<a class="nav-top-link" href="#disciplines">Divisions</a>','<a class="nav-top-link" href="#disciplines">Divisions</a><a class="nav-top-link" href="/gallery">Gallery</a>')
 source=source.replace('<li><a href="#moments">Gallery <span aria-hidden="true">↗</span></a></li>','')
 source=source.replace('href="#moments">Gallery','href="/gallery">Gallery')
 source=source.replace('<li><a href="#believe">Our beliefs', '<li><a href="/stories">Stories ↗</a></li><li><a href="/share-story">Share your story ↗</a></li><li><a href="#believe">Our beliefs')
 source=source.replace('<a class="text-link" href="#social">See the latest updates','<a class="text-link" href="/gallery">View full gallery')
 for asset in ('site.js','site.css'):
  source=source.replace('/site-assets/'+asset+'?v=20261107','/site-assets/'+asset+'?v='+version)
 source=source.replace('</head>','<link rel="stylesheet" href="/site-assets/home-refinements.css?v='+version+'"></head>')
 source=source.replace('</body>','<script src="/site-assets/home-refinements.js?v='+version+'"></script></body>')
 import re
 source=re.sub(r"button.addEventListener\('click',\(\)=>\{\n        pause\(8500\);[\s\S]*?\n      \}\);return button;","button.addEventListener('click',()=>{pause(8500);window.ICOpenProfile?.(person,options.faculty)});return button;",source,count=1)
 return HTMLResponse(source,headers={'Cache-Control':'no-store'})
@app.get('/events',include_in_schema=False)
def events():return FileResponse(ROOT/'static'/'events'/'index.html')
@app.get('/admin',include_in_schema=False)
def admin():return FileResponse(ROOT/'static'/'admin'/'index.html')
@app.get('/certificates/verify/{code}',include_in_schema=False)
def cert_verify_page(code:str):
 from fastapi.responses import HTMLResponse
 from html import escape
 from sqlalchemy import select
 from .core import DB
 from .models import Certificate
 with DB() as session:
  cert=session.scalar(select(Certificate).where(Certificate.code==code))
  status='Valid — issued certificate' if cert and cert.status=='issued' else 'Revoked certificate' if cert and cert.status=='revoked' else 'No valid certificate found'
  valid=bool(cert and cert.status=='issued')
 return HTMLResponse(f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Certificate verification — Innovation Circuit</title><style>body{{background:#101215;color:#f3f1eb;font:16px/1.6 system-ui;display:grid;place-items:center;min-height:100vh;margin:0;padding:25px;box-sizing:border-box}}main{{max-width:540px;padding:35px;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.15);border-radius:25px}}h1{{line-height:1.1}}b{{color:#5eead4}}a{{color:#5eead4}}small{{color:#a0a6af}}</style></head><body><main><small>THE INNOVATION CIRCUIT · CERTIFICATE VERIFICATION</small><h1>{'✓' if valid else '×'} {escape(status)}</h1><p>Verification code: <b>{escape(code[:90])}</b></p><p>{'This certificate has been issued and has not been revoked.' if valid else 'This code is not currently associated with a valid, issued certificate. Contact the organiser if you believe this is an error.'}</p><a href="/">Back to Innovation Circuit ↗</a></main></body></html>''')

@app.get('/media/{name}',include_in_schema=False)
def public_media(name:str,req:Request):
 import re
 if not re.fullmatch(r'[0-9a-f]{32}\.webp',name):raise HTTPException(404,'Image not found')
 from sqlalchemy import select
 from .core import DB,request_session,permitted
 from .models import SiteContent
 with DB() as s:
  reference='/media/'+name
  published=s.scalar(select(SiteContent.id).where(SiteContent.status=='published',SiteContent.published_json.contains(reference)).limit(1))
  user,token=request_session(req,s)
  can_preview=bool(user and (permitted(s,user.id,'media.upload') or permitted(s,user.id,'content.manage')))
  if not published and not can_preview:raise HTTPException(404,'Image not found')
 filepath=storage.local_path(ROOT/'static'/'media'/name)
 if not filepath.is_file():raise HTTPException(404,'Image not found')
 return FileResponse(filepath,media_type='image/webp',headers={'Cache-Control':'no-store'})

@app.get('/manifest.webmanifest',include_in_schema=False)
def manifest():return FileResponse(ROOT/'static'/'manifest.webmanifest',media_type='application/manifest+json')
@app.get('/sw.js',include_in_schema=False)
def sw():return FileResponse(ROOT/'static'/'sw.js',media_type='application/javascript',headers={'Service-Worker-Allowed':'/'})
@app.middleware('http')
async def common_headers(req:Request,call_next):
 result=await call_next(req)
 result.headers['X-Content-Type-Options']='nosniff'
 result.headers['Referrer-Policy']='strict-origin-when-cross-origin'
 result.headers['X-Frame-Options']='DENY'
 if req.url.path in ('/', '/events', '/admin', '/sw.js') or req.url.path.startswith('/api/') or req.url.path.startswith('/certificates/download'):
  result.headers['Cache-Control']='no-store'
 return result

from .jobs import router as jobs_router
app.include_router(jobs_router)

@app.middleware('http')
async def drain_after_mutation(req:Request,call_next):
 result=await call_next(req)
 if (os.getenv('AUTO_DRAIN_OUTBOX','false').lower()=='true'
     and req.method in ('POST','PUT','PATCH') and result.status_code<400
     and req.url.path.startswith('/api/') and not req.url.path.startswith('/api/internal/')):
  from starlette.background import BackgroundTasks
  from .jobs import process_queue
  tasks=BackgroundTasks()
  if result.background:tasks.add_task(result.background)
  tasks.add_task(process_queue)
  result.background=tasks
 return result

@app.middleware('http')
async def authenticate_admin_mutations_before_body(req:Request,call_next):
 """Reject unauthenticated/CSRF-invalid uploads before multipart bodies are parsed."""
 if req.method in ('POST','PUT','PATCH','DELETE') and req.url.path.startswith('/api/admin/') and req.url.path not in ('/api/admin/login','/api/admin/password-reset/start','/api/admin/password-reset/finish'):
  from .core import DB,request_session,require_csrf
  from fastapi.responses import JSONResponse
  with DB() as s:
   user,token=request_session(req,s)
   if not user:return JSONResponse({'detail':'Staff login required'},status_code=401)
   try:require_csrf(req,s,token)
   except HTTPException as exc:return JSONResponse({'detail':exc.detail},status_code=exc.status_code)
 return await call_next(req)
