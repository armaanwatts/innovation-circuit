"""Aurora-themed, Gmail-friendly, transactional email templates.

Important: clients like Gmail remove scripts and do not execute the provided
HTML/SVG logo. The exact logo is browser-rendered into an animated GIF and
attached as an inline CID image by core.email_send; no remote fetch required.
No recipient-supplied HTML, script, remote fonts or tracking pixels are used.
"""
import html
import re
from urllib.parse import urlsplit

BG = '#101215'
PANEL = '#171c24'
CARD = '#1c222d'
WHITE = '#f2f0ea'
MUTED = '#a9b6c3'
AQUA = '#5eead4'
CID = 'ic-logo@theinnovationcircle.online'


def safe(v) -> str:
    return html.escape(str(v), quote=True)


def _link(url: str, label: str) -> str:
    url = url.strip()
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return safe(label)
    return '<a href="'+safe(url)+'" style="color:#82eadb;text-decoration:underline;overflow-wrap:anywhere">'+safe(label)+'</a>'


def _paragraph(txt: str) -> str:
    chunks = re.split(r'(https?://[^\s<>]+)', txt)
    body = ''.join(_link(p,p) if p.startswith(('http://','https://')) else safe(p) for p in chunks)
    return '<p style="font-family:Arial,Helvetica,sans-serif;margin:0 0 19px;color:#d3dce6;font-size:14px;line-height:1.8;overflow-wrap:anywhere">'+body.replace('\n','<br>')+'</p>'


def _rows(lines: list[str]) -> str:
    result=[]
    for line in lines:
        if ':' not in line:continue
        key,value=line.split(':',1)
        if len(key)>40:continue
        result.append('<tr><td style="padding:10px 11px 10px 0;border-bottom:1px solid #313c47;color:#90a8b6;font-family:Arial,Helvetica,sans-serif;font-size:12px;vertical-align:top;width:112px">'+safe(key.strip())+'</td><td style="padding:10px 0;border-bottom:1px solid #313c47;color:#ecf8f7;font-family:Arial,Helvetica,sans-serif;font-weight:bold;font-size:13px;line-height:1.5;overflow-wrap:anywhere">'+safe(value.strip())+'</td></tr>')
    return '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="border-collapse:collapse">'+''.join(result)+'</table>'


def _shell(eyebrow: str, headline: str, preheader: str, content: str) -> str:
    """Small inlined table layout: stable in Gmail/Outlook + animated CID GIF logo."""
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{safe(headline)}</title></head>
<body style="margin:0;padding:0;background:#101215;color:#f2f0ea;font-family:Arial,Helvetica,sans-serif">
<div style="display:none;font-size:1px;line-height:1px;color:#101215;max-height:0;max-width:0;opacity:0;overflow:hidden">{safe(preheader)}</div>
<table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="background-color:#101215;border-collapse:collapse"><tr><td align="center" style="padding:22px 10px 45px">
<table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="max-width:600px;border-collapse:separate;background:#171c24;border:1px solid #35434b;border-radius:20px;overflow:hidden">
<tr><td align="center" bgcolor="#101215" style="background-color:#101215;padding:0;text-align:center">
<img src="cid:{CID}" width="600" height="280" alt="Innovation Circuit — Ideas find their people" style="display:block;width:100%;max-width:600px;height:auto;color:#f2f0ea;font-family:Georgia,serif;font-size:20px;text-align:center;border:0" />
<div style="padding:0 24px 22px;color:#bfcfca;font-size:11px;font-weight:bold;letter-spacing:2px;text-transform:uppercase">University of York, Mumbai</div>
</td></tr>
<tr><td style="height:3px;background:#5eead4;font-size:1px;line-height:3px">&nbsp;</td></tr>
<tr><td style="padding:33px 34px 14px;background-color:#171c24">
<div style="font-family:Arial,Helvetica,sans-serif;color:#79ded2;font-weight:bold;font-size:10px;letter-spacing:2.4px;text-transform:uppercase;margin:0 0 16px">{safe(eyebrow)}</div>
<h1 style="font-family:Georgia,'Times New Roman',serif;font-weight:normal;color:#f2f0ea;font-size:31px;line-height:1.24;margin:0 0 26px">{safe(headline)}</h1>
{content}
</td></tr>
<tr><td style="padding:22px 34px 28px;border-top:1px solid #34404a;background:#14191f;font-family:Arial,Helvetica,sans-serif;color:#99aaae;font-size:11px;line-height:1.85">
<span style="color:#deece8;font-weight:bold">The Innovation Circuit</span> · University of York, Mumbai<br>
Ideas find their people. &nbsp; Discover · Discuss · Build.<br>
This is an event-related email. Keep private codes and links secure.</td></tr>
</table><div style="max-width:600px;text-align:center;color:#788d93;font-size:10px;line-height:1.8;padding:18px 12px">Student-led. Tech-backed. Innovation in every field.</div>
</td></tr></table></body></html>'''


def _button(url: str, title: str) -> str:
    parsed=urlsplit(url)
    if parsed.scheme not in ('http','https') or not parsed.netloc:
        return ''
    if parsed.hostname in ('localhost','127.0.0.1','0.0.0.0','::1'):
        # Do not encourage guests to click private loopback addresses.
        return '<p style="padding:13px 16px;background:#402b23;color:#fff0dd;font-size:12px;line-height:1.6;border-radius:8px">Your registration link is not yet publicly accessible. Ask the organiser for a live HTTPS invitation link.</p>'
    return ('<table role="presentation" cellpadding="0" cellspacing="0" style="margin:26px 0 20px"><tr><td align="center" bgcolor="#23685f" style="border-radius:9px;background-color:#23685f;padding:16px 24px">'
            '<a style="color:#ffffff;text-decoration:none;font-family:Arial,Helvetica,sans-serif;font-weight:bold;font-size:14px" href="'+safe(url)+'">'+safe(title)+' &rarr;</a></td></tr></table>'
            '<p style="color:#91a5a9;font-size:11px;line-height:1.7;overflow-wrap:anywhere">Button not opening? Copy this link:<br>'+_link(url,url)+'</p>')


def ticket_email_parts(body):
    """Only internally generated persistent ticket markers become QR attachments."""
    m=re.search(r'^TICKET_QR: (IC-EVENT-TICKET:v2:(IC-[A-F0-9]{12}):[A-Za-z0-9_-]{43})$',body,re.M)
    if not m:return body,None,None
    import io,qrcode
    image=qrcode.make(m.group(1),box_size=7,border=4);buf=io.BytesIO();image.save(buf,format='PNG')
    return (body[:m.start()]+body[m.end():]).strip(),buf.getvalue(),m.group(2)


def render_html_email(subject: str, body: str) -> str:
    """Render HTML from trusted plain-text transactional message, safely escaped."""
    clean_body,qr,reference=ticket_email_parts(body)
    if qr:
        content=''.join(_paragraph(p.strip()) for p in re.split(r'\n\s*\n',clean_body) if p.strip())
        content+='<div style="text-align:center;background:white;padding:20px;border-radius:12px;margin:20px 0"><img src="cid:ic-ticket-qr" width="280" alt="Your event admission QR code" style="display:block;margin:0 auto;max-width:100%;height:auto" /></div><p style="color:#d3dce6">The QR is also attached as '+safe(reference)+'.png. Save it for check-in.</p>'
        return _shell('Your event ticket','Keep your QR ready.',subject,content)
    s=subject.lower()
    m=re.search(r'\bverification code is\s+(\d{6})\b',body,re.I)
    if m:
        code=m.group(1)
        task='access your ticket' if 'retrieve' in body.lower() else 'verify your email address'
        content=(f'<p style="color:#d4dfe4;font-size:14px;line-height:1.75;margin:0 0 22px">Use this one-time code to {task}.</p>'
                 '<table role="presentation" cellpadding="0" cellspacing="0" width="100%"><tr><td align="center" bgcolor="#202d32" style="padding:29px 10px;border:1px solid #477773;border-radius:13px;background:#202d32">'
                 '<div style="font-family:Arial,Helvetica,sans-serif;font-size:37px;letter-spacing:8px;font-weight:bold;color:#e8fffc">'+safe(code)+'</div>'
                 '<div style="color:#a5c9c4;font-size:12px;margin-top:12px">Valid for 10 minutes · One-time use</div></td></tr></table>'
                 '<p style="margin:22px 0 0;color:#a3b5ba;font-size:12px;line-height:1.8">If you didn’t request this code, you can safely ignore this email. Innovation Circuit staff will never ask you to share it.</p>')
        return _shell('Secure verification', 'Your verification code', 'Your one-time Innovation Circuit code is ready.',content)

    if 'a special invitation' in s or 'your private registration link' in body.lower():
        parts=body.split('\n\n')
        greeting=parts[0] if parts else 'Hello,'
        opening=parts[1] if len(parts)>1 else 'You are warmly invited.'
        info=re.search(r'YOUR EVENT DETAILS\n(.*?)(?:\n\n|$)',body,re.S)
        instructions=re.search(r'IMPORTANT INFORMATION\n(.*?)(?:\n\n|$)',body,re.S)
        url=re.search(r'YOUR PRIVATE REGISTRATION LINK\n(https?://\S+)',body)
        title=re.search(r'(?m)^Event:\s*(.+)$',body)
        heading=title.group(1).strip() if title else 'A gathering for curious minds.'
        content=_paragraph(greeting)+_paragraph(opening)
        content+='<div style="margin:22px 0 15px;color:#79ded2;font-size:10px;font-weight:bold;letter-spacing:2px">YOUR SESSION AT A GLANCE</div>'
        if info:
            content+='<div style="background:#202831;border:1px solid #354852;padding:11px 16px;border-radius:12px;margin-bottom:22px">'+_rows(info.group(1).splitlines())+'</div>'
        if instructions:
            content+='<div style="padding:14px 18px;border-left:3px solid #5eead4;background:#1d2b30;margin:0 0 20px"><div style="font-size:11px;font-weight:bold;color:#83e8da;margin:0 0 9px">A LITTLE NOTE FOR YOU</div>'+_paragraph(instructions.group(1))+'</div>'
        if url:content+=_button(url.group(1),'Accept your invitation')
        tail=re.search(r'(This invitation is reserved for .*?)(?:\n\nWarm regards,|$)',body,re.S)
        if tail:content+=_paragraph(tail.group(1))
        end=body.split('Warm regards,',1)
        if len(end)>1:
            content+='<div style="margin-top:23px;border-top:1px solid #33404a;padding-top:19px">'+_paragraph('Warm regards,\n'+end[-1].strip())+'</div>'
        return _shell('An invitation, personally for you',heading,'A warm conversation, new perspectives and ideas await.',content)

    if 'certificate' in s:
        eyebrow,heading='A milestone to remember','Your certificate is ready.'
    elif 'registration' in s or 'payment' in s:
        eyebrow,heading='Your event journey','Your event update.'
    elif 'reminder' in s:
        eyebrow,heading='The countdown begins','See you soon.'
    else:
        eyebrow,heading='A note from the team','A message for you.'
    content=''.join(_paragraph(p.strip()) for p in re.split(r'\n\s*\n',body.strip()) if p.strip())
    return _shell(eyebrow,heading,subject,content)
