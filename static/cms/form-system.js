/* One layout and meaningful sections, without replacing form data or handlers. */
(()=>{
 let counter=0;const guarded=new WeakSet();
 const settings={
  communityForm:form=>form.elements.namedItem('name')?[
   ['Details',['slug','name','username','position','degree','category','division','roles','department','state','summary']],
   ['Biography',['bio','skills','projects','achievements','experience','project_entries','achievement_entries']],
   ['Links & portrait',['github','instagram','linkedin','portfolio','public_email','events','photo']],
   ['Publishing',['account_id','owner_id','editors','leadership','faculty','homepage','consent','display_order']]
  ]:[['Photo',['slug','title','caption','alt','photo']],['Placement',['event_slug','targets','homepage']],['Publishing',['consent','display_order']]],
  videoForm:()=>[['Video',['title','video_description','url','video_file','poster_file']],['Placement',['targets','visibility','aspect','featured','display_order']],['Accessibility',['transcript','captions','caption_language']],['Publishing',['consent']]]
 };
 function topChild(form,node){while(node.parentElement&&node.parentElement!==form)node=node.parentElement;return node.parentElement===form?node:null}
 function wizard(form){
  if(form.dataset.stepsReady||!settings[form.id])return;form.dataset.stepsReady='true';const isPerson=form.id==='communityForm'&&!!form.elements.namedItem('name');
  const groups=settings[form.id](form),panels=groups.map(([name])=>{const p=document.createElement('fieldset');p.className='ic-form-section';p.dataset.sectionName=name;const legend=document.createElement('legend');legend.textContent=name;p.append(legend);return p}),index=new Map(groups.flatMap(([,names],i)=>names.map(n=>[n,i])));
  const children=[...form.children];let last=0;
  for(const child of children){if(child.tagName==='BUTTON'||child.matches('progress,[role="status"],[role="alert"]'))continue;
   const field=child.matches('[name]')?child:child.querySelector('[name]');const i=index.get(field?.name);if(i!==undefined)last=i;
   if(child.matches('input[type=hidden]'))continue;
   panels[i??last].append(child);
  }
  if(isPerson){const publishing=panels.at(-1);for(const[title,names]of[['Editing access (optional)',['account_id','owner_id','editors']],['Website placement (optional)',['display_order','leadership','faculty','homepage']]]){const items=[...publishing.children].filter(child=>names.includes((child.matches('[name]')?child:child.querySelector('[name]'))?.name));if(!items.length)continue;const detail=document.createElement('details');detail.className='ic-form-optional';const summary=document.createElement('summary');summary.textContent=title;detail.append(summary,...items);for(const note of [...publishing.children].filter(c=>c.matches('p.help')&&(title.startsWith('Editing')?/Connecting an account|Command\/Ctrl/.test(c.textContent):/Website placement/.test(c.textContent))))detail.append(note);publishing.append(detail)}}
  panels.at(-1).querySelector('legend').hidden=true;
  const nav=document.createElement('nav');nav.className='ic-form-tabs';nav.setAttribute('aria-label','Form sections');
  const footer=document.createElement('div');footer.className='ic-form-footer';const back=document.createElement('button'),next=document.createElement('button'),position=document.createElement('span');back.type=next.type='button';back.className=next.className='btn';back.textContent='← Back';next.textContent='Next / review →';position.className='ic-step-position';footer.append(back,position,next);
  const save=[...form.children].find(n=>n.tagName==='BUTTON'&&n.type==='submit');if(save)footer.append(save);
  const publishId=form.id==='communityForm'?'publishCommunity':'videoPublish';let publish=document.getElementById(publishId);if(!publish&&typeof auth!=='undefined'&&auth?.is_superadmin){publish=document.createElement('button');publish.id=publishId;publish.className='btn primary';publish.onclick=()=>{if(!form.reportValidity())return;form.dataset.publishAfterSave='true';form.requestSubmit()}}if(publish){publish.type='button';publish.textContent='Save & publish';publish.classList.add('primary');footer.append(publish);save?.classList.remove('primary')}
  const review=document.createElement('div');review.className='ic-form-review';panels.at(-1).prepend(review);
  let step=0;
  function draw(){panels.forEach((p,i)=>p.hidden=i!==step);[...nav.children].forEach((b,i)=>{b.classList.toggle('active',i===step);b.setAttribute('aria-current',i===step?'step':'false')});back.disabled=step===0;next.hidden=step===panels.length-1;position.textContent=`${step+1} / ${panels.length}`;if(step===panels.length-1){review.replaceChildren();const heading=document.createElement('h3');heading.textContent='Review & publish';review.append(heading);const note=document.createElement('p');note.textContent='Save a private draft, or publish the changes when ready.';review.append(note);for(const name of ['name','title','summary','url']){const el=form.elements.namedItem(name);if(!el||!el.value)continue;const line=document.createElement('p'),label=document.createElement('strong');label.textContent=({name:'Name',title:'Title',summary:'Summary',url:'Video URL'}[name])+': ';line.append(label,document.createTextNode(el.value.slice(0,250)));review.append(line)}}}
  groups.forEach(([name],i)=>{const b=document.createElement('button');b.type='button';b.className='btn tiny';b.textContent=name;b.onclick=()=>{step=i;draw()};nav.append(b)});
  form.prepend(nav);form.append(...panels,footer);back.onclick=()=>{step=Math.max(0,step-1);draw()};next.onclick=()=>{step=Math.min(panels.length-1,step+1);draw()};
  form.addEventListener('invalid',e=>{const panel=e.target.closest('.ic-form-section');if(panel){step=panels.indexOf(panel);draw();const details=e.target.closest('details');if(details)details.open=true}},true);
  draw();
 }
 function fields(form){
  form.classList.add('ic-form');
  for(const button of form.querySelectorAll('button:not([type])'))button.type='submit';
  for(const input of form.querySelectorAll('input,select,textarea')){
   if(!input.id)input.id='ic-control-'+(++counter);
   const label=input.closest('label')||form.querySelector('label[for="'+input.id+'"]')||input.closest('.field')?.querySelector('label');if(label&&!label.contains(input))label.htmlFor=input.id;if(label&&input.tagName==='SELECT'&&!input.hasAttribute('aria-label'))input.setAttribute('aria-label',label.firstChild?.textContent?.trim()||input.name);
   if(label){label.classList.add('ic-form-label');if(input.matches('[type=checkbox],[type=radio]'))label.classList.add('ic-choice');if(input.type==='file')label.classList.add('ic-upload-field')}
   if(input.matches('input[type=checkbox][name=consent],input[type=checkbox][name=consent_confirmed]')&&typeof auth!=='undefined'&&auth?.is_superadmin){input.checked=true;if(label){label.hidden=true;label.dataset.automaticApproval='true'}}
   if(input.type==='file'&&input.accept.includes('image/')&&!input.dataset.formPreview&&!input.hasAttribute('data-photo')&&form.id!=='projectPageForm'){
    input.dataset.formPreview='true';let urls=[];input.addEventListener('change',()=>{urls.forEach(URL.revokeObjectURL);urls=[];let preview=input.parentElement.querySelector('.ic-upload-previews');if(!preview){preview=document.createElement('div');preview.className='ic-upload-previews';input.parentElement.append(preview)}preview.replaceChildren();for(const file of [...input.files].slice(0,6)){if(!file.type.startsWith('image/'))continue;const img=document.createElement('img'),url=URL.createObjectURL(file);urls.push(url);img.src=url;img.alt=file.name+' — selected image preview';preview.append(img)}})
   }
  }
 }
 function guard(form){if(!['communityForm','videoForm'].includes(form.id)||guarded.has(form)||!form.onsubmit)return;guarded.add(form);const handler=form.onsubmit;form.onsubmit=async function(event){event.preventDefault();if(form.dataset.icSaving==='true')return;form.dataset.icSaving='true';const buttons=[...form.querySelectorAll('button[type=submit],#publishCommunity,#videoPublish')];buttons.forEach(b=>b.disabled=true);form.querySelector('.ic-form-feedback')?.remove();try{return await handler.call(form,event)}finally{delete form.dataset.icSaving;buttons.forEach(b=>b.disabled=false)}}}
 function enhance(){for(const form of document.querySelectorAll('form')){fields(form);wizard(form);guard(form)}}
 let scheduled=false;new MutationObserver(()=>{if(scheduled)return;scheduled=true;queueMicrotask(()=>{scheduled=false;enhance()})}).observe(document.body,{childList:true,subtree:true});enhance();
})();
