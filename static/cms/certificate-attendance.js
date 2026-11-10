/* Verified attendance selection; draft generation and approval remain separate. */
const certificateSelections=new Map(),certificateLastKinds=new Map();
function renderCertificateAttendance(result){
 const slug=activeEvent,form=document.getElementById('draftForm');if(!form)return;if(certificateLastKinds.has(slug))form.elements.kind.value=certificateLastKinds.get(slug);
 const host=document.createElement('section');host.id='certificateAttendance';host.className='panel';host.style.marginBottom='20px';
 const chooser=document.getElementById('activeEvent')?.closest('.panel');if(chooser)chooser.after(host);else document.getElementById('view').append(host);
 host.innerHTML=`<h3>Checked-in attendees</h3><p class="help">Only attendees with a current verified check-in are listed. Tick names, generate drafts, review the PDFs, then approve issuance. Already issued certificates are excluded from repeat issuance.</p><label>Find attendee<input class="input" type="search" id="certificateAttendeeSearch" placeholder="Name or registration reference"></label><p class="help">Category and any custom text are taken from the personalised draft form below.</p><div class="actions" style="margin:14px 0"><button class="btn" id="certificateSelectVisible">Select visible eligible attendees</button><button class="btn" id="certificateClearSelection">Clear selection</button><button class="btn primary" id="certificateDraftSelected">Generate drafts for selected</button>${result.can_issue?'<button class="btn primary" id="certificateIssueSelected">Approve & issue selected drafts</button>':''}<span id="certificateSelectionCount" role="status"></span></div><div class="tbl-wrap" id="certificateAttendeeRows"></div><p id="certificateBatchResult" role="status" style="white-space:pre-wrap"></p>`;
 let busy=false;
 const category=()=>form.elements.kind.value.trim()||'Participation';
 const key=()=>slug+'|'+category();
 const selected=()=>{if(!certificateSelections.has(key()))certificateSelections.set(key(),new Set());return certificateSelections.get(key())};
 const cert=r=>result.certificates.find(c=>c.reference===r.reference&&c.kind===category());
 const eligible=r=>!['issued','revoked'].includes(cert(r)?.status);
 const visible=()=>{const q=document.getElementById('certificateAttendeeSearch').value.trim().toLowerCase();return result.checked_in.filter(r=>(r.name+' '+r.reference).toLowerCase().includes(q))};
 function draw(){
  const current=selected();for(const ref of current)if(!result.checked_in.some(r=>r.reference===ref&&eligible(r)))current.delete(ref);
  const items=visible();document.getElementById('certificateAttendeeRows').innerHTML=items.length?`<table class="tbl"><thead><tr><th>Select</th><th>Attendee</th><th>Checked in</th><th>${esc(category())}</th><th>Review</th></tr></thead><tbody>${items.map(r=>{const c=cert(r);return `<tr><td><input type="checkbox" data-certificate-attendee="${esc(r.reference)}" aria-label="Select ${esc(r.name)}" ${current.has(r.reference)?'checked':''} ${busy||!eligible(r)?'disabled':''}></td><td><strong>${esc(r.name)}</strong><br><small>${esc(r.reference)}</small></td><td>${esc(new Intl.DateTimeFormat('en-IN',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Kolkata'}).format(new Date(r.checked_in_at)))}</td><td><span class="tag">${esc(c?.status||'Not generated')}</span></td><td>${c?`<a class="btn tiny" target="_blank" rel="noopener" href="/api/admin/certificates/${encodeURIComponent(c.code)}/preview">Review PDF</a>`:'—'}</td></tr>`}).join('')}</tbody></table>`:'<p class="empty">No checked-in attendees match this view.</p>';
  document.getElementById('certificateSelectionCount').textContent=current.size+' selected · '+result.checked_in.length+' checked in';
  host.querySelectorAll('[data-certificate-attendee]').forEach(input=>input.onchange=()=>{input.checked?current.add(input.dataset.certificateAttendee):current.delete(input.dataset.certificateAttendee);draw()});
  document.getElementById('certificateDraftSelected').disabled=busy||!current.size||!result.template;
  const issue=document.getElementById('certificateIssueSelected');if(issue)issue.disabled=busy||![...current].some(ref=>result.certificates.some(c=>c.reference===ref&&c.kind===category()&&c.status==='draft'));
 }
 document.getElementById('certificateAttendeeSearch').oninput=draw;form.elements.kind.addEventListener('input',()=>{certificateLastKinds.set(slug,category());draw()});
 document.getElementById('certificateSelectVisible').onclick=()=>{visible().filter(eligible).forEach(r=>selected().add(r.reference));draw()};
 document.getElementById('certificateClearSelection').onclick=()=>{selected().clear();draw()};
 async function run(issue){
  const kind=category(),refs=[...selected()],values=Object.fromEntries([...form.querySelectorAll('[name^=value_]')].map(el=>[el.name.slice(6),el.value]));
  const targets=issue?refs.map(reference=>result.certificates.find(c=>c.reference===reference&&c.kind===kind&&c.status==='draft')).filter(Boolean):refs;
  if(!targets.length)return;
  if(issue&&!confirm(`Approve ${targets.length} reviewed certificate draft(s) and queue their email links?`))return;
  busy=true;host.querySelectorAll('button,input').forEach(el=>el.disabled=true);form.elements.kind.disabled=true;const messages=[];let completed=0;
  try{
   for(const target of targets){
    try{if(issue)await post('/admin/certificates/'+encodeURIComponent(target.code)+'/issue',{});else await post('/admin/events/'+encodeURIComponent(slug)+'/certificates/draft',{reference:target,kind,values});completed++}
    catch(e){messages.push((issue?target.reference:target)+': '+e.message)}
    if(document.getElementById('certificateBatchResult'))document.getElementById('certificateBatchResult').textContent=`${completed} ${issue?'issued; emails queued':'drafts ready'}.\n`+messages.join('\n');
   }
   if(page!=='certificates'||activeEvent!==slug)return;
   await certificatesPage();const currentForm=document.getElementById('draftForm');if(currentForm)for(const [key,value]of Object.entries(values)){const input=currentForm.elements.namedItem('value_'+key);if(input)input.value=value}const message=document.getElementById('certificateBatchResult');if(message)message.textContent=`${completed} ${issue?'issued; emails queued':'drafts ready for review'}.\n`+messages.join('\n');
  }catch(e){const message=document.getElementById('certificateBatchResult');if(message)message.textContent=e.message}
  finally{busy=false;if(form.isConnected)form.elements.kind.disabled=false;if(host.isConnected){host.querySelectorAll('button,input').forEach(el=>el.disabled=false);draw()}}
 }
 document.getElementById('certificateDraftSelected').onclick=()=>run(false);if(document.getElementById('certificateIssueSelected'))document.getElementById('certificateIssueSelected').onclick=()=>run(true);draw();
}
