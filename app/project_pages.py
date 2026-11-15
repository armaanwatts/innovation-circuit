"""Published project case studies and explicit, stable team credits."""
import json,re,html
from sqlalchemy import select
from .models import SiteContent,PersonIdentity
from .richtext import render_story,RICH_PREFIX

def credits(s,ids):
 result=[]
 for id in ids:
  row=s.get(SiteContent,id)
  if not row or row.kind!='person':continue
  data=json.loads(row.draft_json or '{}')
  result.append({'id':id,'name':data.get('name',''),'position':data.get('position','')})
 return result

def public_team(s,data):
 snapshots={x['id']:x for x in data.get('team_credits',[]) if isinstance(x,dict) and x.get('id')}
 result=[];portraits=None
 ids=list(data.get('team_ids',[]))
 for r in s.scalars(select(SiteContent).where(SiteContent.kind=='person',SiteContent.slug.in_(data.get('team',[])))).all():
  if r.id not in ids:ids.append(r.id)
 for id in ids:
  row=s.get(SiteContent,id)
  if not row or row.kind!='person':continue
  d=json.loads(row.published_json or '{}')
  if row.status=='published' and d.get('consent'):
   result.append({'id':id,'name':d.get('name',''),'position':d.get('position',''),'username':d.get('username') or row.slug,'page_url':'/people/'+row.slug,'image_url':'/community-media/'+id+'/'+d['image'] if d.get('image') else d.get('photo_url',''),'published':True})
  elif id in snapshots:
   x=snapshots[id]
   from .gallery_feed import roster
   if portraits is None:portraits={p.get('slug'):p.get('photo_url','') for p in roster()}
   portrait=portraits.get(row.slug,'')
   if portrait.startswith('data:image/'):portrait='/gallery-source/people/'+row.slug
   result.append({'id':id,'name':x.get('name',''),'position':x.get('position',''),'published':False,'image_url':portrait,'page_url':''})
 return result

def content(value):
 """Keep rich text intact; make legacy paragraphs and dash lists readable."""
 value=value or ''
 if value.startswith(RICH_PREFIX):return render_story(value)
 blocks=re.split(r'\n\s*\n',value.strip());out=[]
 for block in blocks:
  lines=[x.strip() for x in block.splitlines() if x.strip()]
  if not lines:continue
  if all(re.match(r'^(?:[-•*]|\d+[.)])\s+',line) for line in lines):
   out.append('<ul>'+''.join('<li>'+html.escape(re.sub(r'^(?:[-•*]|\d+[.)])\s+','',line))+'</li>' for line in lines)+'</ul>')
  else:out.append('<p>'+''.join(('<br>' if i else '')+html.escape(line) for i,line in enumerate(lines))+'</p>')
 return ''.join(out)

def render(d):
 from .community import E,page,public_entries
 sections=[(key,label) for key,label in [('description','The story'),('problem','The challenge'),('solution','The solution'),('objectives','Objectives'),('features','What it does'),('achievements','Achievements'),('milestones','Progress'),('opportunities','What’s next')] if d.get(key) or key=='achievements' and d.get('project_achievements') or key=='milestones' and d.get('milestone_entries')]
 body='<div class="project-shell"><a class="project-back" href="/projects">← All projects</a><section class="project-hero"><div><div class="project-kickers"><span class="project-status">'+E(d.get('status') or 'Project')+'</span>'+('<span>'+E(d['division'])+'</span>' if d.get('division') else '')+'</div><h1>'+E(d['title'])+'</h1><p class="project-summary">'+E(d.get('summary',''))+'</p><div class="project-actions">'
 for key,label in [('url','Visit live project ↗'),('github','View source ↗')]:
  if d.get(key):body+='<a class="project-button '+('primary' if key=='url' else '')+'" href="'+E(d[key])+'" rel="noopener noreferrer" target="_blank">'+label+'</a>'
 body+='</div></div>'
 if d.get('logo_url'):body+='<img class="project-logo" src="'+E(d['logo_url'])+'" alt="'+E(d['title'])+' logo">'
 body+='</section>'
 if d.get('image_url'):body+='<figure class="project-cover"><a data-project-image href="'+E(d['image_url'])+'" data-caption="'+E(d['title'])+'"><img src="'+E(d['image_url'])+'" alt="'+E(d['title'])+' — project overview" fetchpriority="high"></a><figcaption>Project overview <span>Open full image ↗</span></figcaption></figure>'
 body+='<div class="project-layout"><aside class="project-sidebar"><p class="eyebrow">IN THIS PROJECT</p><nav aria-label="Project sections">'+''.join('<a href="#project-'+key+'">'+label+'</a>' for key,label in sections)+'<a href="#project-team">The team</a>'
 if d.get('project_gallery'):body+='<a href="#project-gallery">Screenshots</a>'
 body+='</nav>'
 if d.get('mentor'):body+='<div class="project-fact"><small>Faculty mentor</small><p>'+E(d['mentor'])+'</p></div>'
 body+='</aside><article class="project-story">'
 for key,label in sections:
  from .timelines import render as timeline,legacy_progress,legacy_achievements
  records=d.get('project_achievements' if key=='achievements' else 'milestone_entries' if key=='milestones' else '_none',[])
  if records:
   section_body=timeline(records,key=='achievements')
   if d.get(key):section_body+='<details class="timeline-notes"><summary>Additional notes</summary>'+content(d[key])+'</details>'
  elif key=='milestones' and legacy_progress(d.get(key,'')):section_body=timeline(legacy_progress(d[key]))
  elif key=='achievements':section_body=legacy_achievements(d.get(key,''))
  else:section_body=content(d.get(key,''))
  body+='<section id="project-'+key+'" class="project-section '+('project-highlight' if key in ('problem','solution') else '')+'"><p class="eyebrow">'+E(label)+'</p><h2>'+E({'description':'How it came together','problem':'The challenge','solution':'Built to make a difference','objectives':'What we set out to do','features':'Inside the project','milestones':'From idea to reality','opportunities':'Where it goes next'}.get(key,label))+'</h2><div class="project-prose">'+section_body+'</div></section>'
 if d.get('technologies'):
  body+='<section class="project-section"><p class="eyebrow">TOOLS & CAPABILITIES</p><h2>Behind the build</h2><div class="project-tags">'+''.join('<span>'+E(x.strip().lstrip('-• '))+'</span>' for x in d['technologies'].splitlines() if x.strip())+'</div></section>'
 if d.get('team_members') or d.get('contributors'):
  body+='<section id="project-team" class="project-section"><p class="eyebrow">THE PEOPLE BEHIND IT</p><h2>Meet the team</h2>'
  if d.get('contributors'):body+='<p class="project-contributors">'+E(d['contributors'])+'</p>'
  body+='<div class="project-team-grid">'
  for person in d.get('team_members',[]):
   link=person.get('page_url');tag='a' if link else 'div';body+='<'+tag+' class="project-person"'+(' href="'+E(link)+'" aria-label="'+E(person['name']+' · @'+person.get('username',''))+'"' if link else '')+'>'
   if person.get('image_url'):body+='<img loading="lazy" src="'+E(person['image_url'])+'" alt="Portrait of '+E(person['name'])+'">'
   else:body+='<span class="project-avatar" aria-hidden="true">'+E(''.join(x[0] for x in person['name'].split()[:2]))+'</span>'
   body+='<div><h3>'+E(person['name'])+'</h3><p>'+E(person.get('position',''))+'</p>'
   if link:body+='<span class="project-profile-link">'+E(person['name'])+' · @'+E(person.get('username',''))+' ↗</span>'
   else:body+='<small>Project contributor · profile not published</small>'
   body+='</div></'+tag+'>'
  body+='</div></section>'
 gallery=d.get('project_gallery',[])
 if gallery:
  body+='<section id="project-gallery" class="project-section"><p class="eyebrow">A CLOSER LOOK</p><h2>Project screenshots</h2><div class="project-image-grid">'
  for image in gallery:
   body+='<figure><a data-project-image data-caption="'+E(image.get('caption') or image.get('alt',''))+'" href="'+E(image['image_url'])+'"><img loading="lazy" src="'+E(image['image_url'])+'?w=720" alt="'+E(image.get('alt',''))+'"></a>'+('<figcaption>'+E(image['caption'])+'</figcaption>' if image.get('caption') else '')+'</figure>'
  body+='</div></section>'
 related=public_entries(kind='gallery',target='project:'+d['slug'])
 if related:
  from .community import card
  body+='<section class="project-section"><h2>More from this project</h2><div class="grid">'+''.join(card(x) for x in related)+'</div></section>'
 if d.get('events'):body+='<section class="project-section"><h2>Related events</h2><div class="project-tags">'+''.join('<a href="/events#/event/'+E(e['slug'])+'">'+E(e['title'])+' ↗</a>' for e in d['events'])+'</div></section>'
 body+='</article></div><a class="project-back project-bottom" href="/projects">← Explore more projects</a></div><dialog id="project-lightbox" aria-label="Project image viewer"><button type="button" aria-label="Close image viewer">×</button><img alt=""><p></p></dialog><script defer src="/site-assets/project-page.js?v=20261113-1"></script>'
 response=page(d['title'],body)
 response.body=response.body.replace(b'</head>',b'<link rel="stylesheet" href="/site-assets/project-page.css?v=20261115-timeline"><link rel="stylesheet" href="/site-assets/timelines.css?v=20261115-1"></head>').replace(b'<body>',b'<body class="project-page">')
 response.headers['content-length']=str(len(response.body));return response
