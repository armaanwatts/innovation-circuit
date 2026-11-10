import os,tempfile
os.environ['DATABASE_URL']='sqlite:///'+tempfile.mktemp(prefix='ic-pytest-',suffix='.db')
os.environ['APP_SECRET']='test-only-secret-abcdefghijklmnopqrstuvwxyz-0123456789'
for key,value in {'APP_ENV':'development','COOKIE_SECURE':'false','AUTO_DRAIN_OUTBOX':'false','STORAGE_BACKEND':'local','EMAIL_BACKEND':'smtp','SMTP_HOST':'','SMTP_FROM':'','RESEND_API_KEY':'','CLOUDINARY_URL':'','RENDER_EXTERNAL_URL':'','RESEND_WEBHOOK_SECRET':''}.items():os.environ[key]=value

"""Exercise foreign-key enforcement even in local SQLite test runs."""
import sqlite3
from sqlalchemy import event
from sqlalchemy.engine import Engine
@event.listens_for(Engine,'connect')
def enforce_foreign_keys(connection,record):
 if isinstance(connection,sqlite3.Connection):connection.execute('PRAGMA foreign_keys=ON')

import os
from pathlib import Path
import pytest
@pytest.fixture(autouse=True)
def simulated_remote_storage(monkeypatch):
 if os.getenv('IC_TEST_CLOUD_STORAGE')!='1':return
 import cloudinary,cloudinary.uploader,httpx
 from app import storage
 cloudinary.config(cloud_name='test',api_key='test',api_secret='test',secure=True)
 monkeypatch.setenv('STORAGE_BACKEND','cloudinary')
 assets={}
 def upload(path,**options):
  assert options['resource_type']=='raw' and options['type']=='authenticated'
  assets[options['public_id']]=Path(path).read_bytes()
  Path(path).unlink() # Simulate a fresh host immediately after every upload.
  return {'public_id':options['public_id']}
 def destroy(key,**options):assets.pop(key,None);return {'result':'ok'}
 def stream(method,url,**options):
  key=url.split('/s--',1)[1].split('/',1)[1]
  if key.startswith('v1/'):key=key[3:]
  class Context:
   def __enter__(self):return httpx.Response(200 if key in assets else 404,content=assets.get(key,b''),request=httpx.Request('GET',url))
   def __exit__(self,*args):pass
  return Context()
 monkeypatch.setattr(cloudinary.uploader,'upload',upload)
 monkeypatch.setattr(cloudinary.uploader,'destroy',destroy)
 monkeypatch.setattr(storage.httpx,'stream',stream)
