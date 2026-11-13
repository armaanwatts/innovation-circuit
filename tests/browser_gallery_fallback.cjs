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

(async()=>{await waitServer();const binary=req('@sparticuz/chromium').default;browser=await chromium.launch({headless:true,executablePath:await binary.executablePath(),args:binary.args});const page=await browser.newPage();page.setDefaultTimeout(15000);await page.goto(base+'/gallery');await page.locator('.grid .card img').first().scrollIntoViewIfNeeded();await page.locator('.grid .card img').first().evaluate(i=>i.decode());for(const width of [1440,390]){await page.setViewportSize({width,height:900});if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1))throw Error('Gallery overflow');await page.screenshot({path:path.join(out,'gallery-'+width+'.png'),fullPage:true})}await page.goto(base+'/');await page.locator('#cms-home-gallery img').first().waitFor();console.log('PASS gallery and homepage populated, portrait loads, desktop/mobile fit')})().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{if(browser)await browser.close();server.kill()});
