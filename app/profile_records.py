"""Structured profile contributions and achievement evidence, with draft-only uploads."""
import json,re
from fastapi import HTTPException
from sqlalchemy import select
from .models import SiteContent
from .core import new_id
from .richtext import clean_story,render_story

def clean_records(s,data):
 from .cms import secure_url
 from .videos import provider
 result={}
 for key,limit in [('project_entries',50),('achievement_entries',30)]:
  values=data.get(key,[])
  if not isinstance(values,list) or len(values)>limit:raise HTTPException(422,'Too many '+key.replace('_',' '))
  rows=[];seen=set()
  for value in values:
   if not isinstance(value,dict):raise HTTPException(422,'Invalid profile entry')
   id=value.get('id') or new_id()
   if not isinstance(id,str) or not re.fullmatch(r'[a-zA-Z0-9-]{1,64}',id) or id in seen:raise HTTPException(422,'Invalid or duplicated entry identifier')
   seen.add(id);row={'id':id}
   for field,maxlen in [('description',4000)]+([('role',180)] if key=='project_entries' else [('title',180)]):
    text=value.get(field,'')
    if not isinstance(text,str) or len(text)>maxlen:raise HTTPException(422,'Invalid '+field)
    row[field]=clean_story(text.strip()) if field=='description' else text.strip()
   if key=='project_entries':
    project_id=value.get('project_id','');project=s.get(SiteContent,project_id) if isinstance(project_id,str) else None
    if not project or project.kind!='project':raise HTTPException(422,'Select an existing internal project')
    if project.id in {p['project_id'] for p in rows}:raise HTTPException(422,'This project is already linked')
    row['project_id']=project.id
   else:
    from .timelines import clean_date
    row['date']=clean_date(value.get('date',''))
    if not row['title']:raise HTTPException(422,'Add an achievement title')
    links=value.get('links',[]);videos=value.get('video_urls',[])
    if not isinstance(links,list) or len(links)>10 or not isinstance(videos,list) or len(videos)>6:raise HTTPException(422,'Too many evidence links')
    row['links']=[];row['video_urls']=[]
    for link in links:
     if not isinstance(link,dict) or not isinstance(link.get('label',''),str) or len(link.get('label',''))>120 or not isinstance(link.get('url'),str) or len(link['url'])>2000:raise HTTPException(422,'Invalid evidence link')

     if not link['url'].strip():raise HTTPException(422,'Evidence link must be an HTTPS URL')
     row['links'].append({'url':secure_url(link['url']),'label':link.get('label') or 'View supporting post'})
    for url in videos:
     if not isinstance(url,str) or not url.strip() or len(url)>2000:raise HTTPException(422,'Invalid video URL')
     row['video_urls'].append(provider(url)['url'])
   rows.append(row)
  result[key]=rows
 if len(json.dumps(result))>140000:raise HTTPException(422,'Profile entries are too large')
 return result

def media_names(data):
 return [data.get('image'),data.get('logo')]+[data.get('achievement_images',{}).get(a['id']) for a in data.get('achievement_entries',[])]

def public_records(s,data):
 result={**data};projects=[]
 for entry in data.get('project_entries',[]):
  row=s.get(SiteContent,entry['project_id'])
  if row and row.kind=='project' and row.status=='published' and json.loads(row.published_json or '{}').get('consent'):projects.append(entry)
 result['project_entries']=projects
 result.pop('achievement_images',None) # Filenames stay behind the media route.
 return result

def render_records(data,projects):
 from .community import E
 from .videos import provider
 by_id={p['id']:p for p in projects};body=''
 linked=[(entry,by_id[entry['project_id']]) for entry in data.get('project_entries',[]) if entry.get('project_id') in by_id]
 if linked:
  body+='<section class="text"><h2>Projects</h2><div class="profile-records">'
  for entry,p in linked:
   body+='<article class="profile-record"><h3><a href="'+E(p['page_url'])+'">'+E(p['title'])+' ↗</a></h3>'
   if entry.get('role'):body+='<p class="eyebrow">'+E(entry['role'])+'</p>'
   body+='<div>'+render_story(entry.get('description') or p.get('summary') or p.get('description_excerpt',''))+'</div></article>'
  body+='</div></section>'
 if data.get('achievement_entries'):
  body+='<section class="text"><h2>Achievements</h2><div class="profile-records">'
  from .timelines import ordered,label
  body=body.removesuffix('<div class="profile-records">')+'<div class="profile-records profile-achievement-timeline">'
  for entry in ordered(data['achievement_entries'],True):
   body+='<article class="profile-record">'+('<time datetime="'+E(entry['date'])+'">'+E(label(entry['date']))+'</time>' if entry.get('date') else '')+'<h3>'+E(entry['title'])+'</h3><div>'+render_story(entry.get('description',''))+'</div>'
   url=entry.get('image_url')
   if url:body+='<a href="'+E(url)+'" target="_blank" rel="noopener"><img class="achievement-photo" loading="lazy" src="'+E(url)+'" alt="'+E(entry['title'])+'"></a>'
   for url in entry.get('video_urls',[]):
    video={**provider(url),'source':url,'title':'Supporting video — '+entry['title'],'aspect':provider(url).get('aspect','16/9')}
    body+='<div class="achievement-video" data-video="'+E(json.dumps(video))+'"></div>'
   if entry.get('links'):body+='<div class="links">'+''.join('<a href="'+E(link['url'])+'" target="_blank" rel="noopener noreferrer">'+E(link['label'])+' ↗</a>' for link in entry['links'])+'</div>'
   body+='</article>'
  body+='</div></section>'
 return body
