/* Real Chromium tests against a disposable local database. No production credentials. */
const fs=require('fs'),path=require('path'),os=require('os'),{spawn,spawnSync}=require('child_process');
const root=path.resolve(__dirname,'..'),out=process.env.IC_QA_OUTPUT||path.join(os.tmpdir(),'ic-browser-'+Date.now());fs.mkdirSync(out,{recursive:true});
const dependencyRoot=process.env.IC_BROWSER_DEPENDENCIES;const req=dependencyRoot?require('module').createRequire(path.join(dependencyRoot,'package.json')):require;
const {chromium}=req('playwright-core');
const env={...process.env,PYTHONPATH:[root,process.env.PYTHONPATH||''].join(path.delimiter),APP_SECRET:'local-test-only-abcdefghijklmnopqrstuvwxyz-0123456789',DATABASE_URL:'sqlite:///'+path.join(out,'qa-'+Date.now()+'.db'),COOKIE_SECURE:'false',APP_ENV:'development',STORAGE_BACKEND:'local',AUTO_DRAIN_OUTBOX:'false'};
const seed=spawnSync('python',['-c',`from app.core import DB,engine,ph,new_id,get_totp
from app.models import Base,User,Role
from PIL import Image
Base.metadata.create_all(engine)
with DB() as s:
 u=User(id=new_id(),name='QA Admin',email='qa@example.com',pass_hash=ph.hash('local-test-password-123'),totp_secret='JBSWY3DPEHPK3PXP',active=True);s.add(u);s.flush();s.add(Role(id=new_id(),user_id=u.id,role='superadmin',scope_kind='society',scope_id='*'));s.commit()
Image.new('RGB',(640,480),'#6753c7').save(${JSON.stringify(path.join(out,'fixture.png'))})
Image.new('RGB',(600,600),'#229974').save(${JSON.stringify(path.join(out,'replacement.png'))})
print(get_totp('JBSWY3DPEHPK3PXP'))`],{env,encoding:'utf8'});if(seed.status)throw Error(seed.stderr);
const video=path.join(out,'fixture.mp4');const generated=spawnSync('ffmpeg',['-y','-f','lavfi','-i','color=c=blue:s=320x180:d=2','-c:v','libx264','-pix_fmt','yuv420p','-an',video],{stdio:'ignore'});
const serverCode=`from app.main import app
from fastapi.responses import FileResponse
import uvicorn
app.add_api_route('/qa-video.mp4',lambda:FileResponse(${JSON.stringify(video)},media_type='video/mp4'))
uvicorn.run(app,host='127.0.0.1',port=8878)`;
const server=spawn('python',['-c',serverCode],{env,stdio:'ignore'}),base='http://127.0.0.1:8878';let browser;
const pause=ms=>new Promise(r=>setTimeout(r,ms));async function waitServer(){for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok)return}catch{}await pause(100)}throw Error('Test server did not start')}
async function consent(page,form){const box=form.locator('[name="consent"]');for(let i=0;i<20&&!await box.isVisible();i++){const next=form.getByRole('button',{name:'Next / review →',exact:true});if(!await next.isVisible())throw Error('Consent control could not be reached');await next.click()}await box.check()}
(async()=>{await waitServer();let options={headless:true};if(dependencyRoot){const binary=req('@sparticuz/chromium').default;options.executablePath=await binary.executablePath();options.args=binary.args}else{options.executablePath=process.env.BROWSER_EXECUTABLE;if(!options.executablePath)throw Error('Set BROWSER_EXECUTABLE to your Chrome/Chromium executable')}
browser=await chromium.launch(options);const context=await browser.newContext({timezoneId:'America/Los_Angeles',viewport:{width:1366,height:900}});await context.route('**/*',r=>r.request().url().startsWith(base)?r.continue():r.abort());const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));page.on('dialog',dialog=>dialog.accept(dialog.type()==='prompt'?(dialog.message().match(/Type:\s*(\S+)\s*$/)?.[1]||''):undefined));
await page.goto(base+'/admin');await page.getByLabel('Email address',{exact:true}).fill('qa@example.com');await page.getByLabel('Password',{exact:true}).fill('local-test-password-123');await page.getByLabel('Authenticator code',{exact:true}).fill(seed.stdout.trim());await page.getByRole('button',{name:/Sign in securely/}).click();await page.getByRole('button',{name:/Public people & gallery/}).waitFor();
await context.route(base+'/api/admin/site/items/*',async route=>{if(route.request().method()==='PUT')await pause(300);await route.continue()});
await page.evaluate(async()=>{const item=await post('/admin/site/items',{kind:'leadership',slug:'race-leader',data:{name:'Original leader',position:'President'}});await post('/admin/site/items/'+item.id+'/publish',{});siteKind='leadership';siteActive='';show('website')});
for(let i=0;i<3;i++){
 const previousPhoto=(await(await context.request.get(base+'/data/members.json')).json())[0]?.photo_url||'';
 await page.getByRole('button',{name:'Edit / publish',exact:true}).click();await page.locator('#siteForm [name="name"]').fill('Race leader '+i);await page.getByRole('button',{name:'Save draft changes',exact:true}).click();await page.getByRole('button',{name:'Save & publish to main website',exact:true}).click();
 await page.getByRole('button',{name:'Edit / publish',exact:true}).click();await page.locator('#siteForm [data-sitefile="photo_url"]').setInputFiles(path.join(out,i%2?'replacement.png':'fixture.png'));await page.getByRole('button',{name:'Save & publish to main website',exact:true}).click();
 let passed=false;for(let attempt=0;attempt<70;attempt++){const roster=await(await context.request.get(base+'/data/members.json')).json();if(roster[0]?.name==='Race leader '+i&&roster[0]?.photo_url?.startsWith('/media/')&&roster[0].photo_url!==previousPhoto){passed=true;break}await pause(100)}if(!passed)throw Error('Photo save/publish race lost the selected portrait on cycle '+i);
}
if(errors.length)throw Error(errors.join('\n'));console.log('PASS: three consecutive portrait saves with delayed writes and immediate edit/publish clicks');
})().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{if(browser)await browser.close();server.kill()});
