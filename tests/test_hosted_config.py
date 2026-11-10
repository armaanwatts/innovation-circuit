from app.hosted_config import configure_hosted_defaults

def test_existing_resend_smtp_key_uses_https_on_render():
 env={'RENDER_EXTERNAL_URL':'https://test.onrender.com','SMTP_HOST':'smtp.resend.com','SMTP_PASSWORD':'re_test_not_a_real_key','EMAIL_BACKEND':'smtp'}
 configure_hosted_defaults(env)
 assert env['EMAIL_BACKEND']=='resend' and env['RESEND_API_KEY']=='re_test_not_a_real_key'
 assert env['AUTO_DRAIN_OUTBOX']=='true'

def test_other_smtp_credentials_and_local_settings_are_not_reused():
 env={'RENDER_EXTERNAL_URL':'https://test.onrender.com','SMTP_HOST':'smtp.example.com','SMTP_PASSWORD':'private-test-value','EMAIL_BACKEND':'smtp'}
 configure_hosted_defaults(env)
 assert 'RESEND_API_KEY' not in env and env['EMAIL_BACKEND']=='smtp'
 local={'SMTP_HOST':'smtp.resend.com','SMTP_PASSWORD':'re_local_test','EMAIL_BACKEND':'smtp'}
 configure_hosted_defaults(local)
 assert local['EMAIL_BACKEND']=='smtp' and 'RESEND_API_KEY' not in local


def test_explicit_resend_api_key_is_preserved():
 env={'RENDER_EXTERNAL_URL':'https://test.onrender.com','SMTP_HOST':'smtp.resend.com','SMTP_PASSWORD':'re_old_test','RESEND_API_KEY':'re_explicit_test'}
 configure_hosted_defaults(env)
 assert env['RESEND_API_KEY']=='re_explicit_test'


def test_startup_retries_existing_outbox_without_sending_test_mail(monkeypatch):
 import threading
 from fastapi.testclient import TestClient
 from app.main import app
 from app import jobs
 called=threading.Event()
 monkeypatch.setenv('AUTO_DRAIN_OUTBOX','true')
 monkeypatch.setattr(jobs,'process_queue',lambda:(called.set() or {'processed':0}))
 with TestClient(app) as client:
  assert client.get('/api/health').status_code==200
  assert called.wait(2)
