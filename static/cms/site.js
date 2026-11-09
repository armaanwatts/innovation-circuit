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
    for(const p of data.project||[]){
      const card=make('article','project-tile ic-managed-project');
      const top=make('div','project-top'),type=make('span','project-type',p.category||'STUDENT PROJECT');top.append(type,make('span','', '↗'));
      const body=make('div','');body.append(make('span','project-state',p.status||'IN PROGRESS'),make('h3','',p.title||'Project'),make('p','',p.description||''));
      if(p.contributors)body.append(make('p','', 'Team: '+p.contributors));
      if(p.image_url){const image=make('img','project-cover-image');image.src=p.image_url;image.alt=p.title||'Project image';image.loading='lazy';card.append(top,image)}else card.append(top,make('div','project-emblem','✳'));
      if(p.url){const link=make('a','', 'Explore project ↗');link.href=p.url;link.target='_blank';link.rel='noopener noreferrer';body.append(link)}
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
