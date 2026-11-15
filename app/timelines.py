"""Date-precision-aware timelines. Legacy text is rendered, never rewritten."""
import re,html,json,calendar
from datetime import date
from fastapi import HTTPException
from .core import new_id
from .richtext import clean_story,render_story

def clean_date(value):
 if not isinstance(value,str):raise HTTPException(422,'Date must be text')
 if not value:return ''
 if not re.fullmatch(r'\d{4}(?:-\d{2}(?:-\d{2})?)?',value):raise HTTPException(422,'Use YYYY, YYYY-MM or YYYY-MM-DD for dates')
 try:date.fromisoformat(value+('-01-01' if len(value)==4 else '-01' if len(value)==7 else ''))
 except ValueError:raise HTTPException(422,'Invalid calendar date')
 return value

def label(value):
 if not value:return 'Date not specified'
 parts=value.split('-');year=int(parts[0])
 if len(parts)==1:return str(year)
 month=calendar.month_abbr[int(parts[1])]
 return (str(int(parts[2]))+' ' if len(parts)==3 else '')+month+' '+str(year)

def clean_entries(values):
 from .cms import secure_url
 if not isinstance(values,list) or len(values)>60:raise HTTPException(422,'Maximum 60 timeline entries')
 result=[];seen=set()
 for x in values:
  if not isinstance(x,dict):raise HTTPException(422,'Invalid timeline entry')
  id=x.get('id') or new_id()
  if not isinstance(id,str) or not re.fullmatch(r'[A-Za-z0-9-]{1,64}',id) or id in seen:raise HTTPException(422,'Invalid timeline identifier')
  seen.add(id);row={'id':id,'date':clean_date(x.get('date',''))}
  for key,limit in [('title',180),('description',4000),('url',2000)]:
   value=x.get(key,'')
   if not isinstance(value,str) or len(value)>limit:raise HTTPException(422,'Invalid timeline '+key)
   row[key]=secure_url(value.strip()) if key=='url' else clean_story(value.strip()) if key=='description' else value.strip()
  if not row['title']:raise HTTPException(422,'Add a timeline entry title')
  result.append(row)
 if len(json.dumps(result))>160000:raise HTTPException(422,'Timeline is too large')
 return result

def ordered(entries,reverse=False):
 dated=[x for x in entries if x.get('date')];undated=[x for x in entries if not x.get('date')]
 return sorted(dated,key=lambda x:x['date'],reverse=reverse)+undated

def render(entries,reverse=False):
 from .community import E
 body='<ol class="ic-timeline">'
 for x in ordered(entries,reverse):
  body+='<li class="ic-timeline-item"><div class="ic-timeline-date">'+('<time datetime="'+E(x['date'])+'">'+E(label(x['date']))+'</time>' if x.get('date') else '<span>Undated</span>')+'</div><article><h3>'+E(x['title'])+'</h3><div class="timeline-description">'+(x.get('_html') or render_story(x.get('description','')))+'</div>'
  if x.get('url'):body+='<a class="timeline-link" href="'+E(x['url'])+'" target="_blank" rel="noopener noreferrer">View details ↗</a>'
  body+='</article></li>'
 return body+'</ol>'

def legacy_progress(value):
 from .project_pages import content
 markup=content(value);blocks=re.findall(r'<p[^>]*>(.*?)</p>',markup,re.S)
 if not blocks or re.sub(r'<p[^>]*>.*?</p>','',markup,flags=re.S).strip():return None
 rows=[]
 months={name.lower():i for i in range(1,13) for name in (calendar.month_name[i],calendar.month_abbr[i])}
 for block in blocks:
  text=html.unescape(re.sub('<[^>]*>','',block)).strip()
  m=re.match(r'^([A-Za-z]+)\.?[,]?\s+(\d{4})\s*[—–]\s*(.+)$',text)
  y=re.match(r'^(\d{4})\s*[—–]\s*(.+)$',text)
  if m and m[1].lower() in months:
   rows.append({'date':m[2]+'-'+str(months[m[1].lower()]).zfill(2),'title':m[3],'_html':''})
  elif y:rows.append({'date':y[1],'title':y[2],'_html':''})
  elif rows:rows[-1]['_html']+='<p>'+block+'</p>'
  else:return None # Unknown prose stays unchanged instead of being guessed.
 return rows or None

def legacy_achievements(value):
 from .project_pages import content
 markup=content(value)
 pattern=r'<p>\s*<strong>(.*?)</strong>\s*</p>|<h[234]>(.*?)</h[234]>'
 matches=list(re.finditer(pattern,markup,re.S))
 if not matches:return '<div class="achievement-prose">'+markup+'</div>'
 body=markup[:matches[0].start()]+'<div class="achievement-highlights">'
 for i,m in enumerate(matches):
  title=m[1] or m[2];end=matches[i+1].start() if i+1<len(matches) else len(markup)
  body+='<article><h3>'+title+'</h3>'+markup[m.end():end]+'</article>'
 return body+'</div>'
