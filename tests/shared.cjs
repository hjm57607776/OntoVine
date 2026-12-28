// Real isolated browser contexts on one shared project, optional signed test issuer.
const assert=require('node:assert/strict'),path=require('node:path'),{spawn}=require('node:child_process');
const {randomBytes}=require('node:crypto');
const {chromium}=require('playwright');
const sso=process.env.TEST_OIDC==='1',password=randomBytes(24).toString('hex');
const root=path.resolve(__dirname,'..'),dir='artifacts/screenshots/';
const app=spawn(process.env.SHARED_PYTHON||'python',['-B','-X','utf8','-m','tests.shared_browser'],{
 cwd:root,windowsHide:true,env:{...process.env,TEST_LOGIN:password,ONTOVINE_MODEL_PROVIDER:'local',
 ONTOVINE_MODEL_NAME:'fixture',ONTOVINE_MODEL_URL:'http://127.0.0.1:1/v1/chat/completions'}
});
app.stderr.pipe(process.stderr);
const launch=new Promise((resolve,reject)=>{
 app.stdout.once('data',d=>resolve(d.toString().trim()));
 app.once('exit',()=>reject(Error('fixture failed to start')));
});
const finished=new Promise(resolve=>app.once('exit',resolve));
const errors=[];
async function login(page,url,user){
 await page.goto(url+'/');
 await page.waitForSelector('#login');
 if(user==='lin')await page.screenshot({path:dir+(sso?'sso':'shared')+'-login.png'});
 if(user==='lin'&&sso){
  await page.click('#ssoLogin');
 }else{
  await page.fill('#username',user);
  await page.fill('#password',password);
  await page.click('#submit');
 }
 await page.waitForSelector('#composer');
 await page.goto(url+'/memory');
 await page.waitForSelector('#scope:has-text("flow / '+user+'")');
 assert.equal(await page.innerText('#stop'),'退出登录');
}
async function run(){
 const url=await launch;
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true,args:['--disable-background-networking','--no-first-run']});
 const pages=[];
 try{
  for(const name of ['lin','mei']){
   const ctx=await browser.newContext({ignoreHTTPSErrors:sso,viewport:{width:1390,height:920}});
   const page=await ctx.newPage();
   page.setDefaultTimeout(10000);page.on('dialog',d=>d.accept());page.on('pageerror',e=>errors.push(e.message));
   pages.push(page);
  }
  const [lin,mei]=pages;
  await Promise.all([login(lin,url,'lin'),login(mei,url,'mei')]);
  await lin.goto(url+'/library');await lin.click('#help');
  assert.match(await lin.innerText('#sessionHelp'),/多人可同时/);
  await lin.goto(url+'/memory');await lin.waitForSelector('#scope:has-text("flow / lin")');
  await lin.click('#connect');await lin.waitForSelector('#connection:has-text("已启用模型")');
  await mei.reload();await mei.waitForSelector('#config[open]');
  await Promise.all(pages.map(p=>p.click('#calculationDesk')));
  await lin.waitForSelector('#detail .pending');
  await lin.click('#demoGuide');await lin.click('#exampleToggle');
  assert.match(await lin.innerText('#sampleResult'),/仍可使用/);
  await lin.screenshot({path:dir+'calculation-guide.png'});
  await lin.click('#demoGuide');
  await lin.getByRole('button',{name:'核准记录'}).click();
  await lin.waitForSelector('#detail .approved');
  await lin.click('#historyTab');
  await lin.waitForSelector('.chatItem .review');
  assert.doesNotMatch(await lin.innerText('#historyList'),/私人提问|没有署名/);
  await lin.getByRole('button',{name:'确认引用'}).click();
  await lin.waitForFunction(()=>document.querySelectorAll('#historyList .active').length===2);
  await lin.screenshot({path:dir+'history.png'});
  await lin.goto(url+'/library');await lin.click('#chatOpen');
  await lin.fill('#talkText','A 批的 St 是多少？');await lin.click('#sendTalk');
  await lin.waitForSelector('.calcJump:has-text("找到")');
  await lin.click('#chatClose');
  await lin.goto(url+'/calculations#history');
  await lin.waitForFunction(()=>document.querySelectorAll('#historyList .active').length===3);
  const chatPage=await lin.context().newPage();
  chatPage.setDefaultTimeout(10000);chatPage.on('pageerror',e=>errors.push(e.message));
  await chatPage.goto(url+'/');
  await chatPage.fill('#question','A 批的 St 是多少？');await chatPage.click('#send');
  await chatPage.locator('.answerText button.value').first().click();
  await chatPage.waitForSelector('#panel a[href^="/calculations#record="]');
  await chatPage.waitForSelector('#panel .notice:has-text("计算公式")');await chatPage.click('#closeDrawer');
  assert.doesNotMatch(await chatPage.innerText('#sessions'),/私人提问|没有署名/);
  await mei.click('#refresh');await mei.waitForSelector('#detail .approved');
  const time=mei.locator('.node').filter({hasText:'采样时间列'}).first();
  await time.locator('summary').click();await time.getByText('提出更正').click();
  await mei.fill('#reason','导出文件的时间单位需要核实');await mei.click('#previewBtn');
  await mei.waitForSelector('#confirmImpact');
  assert.match(await mei.innerText('#impact'),/1 条我的聊天答复/);
  assert.doesNotMatch(await mei.innerText('#impact'),/频率是多少|没有署名/);
  await mei.check('#confirmImpact');await mei.click('#previewBtn');
  await mei.waitForSelector('#detail>.row .paused');
  await chatPage.bringToFront();
  await chatPage.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await chatPage.waitForSelector('#thread .blocked');await chatPage.waitForSelector('#unread');
  await chatPage.click('#alerts');await chatPage.waitForSelector('#panel h3:has-text("已暂停")');
  await chatPage.screenshot({path:dir+'chat-paused.png'});await chatPage.close();
  await lin.click('#refresh');
  await lin.waitForFunction(()=>document.querySelectorAll('#historyList .paused').length===4);
  assert.doesNotMatch(await lin.innerText('#historyList'),/0\.30|私人提问|没有署名/);
  await lin.screenshot({path:dir+'history-suspended.png'});
  await mei.click('#historyTab');await mei.waitForSelector('.chatItem .paused');
  assert.equal(await mei.locator('.chatItem').count(),1);
  assert.match(await mei.innerText('#historyList'),/私人提问/);
  await lin.click('#stop');await lin.waitForSelector('#login');
  await mei.click('#eventLink');await mei.getByText('复核后解除').click();
  await mei.waitForSelector('#detail>.row .approved');
  await mei.click('#historyTab');
  await mei.waitForSelector('.chatItem .active');
  assert.match(await mei.innerText('#historyList'),/0\.30/);
  for(const width of [980,390]){
   await mei.setViewportSize({width,height:840});
   assert(await mei.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'history width '+width);
  }
  await mei.click('#stop');await mei.waitForSelector('#login');
  assert.deepEqual(errors,[]);
 }catch(err){
  for(const [n,page] of pages.entries()){
   console.error(n,await page.locator('#warn,#error,#fixError,#chatMessage').allTextContents());
   await page.screenshot({path:dir+'shared-error-'+n+'.png'}).catch(()=>{});
  }
  throw err;
 }finally{await browser.close()}
}
(async()=>{
 try{await run()}finally{app.stdin.end('\n')}
 assert.equal(await finished,0);
 console.log('OK '+(sso?'OIDC and password':'two local accounts')+', simultaneous browsers, approval, chat privacy, history review, pause, logout isolation, restore, audit');
})().catch(e=>{console.error(e);if(app.exitCode===null)app.kill();process.exitCode=1});
