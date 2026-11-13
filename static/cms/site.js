'use strict';
(async()=>{
  const $=(q)=>document.querySelector(q);
  const make=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=String(text);return n};
  let data;
  try{const r=await fetch('/api/site/public',{cache:'no-store'});if(!r.ok)return;data=await r.json()}catch{return}
  const managed=data.managed||{};
  const settings=Object.fromEntries((data.settings||[]).map(x=>[x.key,x.value]));
  for(const [key,selector] of Object.entries({about_lead:'#about .about-lead',about_support:'#about .about-support',projects_intro:'#projects .lead',social_intro:'#social .lead',leadership_intro:'#members .members-description',faculty_intro:'#faculty .members-description'})){
    if(settings[key]!==undefined){const node=$(selector);if(node)node.textContent=settings[key]}
  }
  if(managed.leadership && settings.leadership_intro===undefined){
    const count=(data.leadership||[]).length;const node=$('#members .members-description');
    if(node)node.textContent=count?`${count} people. Different strengths. One shared belief in the power of building together.`:'Leadership profiles will appear here when published.';
  }
  const projs=$('#projects .projects-grid');
  if(projs && managed.project){
    projs.replaceChildren();
    for(const p of (data.project||[]).filter(x=>x.homepage!==false)){
      const card=make('article','project-tile ic-managed-project');
      const top=make('div','project-top'),type=make('span','project-type',p.category||'STUDENT PROJECT');top.append(type,make('span','', '↗'));
      const body=make('div','');body.append(make('span','project-state',p.status||'IN PROGRESS'),make('h3','',p.title||'Project'),make('p','',String(p.summary||p.description_excerpt||p.description||'').slice(0,220)));
      if(p.contributors)body.append(make('p','', 'Team: '+p.contributors));
      if(p.image_url){const image=make('img','project-cover-image');image.src=p.image_url;image.alt=p.title||'Project image';image.loading='lazy';card.append(top,image)}else card.append(top,make('div','project-emblem','✳'));
      if(p.slug){const link=make('a','', 'Explore project ↗');link.href='/projects/'+encodeURIComponent(p.slug);body.append(link)}
      card.append(body);projs.append(card)
    }
    if(!data.project?.length)projs.append(make('p','lead','No projects are currently published.'));
  }
  const stats=data.stat||[];
  if(stats.length){
    const section=make('section','ic-numbers');section.id='numbers';section.setAttribute('aria-label','Innovation Circuit in numbers');
    const eyebrow=make('p','lab','THE CIRCUIT IN NUMBERS'),heading=make('h2','', 'Our journey, in numbers.');
    const grid=make('div','ic-stats-grid');
    for(const entry of stats){const tile=make('article','ic-stat-tile');tile.append(make('div','ic-stat-val',entry.value),make('div','ic-stat-label',entry.label));if(entry.description)tile.append(make('p','ic-stat-desc',entry.description));grid.append(tile)}
    section.append(eyebrow,heading,grid);$('#about')?.after(section)
  }
  if(managed.social && !(data.social||[]).length){
    const socialRoot=$('#social-posts');if(socialRoot)socialRoot.replaceChildren(make('p','lead','New posts will appear here when published.'));
  }
  // The original carousel script already consumes /data/members.json and /data/faculty.json.
})();

(async()=>{
 const make=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n};
 const link=(label,url)=>{const a=make('a',label);a.href=url;return a};
 const section=make('section');section.id='community-highlights';section.style.cssText='max-width:1180px;margin:50px auto;padding:28px';
 const heading=make('h2','People & moments');section.append(heading);
 const nav=make('nav');nav.style.cssText='display:flex;gap:24px;margin:20px 0';nav.append(link('Meet our people ↗','/people'),link('Explore the gallery ↗','/gallery'),link('Projects ↗','/projects'),link('Student stories ↗','/stories'),link('Divisions ↗','/divisions'));section.append(nav);
 (document.querySelector('footer')||document.body.lastElementChild)?.before(section);
 try{const response=await fetch('/api/community?homepage=true');if(!response.ok)return;const entries=await response.json();const grid=make('div');grid.style.cssText='display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:24px';for(const d of entries.slice(0,12)){const tile=link('',['person','project'].includes(d.kind)?(d.page_url||d.url):'/gallery'+(d.event_slug?'?event='+encodeURIComponent(d.event_slug):''));tile.style.cssText='display:block;border:1px solid #8885;border-radius:20px;overflow:hidden;text-decoration:none;color:inherit';if(d.image_url){const img=make('img');img.src=d.image_url;img.alt=d.alt||d.name||'';img.loading='lazy';img.style.cssText='width:100%;height:240px;object-fit:cover';tile.append(img)}const name=make('h3',d.name||d.title);name.style.padding='16px';tile.append(name);grid.append(tile)}section.append(grid)}catch{const note=make('p','Visit our people and gallery pages to explore the community.');section.append(note)}
})();
(async()=>{try{const response=await fetch('/api/community?kind=person');if(!response.ok)return;const rows=await response.json();const profiles=new Map(rows.map(x=>[x.name.trim().toLowerCase(),x.url]));function target(card){return profiles.get(card.querySelector('.member-name')?.textContent.trim().toLowerCase())}document.addEventListener('click',event=>{const card=event.target.closest('.member-card');if(!card)return;const url=target(card);if(url){event.preventDefault();event.stopImmediatePropagation();location.href=url}},true);function label(){document.querySelectorAll('.member-card').forEach(card=>{if(target(card)){card.title='View full profile';card.setAttribute('aria-label','View profile: '+card.querySelector('.member-name').textContent)}})}label();new MutationObserver(label).observe(document.body,{childList:true,subtree:true})}catch{}})();

{const script=document.createElement('script');script.src='/site-assets/video-player.js';script.defer=true;document.body.append(script)}
(async()=>{try{const response=await fetch('/data/social.json');if(!response.ok)return;const data=await response.json();if(!data.posts?.length)return;const host=document.getElementById('social-posts');if(!host)return;host.replaceChildren();host.style.cssText='display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:20px';for(const post of data.posts){const a=document.createElement('a');a.href=post.url;a.target='_blank';a.rel='noopener noreferrer';a.style.cssText='padding:20px;border:1px solid #8885;border-radius:20px;display:block';if(post.image_url){const image=document.createElement('img');image.src=post.image_url;image.alt=post.title;image.loading='lazy';image.style.cssText='width:100%;height:220px;object-fit:cover;border-radius:12px';a.append(image)}const h=document.createElement('h3');h.textContent=post.title;const p=document.createElement('p');p.textContent=post.caption?.replace(/^ICRICH1:/,'').replace(/<[^>]*>/g,' ')||'';const label=document.createElement('small');label.textContent='View on '+post.platform+' ↗';a.append(h,p,label);host.append(a)}}catch{}})();

(async()=>{try{const r=await fetch('/api/site/public');if(!r.ok)return;const data=await r.json();const settings=Object.fromEntries((data.settings||[]).map(x=>[x.key,x.value]));for(const[key,selectors]of Object.entries({hero_headline:['.hero h1','.copy h1'],hero_eyebrow:['.hero .eyebrow','.copy .eyebrow'],hero_lead:['.hero .lead','.copy .sub']})){if(settings[key]!==undefined){const element=selectors.map(q=>document.querySelector(q)).find(Boolean);if(element)element.textContent=settings[key]}}if(settings.hero_cta_url){const link=document.querySelector('.hero .btn,.copy .btn');if(link){link.href=settings.hero_cta_url;if(settings.hero_cta_label)link.textContent=settings.hero_cta_label}}if(settings.homepage_sections!==undefined){const shown=new Set(settings.homepage_sections.split(',').map(x=>x.trim()));for(const id of ['about','members','faculty','projects','events','social','contact','community-highlights','disciplines','join','believe','moments']){const node=document.getElementById(id);if(node)node.hidden=!shown.has(id)}}}catch{}})();

(async()=>{
 const section=document.getElementById('moments');if(!section)return;
 const label=section.querySelector('.lab');if(label)label.textContent='PHOTO & VIDEO GALLERY';
 const lead=section.querySelector('.lead');if(lead)lead.textContent='Sessions, projects and moments from life at Innovation Circuit.';
 const cta=section.querySelector('.section-header a');if(cta){cta.href='/gallery';cta.textContent='View full gallery ↗'}
 const grid=document.createElement('div');grid.id='cms-home-gallery';grid.className='ic-home-gallery';
 section.querySelector('.moments-grid')?.replaceWith(grid);if(!grid.isConnected)section.append(grid);
 const note=document.createElement('div');note.className='ic-gallery-empty';note.setAttribute('role','status');note.textContent='Loading the gallery…';grid.append(note);
 try{
  const response=await fetch('/api/gallery',{cache:'no-store'});if(!response.ok)throw Error('Gallery unavailable');const all=await response.json();
  const featured=all.filter(x=>x.homepage||x.targets?.includes('home'));const photos=(featured.length?featured:all).slice(0,6);grid.replaceChildren();
  if(!photos.length){note.textContent='Our gallery is getting started. Photos from sessions, projects and society life will appear here.';grid.append(note);return}
  for(const d of photos){
   const figure=document.createElement('figure'),link=document.createElement('a'),image=document.createElement('img'),caption=document.createElement('figcaption');
   link.href=d.page_url||'/gallery'+(d.event_slug?'?event='+encodeURIComponent(d.event_slug):'');link.setAttribute('aria-label','View gallery: '+(d.title||'Society photo'));
   if(d.image_url)image.src=d.image_url;image.alt=d.alt||d.title||'Innovation Circuit gallery photo';image.loading='lazy';image.decoding='async';image.width=720;image.height=480;
   if(d.image_url?.startsWith('/community-media/')){image.srcset=d.image_url+'?w=360 360w, '+d.image_url+'?w=720 720w, '+d.image_url+'?w=1440 1440w';image.sizes='(max-width:620px) 100vw, 33vw'}
   caption.textContent=(d.title||'')+(d.source?' · '+d.source:'');if(d.image_url)link.append(image);else{const preview=document.createElement('span');preview.className='ic-gallery-event-preview';preview.textContent='✳ '+(d.title||'Event');link.append(preview)}figure.append(link,caption);grid.append(figure);
  }
 }catch{note.textContent='The gallery is temporarily unavailable. Open the full gallery to try again.';grid.replaceChildren(note)}
})();

/* The homepage's legacy event card must render the same published cover as /events. */
(async()=>{
 const region=document.getElementById('events-empty');if(!region)return;
 try{
  const response=await fetch('/api/events',{cache:'no-store'});if(!response.ok)return;
  const events=await response.json();if(!Array.isArray(events))return;
  const render=()=>{
   const card=region.querySelector('.experience-feature'),eventLink=card?.querySelector('.exp-bottom a');if(!eventLink)return;
   const event=events.find(e=>eventLink.getAttribute('href')==='/events#/event/'+encodeURIComponent(e.slug));if(!event)return;
   const existing=card.querySelector('.exp-poster');
   if(typeof event.cover_url!=='string'||!event.cover_url.startsWith('/api/events/')){existing?.remove();return}
   if(existing)return;
   const link=document.createElement('a');link.className='exp-poster';link.href=eventLink.getAttribute('href');link.setAttribute('aria-label','View '+event.title);
   const image=document.createElement('img');image.src=event.cover_url;image.alt=event.cover_alt||event.title+' event poster';image.loading='lazy';image.decoding='async';
   image.addEventListener('error',()=>{link.hidden=true},{once:true});link.append(image);card.querySelector('.exp-top')?.after(link);
  };
  const observer=new MutationObserver(render);observer.observe(region,{childList:true});render();
 }catch{/* Preserve the event text when its poster cannot be fetched. */}
})();

// A lightweight decorative trail; native cursor and page interactions stay intact.
(()=>{
  const motion=matchMedia('(prefers-reduced-motion: reduce)');
  const fine=matchMedia('(any-pointer: fine)');
  let layer=null,lastTime=0,lastX=null,lastY=null;
  const clear=()=>{layer?.remove();layer=null;lastX=lastY=null};
  const allowed=()=>!motion.matches&&fine.matches&&!document.hidden;
  const sync=()=>{if(!allowed())clear()};
  motion.addEventListener('change',sync);fine.addEventListener('change',sync);
  document.addEventListener('visibilitychange',sync);
  window.addEventListener('blur',clear);
  document.addEventListener('pointerleave',()=>{lastX=lastY=null});
  document.addEventListener('pointermove',event=>{
    if(event.pointerType!=='mouse'||!allowed())return;
    const now=performance.now(),x=event.clientX,y=event.clientY;
    if(now-lastTime<35)return;
    if(lastX!==null&&Math.hypot(x-lastX,y-lastY)<7)return;
    lastTime=now;lastX=x;lastY=y;
    if(!layer){layer=document.createElement('div');layer.className='ic-cursor-stars';layer.setAttribute('aria-hidden','true');document.body.append(layer)}
    if(layer.childElementCount>=28)layer.firstElementChild.remove();
    const star=document.createElement('span');star.className='ic-cursor-star';
    const size=5+Math.random()*6;
    star.style.cssText=`left:${x}px;top:${y}px;width:${size}px;height:${size}px;--star-hue:${Math.random()>.5?'205':'285'}`;
    layer.append(star);
    const animation=star.animate([
      {opacity:0,transform:'translate(-50%,-50%) scale(.4) rotate(0deg)'},
      {opacity:.8,offset:.15},
      {opacity:0,transform:`translate(calc(-50% + ${(Math.random()-.5)*24}px),calc(-50% + ${18+Math.random()*20}px)) scale(.1) rotate(100deg)`}
    ],{duration:650,easing:'ease-out'});
    animation.onfinish=()=>star.remove();
  },{passive:true});
})();
