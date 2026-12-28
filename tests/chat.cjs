// Exercise the standalone entry point with a disposable real server and no model.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process'),assert=require('node:assert/strict');
(async()=>{
 const proc=spawn('python',['-B','-m','tests.isolated_server'],{cwd:__dirname+'/..',windowsHide:true});
 proc.stderr.pipe(process.stderr);
 let b,p;
 try{
  const url=await new Promise((ok,no)=>{proc.stdout.once('data',d=>ok(d.toString().trim()));proc.once('exit',()=>no(Error('startup failed')))});
  b=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true});
  p=await b.newPage({viewport:{width:1440,height:900}});
  const errors=[];
  p.on('pageerror',e=>{errors.push(e.message);console.log(e.message)});
  p.on('dialog',d=>d.accept());
  p.on('response',r=>{if(!r.ok())console.log('HTTP',r.status(),r.url())});
  p.setDefaultTimeout(11000);
  const shot=name=>p.screenshot({path:'artifacts/screenshots/'+name+'.png'});
  const ask=async text=>{
   await p.fill('#question',text);
   const n=await p.locator('.turn').count();
   await p.press('#question','Enter');await p.locator('.turn').nth(n).waitFor();
  };
  const close=()=>p.click('#closeDrawer');
  const fits=async()=>assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth&&document.documentElement.scrollHeight<=innerHeight+1));
  await p.goto(url+'/');await p.locator('#sessions .empty').waitFor();await fits();await shot('chat');
  await p.setViewportSize({width:390,height:844});await fits();await shot('chat-mobile');
  await p.click('#showRail');await p.locator('#rail #newChat').click();
  await p.click('#example');await p.click('#send');
  await p.locator('.answerText .cite').first().waitFor();await fits();await shot('chat-mobile-answer');
  await p.setViewportSize({width:1440,height:900});
  await p.locator('.answerText .cite').first().click();
  await p.locator('#panel a[href^="/evidence#"]').waitFor();await close();
  await p.click('#star');await p.locator('#star[aria-pressed=true]').waitFor();
  await p.click('#rename');await p.fill('#newTitle','入口条件复核');await p.click('#panel form button.primary');
  await p.locator('#current:text("入口条件复核")').waitFor();
  await p.reload();await p.locator('.answerText').first().waitFor();
  await ask('那网格收敛呢？');
  await p.click('#newChat');await p.fill('#search','找不到的标题');await p.locator('#sessions .empty').waitFor();
  await p.fill('#search','入口条件');await p.click('#starFilter');
  await p.locator('.session button').first().click();await p.locator('.turn').nth(1).waitFor();
  await p.fill('#search','');await p.click('#starFilter');await p.click('#newChat');
  await p.setInputFiles('#file',{name:'试验记录.csv',mimeType:'text/csv',buffer:Buffer.from('测点,温度\n海星舱,72.8\n')});
  await p.locator('.fileChip').waitFor();await ask('海星舱温度是多少？');
  await p.locator('.answerText .value:text("72.8")').first().click();
  await p.locator('#panel .quotation:text("72.8")').waitFor();await shot('chat-file');
  await p.locator('#panel button:text("查看文件片段")').click();await p.locator('.filePart:text("72.8")').waitFor();await close();
  assert.equal(await p.locator('.fileChip').count(),0);
  await ask('刚才的文件呢？');assert.doesNotMatch(await p.locator('.answerText').last().innerText(),/72.8/);
  await p.click('#myFiles');await p.click('#panel .danger');await p.waitForSelector('#unread');await close();
  await p.locator('.blocked').waitFor();assert.doesNotMatch(await p.innerText('#thread'),/72.8/);
  await p.click('#alerts');await p.click('#panel button:text("查看原对话")');await p.locator('.highlight').waitFor();
  await p.locator('#unread').waitFor({state:'hidden'});
  await p.click('#newChat');await ask('星航试验已核实的目标温度为 55 °C。');
  await p.click('.turn button:text("查看建议")');
  assert(await p.isDisabled('#panel button.primary'));await p.fill('#topic','星航试验的目标温度是多少？');await p.check('#consent');
  await p.click('#panel button.primary');await p.click('#panel a[href="/memory#drafts"]');
  await p.check('#pending input[type=checkbox]');await p.click('#pending button.primary');
  await p.locator('#waiting:text("0 条待核")').waitFor();
  await p.click('#chatHome');await ask('星航试验的目标温度是多少？');
  await p.locator('.answerText .value:text("55")').click();
  await p.locator('#panel .quotation:text("已核实")').first().waitFor();
  await shot('chat-source');
  await p.click('#panel a[href^="/memory#claim="]');await p.locator('#published details[open] .quote:has-text("55")').first().waitFor();
  await p.click('#chatHome');await p.click('.session:has-text("已核实") button:first-child');
  await p.locator('#thread .notice:has-text("提交团队审核")').waitFor();
  await p.click('#newChat');
  await p.click('a[href="/memory#graph"]');
  await p.locator('.mapProof .quote:has-text("55")').first().waitFor();
  await p.locator('.mapVersions').first().click();await p.locator('.mapHistory .mapVersion').first().waitFor();
  await p.click('#chatHome');
  await p.click('#settings');await p.locator('#modelTarget:not(:empty)').waitFor();await p.click('#closeConfig');
  assert.deepEqual(errors,[]);assert.equal(await p.locator('#warn').isVisible(),false);
  await p.click('#stop');await p.locator('.blank').waitFor();
  console.log('OK chat home, mobile, teaching, resume, rename, favorite, search, file, revoke, alerts, consent, review, team answer');
 }catch(e){
  if(p){console.error((await p.innerText('body')).slice(-1400));await p.screenshot({path:'artifacts/screenshots/chat-failure.png'})}
  throw e;
 }finally{if(b)await b.close();if(proc.exitCode===null)proc.kill()}
})().catch(e=>{console.error(e);process.exitCode=1});
