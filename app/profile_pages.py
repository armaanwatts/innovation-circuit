"""Public member profiles reuse approved content and established media permissions."""
import re
from .richtext import story_plaintext

def social_icon(key):
 shapes={
  'instagram':'<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r=".7" fill="currentColor"/>',
  'linkedin':'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 10v7m0-10v.1M11 17v-7m0 3c0-4 6-4 6 0v4"/>',
  'github':'<path d="M9 19c-4 1-4-2-5-2m10 4v-4c0-1 .3-2 1-2 4-.5 5-2.5 5-5 0-1.5-.5-2.5-1.5-3.5.2-1 .2-2-.3-3-2 0-3 1-3.5 1.5a13 13 0 0 0-6 0C8 4.5 7 3.5 5 3.5c-.5 1-.5 2-.3 3C3.5 7.5 3 8.5 3 10c0 2.5 1 4.5 5 5 .7 0 1 1 1 2v4"/>',
  'portfolio':'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c5 5 5 13 0 18-5-5-5-13 0-18"/>',
  'email':'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 6 9 7 9-7"/>'}
 return '<svg class="person-social-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'+shapes[key]+'</svg>'

def experience_cards(value):
 """Group legacy paragraph headings without changing saved content."""
 import html
 from .project_pages import content
 from .community import E
 markup=content(value)
 blocks=list(re.finditer(r'<p[^>]*>(.*?)</p>',markup,re.S))
 if not blocks or re.sub(r'<p[^>]*>.*?</p>','',markup,flags=re.S).strip():
  return '<div class="experience-prose">'+markup+'</div>'
 entries=[]
 for block in blocks:
  text=html.unescape(re.sub(r'<[^>]*>','',block[1])).strip()
  heading=bool(text and len(text)<=120 and not re.search(r'[.!?]$',text) and ('|' in text or ' — ' in text or len(text)<=55))
  if heading:entries.append([text,''])
  elif entries:entries[-1][1]+=block[0]
  else:return '<div class="experience-prose">'+markup+'</div>'
 if not entries:return '<div class="experience-prose">'+markup+'</div>'
 result='<p class="experience-scroll-hint">Scroll sideways to explore experience <span aria-hidden="true">↔</span></p><div class="person-experience-list" tabindex="0" role="region" aria-label="Experience cards, scroll horizontally">'
 for title,description in entries:
  role,separator,meta=title.partition('|')
  role,dash,organization=role.strip().partition(' — ')
  result+='<article class="person-experience-card"><div class="experience-marker" aria-hidden="true"></div><div class="experience-card-heading"><div><h3>'+E(role.strip())+'</h3>'
  if organization:result+='<p class="experience-organization">'+E(organization.strip())+'</p>'
  result+='</div>'
  if meta:result+='<span class="experience-period">'+E(meta.strip())+'</span>'
  result+='</div><div class="experience-description">'+description+'</div></article>'
 return result+'</div>'

def render(d):
 from .community import E,page,public_entries,card
 from .profile_records import render_records
 from .project_pages import content
 public_projects=public_entries(kind='project');sections=[]
 if d.get('bio'):sections.append(('about','About',content(d['bio'])))
 if d.get('skills'):
  skills=[x.strip() for x in re.split(r'[,;\n]',story_plaintext(d['skills'])) if x.strip()]
  sections.append(('skills','Skills & interests','<div class="person-skill-tags">'+''.join('<span>'+E(x)+'</span>' for x in skills)+'</div>'))
 project_body=render_records({**d,'achievement_entries':[]},public_projects)
 if d.get('projects'):project_body+='<div class="profile-prose">'+content(d['projects'])+'</div>'
 linked={x.get('project_id') for x in d.get('project_entries',[])}
 contributions=[p for p in public_projects if (d.get('id') in p.get('team_ids',[]) or d['slug'] in p.get('team',[])) and p['id'] not in linked]
 if contributions:
  project_body+='<div class="profile-project-list">'+''.join('<a class="profile-project-card" href="'+E(p['page_url'])+'">'+('<img loading="lazy" src="'+E(p['image_url'])+'" alt="'+E(p['title'])+'">' if p.get('image_url') else '<span class="profile-project-initial" aria-hidden="true">✳</span>')+'<div><small>'+E(p.get('status','Project'))+'</small><h3>'+E(p['title'])+'</h3><p>'+E(p.get('summary') or p.get('description_excerpt',''))+'</p><span>Explore project ↗</span></div></a>' for p in contributions)+'</div>'
 if project_body:sections.append(('projects','Projects & contributions',project_body))
 achievements=render_records({**d,'project_entries':[]},public_projects)
 if d.get('achievements'):
  from .timelines import legacy_achievements
  achievements+=('<details class="timeline-notes"><summary>Additional achievement notes</summary>'+legacy_achievements(d['achievements'])+'</details>' if d.get('achievement_entries') else legacy_achievements(d['achievements']))
 if achievements:sections.append(('achievements','Achievements',achievements))
 if d.get('experience'):sections.append(('experience','Experience',experience_cards(d['experience'])))
 if d.get('events'):sections.append(('events','Events & activities','<div class="profile-event-links">'+''.join('<a href="/events#/event/'+E(x['slug'])+'">'+E(x['title'])+' <span>View event ↗</span></a>' for x in d['events'])+'</div>'))
 gallery=public_entries(kind='gallery',target='person:'+d['slug'])
 if gallery:sections.append(('gallery','Gallery','<div class="grid">'+''.join(card(x) for x in gallery)+'</div>'))
 body='<div class="person-shell"><a class="person-back" href="/people">← All people</a><section class="person-hero">'
 if d.get('image_url'):body+='<img class="person-photo" src="'+E(d['image_url'])+'" alt="Portrait of '+E(d['name'])+'" fetchpriority="high">'
 else:body+='<div class="person-initials" aria-hidden="true">'+E(''.join(x[0] for x in d['name'].split()[:2]))+'</div>'
 body+='<div class="person-intro"><p class="eyebrow">'+E((d.get('category') or 'Community').replace('-',' ').title())+'</p><h1>'+E(d['name'])+'</h1><p class="person-handle">@'+E(d.get('username') or d['slug'])+'</p>'
 if d.get('position'):body+='<p class="person-position">'+E(d['position'])+'</p>'
 if d.get('degree'):body+='<p class="person-degree">'+E(d['degree'])+'</p>'
 if d.get('summary'):body+='<p class="person-summary">'+E(d['summary'])+'</p>'
 if d.get('roles'):body+='<div class="person-roles">'+''.join('<span>'+E(x)+'</span>' for x in d['roles'])+'</div>'
 contacts=''.join('<a href="'+E(d[key])+'" target="_blank" rel="noopener noreferrer">'+social_icon(key)+'<span>'+label+'</span></a>' for key,label in [('instagram','Instagram'),('linkedin','LinkedIn'),('github','GitHub'),('portfolio','Portfolio')] if d.get(key))
 if d.get('public_email'):contacts+='<a href="mailto:'+E(d['public_email'])+'">'+social_icon('email')+'<span>Email</span></a>'
 if contacts:body+='<div class="person-contact-links">'+contacts+'</div>'
 if d.get('state')=='former':body+='<span class="person-former">Former member</span>'
 body+='</div></section><div class="person-layout"><aside class="person-sidebar"><p class="eyebrow">ON THIS PROFILE</p><nav aria-label="Profile sections">'+''.join('<a href="#person-'+key+'">'+label+'</a>' for key,label,_ in sections)+'</nav>'
 for key,label in [('division','Division'),('department','Academic department')]:
  if d.get(key):body+='<div class="person-fact"><small>'+label+'</small><p>'+E(d[key])+'</p></div>'
 body+='</aside><div class="person-content">'
 for key,label,markup in sections:
  # Structured record headings are supplied by this page, avoiding duplicates.
  markup=markup.replace('<section class="text"><h2>Projects</h2>','<section class="profile-structured">').replace('<section class="text"><h2>Achievements</h2>','<section class="profile-structured">')
  body+='<section id="person-'+key+'" class="person-section"><h2>'+label+'</h2><div class="person-section-body">'+markup+'</div></section>'
 body+='</div></div></div>'
 response=page(d['name'],body);response.body=response.body.replace(b'</head>',b'<link rel="stylesheet" href="/site-assets/timelines.css?v=20261115-1"><link rel="stylesheet" href="/site-assets/profile-page.css?v=20261115-horizontal"></head>').replace(b'<body>',b'<body class="person-page">');response.headers['content-length']=str(len(response.body));return response
