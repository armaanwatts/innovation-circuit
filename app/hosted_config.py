"""Hosted defaults and a safe migration from Resend SMTP credentials to HTTPS."""
def configure_hosted_defaults(env):
 if not env.get('RENDER_EXTERNAL_URL'):return
 host=env.get('SMTP_HOST','').strip().lower().rstrip('.')
 if host=='smtp.resend.com':
  # Resend documents its SMTP password as the same API key used by HTTPS.
  existing=env.get('RESEND_API_KEY','').strip()
  legacy=env.get('SMTP_PASSWORD','').strip()
  if not existing and legacy.startswith('re_'):env['RESEND_API_KEY']=legacy
  env['EMAIL_BACKEND']='resend'
 env.setdefault('EMAIL_BACKEND','resend')
 env.setdefault('STORAGE_BACKEND','cloudinary')
 env.setdefault('AUTO_DRAIN_OUTBOX','true')
