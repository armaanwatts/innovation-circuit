"""Strict event-story HTML subset; legacy descriptions remain literal text.

Every rich description is tagged with RICH_PREFIX. Anything without the prefix
is treated as plain text, preserving existing event data and escaping HTML.
"""
import html
import re
from html.parser import HTMLParser

RICH_PREFIX='ICRICH1:'
MAX_RICH_LENGTH=30000
BLOCK={'p','h1','h2','h3','h4','blockquote','ul','ol','li'}
ALLOWED=BLOCK|{'br','strong','em','u','s','span','a'}
IGNORE={'script','style','svg','math','iframe','object','embed','form','textarea','template','video','audio'}
FONT_MAP={'1':'12','2':'14','3':'16','4':'18','5':'24','6':'30','7':'36'}
SAFE_SIZES={'12','14','16','18','20','24','28','30','32','36'}

class Sanitizer(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True)
  self.out=[]
  self.stack=[]
  self.ignored=0
 def handle_starttag(self,tag,attrs):
  if tag in IGNORE:
   self.ignored+=1;return
  if self.ignored:return
  if tag in ('b','i','div','font','strike'):
   normalized={'b':'strong','i':'em','div':'p','font':'span','strike':'s'}[tag]
  else:normalized=tag
  if normalized not in ALLOWED:return
  attr=dict(attrs)
  safeattrs=''
  if tag=='font':
   pixels=FONT_MAP.get(str(attr.get('size','')))
   if pixels:safeattrs=f' style="font-size:{pixels}px"'
  elif normalized=='span':
   match=re.search(r'(?:^|;)\s*font-size\s*:\s*(12|14|16|18|20|24|28|30|32|36)px\s*(?:;|$)',attr.get('style',''),re.I)
   if match and match.group(1) in SAFE_SIZES:safeattrs=f' style="font-size:{match.group(1)}px"'
  elif normalized=='a':
   link=(attr.get('href') or '').strip()
   if re.match(r'^https?://[^\s<>"\']+$',link,re.I) or re.match(r'^mailto:[^\s<>"\']+@[^\s<>"\']+$',link,re.I):
    safeattrs=' href="'+html.escape(link,quote=True)+'" target="_blank" rel="noopener noreferrer nofollow"'
   else:
    normalized='span'
  if normalized in BLOCK:
   align=re.search(r'(?:^|;)\s*text-align\s*:\s*(left|center|right|justify)\s*(?:;|$)',attr.get('style',''),re.I)
   if align:safeattrs+=' style="text-align:'+align.group(1).lower()+'"'
  self.out.append('<'+normalized+safeattrs+'>')
  if normalized!='br':self.stack.append(normalized)
 def handle_startendtag(self,tag,attrs):
  self.handle_starttag(tag,attrs)
  if tag!='br':self.handle_endtag(tag)
 def handle_endtag(self,tag):
  if tag in IGNORE:
   if self.ignored:self.ignored-=1
   return
  if self.ignored:return
  normalized={'b':'strong','i':'em','div':'p','font':'span','strike':'s'}.get(tag,tag)
  if normalized in self.stack:
   while self.stack:
    opened=self.stack.pop();self.out.append('</'+opened+'>')
    if opened==normalized:break
 def handle_data(self,data):
  if not self.ignored:self.out.append(html.escape(data,quote=False))
 def handle_entityref(self,name):self.handle_data(html.unescape('&'+name+';'))
 def handle_charref(self,name):self.handle_data(html.unescape('&#'+name+';'))
 def handle_comment(self,data):pass
 def clean(self,value):
  self.feed(value)
  self.close()
  while self.stack:self.out.append('</'+self.stack.pop()+'>')
  return ''.join(self.out)

def clean_story(value):
 if not isinstance(value,str):return ''
 if len(value)>MAX_RICH_LENGTH:raise ValueError('Full event description exceeds 30,000 characters')
 if not value.startswith(RICH_PREFIX):return value
 content=Sanitizer().clean(value[len(RICH_PREFIX):])
 if not html.unescape(re.sub(r'<[^>]*>','',content)).strip():return ''
 return RICH_PREFIX+content


def render_story(value):
 value=clean_story(value or '')
 return value[len(RICH_PREFIX):] if value.startswith(RICH_PREFIX) else html.escape(value).replace('\n','<br>')


def story_plaintext(value):
 if not isinstance(value,str):return ''
 if not value.startswith(RICH_PREFIX):return value
 cleaned=clean_story(value)
 text=re.sub(r'</(?:p|h[1-4]|li|blockquote|ul|ol)>|<br\s*/?>',' ',cleaned[len(RICH_PREFIX):],flags=re.I)
 text=re.sub(r'<[^>]*>','',text)
 return re.sub(r'\s+',' ',html.unescape(text)).strip()
