const {chromium}=require('playwright');
const {spawn}=require('child_process'),assert=require('assert/strict');
const imageDir='artifacts/screenshots/';
async function run(browser,role){
 const proc=spawn("python",["-B","-m","tests.isolated_server",role],{cwd:__dirname+"/../",windowsHide:true});
 proc.stderr.pipe(process.stderr);
 const url=await new Promise((res,rej)=>{proc.stdout.once('data',d=>res(d.toString().trim()));proc.once('exit',()=>rej(Error('startup failed')))});
 const p=await browser.newPage({viewport:{width:1400,height:930},permissions:['clipboard-read','clipboard-write']});
 const errors=[];p.setDefaultTimeout(4200);p.on('pageerror',e=>errors.push(e.message));p.on('dialog',d=>d.accept());
 try{
  await p.addInitScript(()=>{
   let clipboard='';
   Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>{clipboard=s},readText:async()=>clipboard}});
  });
  await p.goto(role==='member'?url+'/library':url);
  if(role==='member'){
   await p.click('[data-code=K002]');
   await p.locator('a[href="/evidence#P1"]').click();
  }
  await p.waitForSelector('#panel .text');
  assert.equal(await p.locator('[data-source]').count(),{member:7,newcomer:4,visitor:2}[role]);
  assert.equal(await p.locator('#archive').isVisible(),role==='member');
  assert.equal(await p.locator('#back').isVisible(),role==='member');
  assert.equal(await p.locator('#batch').inputValue(),{member:'A',newcomer:'B',visitor:'P1'}[role]);
  if(role==='member'){
   await p.screenshot({path:imageDir+'orig-page.png',fullPage:true});
   await p.fill('#q','课题交接');await p.press('#q','Enter');await p.waitForSelector('text=尚无结论');
   await p.fill('#q','');await p.waitForSelector('[data-source=A]');
   await p.click('#run');await p.waitForSelector('.stats');
   assert.equal(await p.locator('.stats strong').allTextContents().then(a=>a.join('/')),'1 m/s/100/3.0000 Hz/0.3000');
   assert.equal(await p.locator('.peak').count(),7);
   await p.screenshot({path:imageDir+'calc-page.png',fullPage:true});
   for(const width of [980,1080,1366,1920]){
    await p.setViewportSize({width,height:810});
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   }
   await p.setViewportSize({width:1366,height:830});
   await p.getByText('复制复算记录',{exact:true}).click();await p.waitForSelector('#toast');
   const text=await p.evaluate(()=>navigator.clipboard.readText());
   assert(text.includes('0.3000')&&text.includes('5.33 → 45')&&text.includes('SHA-256')&&!text.includes('CL_合成'));
   await p.locator('.peak').last().click();
   await p.waitForSelector('#view .mark');
   await p.waitForFunction(()=>{const r=document.querySelector('#view .mark').getBoundingClientRect(),t=document.querySelector('#view .text').getBoundingClientRect();return r.top>=t.top&&r.bottom<=t.bottom});
   assert((await p.locator('#view .mark').innerText()).includes('A,7.00'));
   await p.screenshot({path:imageDir+'peak-check.png'});
   await p.click('#dismiss');
   await p.locator('.refs button').first().click();await p.waitForSelector('#view .mark');assert.equal(await p.locator('#view .mark').count(),2);
   await p.keyboard.press('Escape');
   await p.selectOption('#batch','B');assert.equal(await p.locator('.stats').count(),0);
  }
  if(role!=='visitor'){
   await p.click('#run');await p.waitForSelector('.stats');assert.equal(await p.locator('.stats strong').last().innerText(),'0.2941');
   await p.selectOption('#batch','P1');
  }
  await p.click('#run');await p.waitForSelector('#panel .stop');
  assert((await p.locator('#panel').innerText()).includes('还缺本批工况'));
  assert(!/0\.29|0\.30/.test(await p.locator('#panel').innerText()));
  if(role==='member'){
   const doc={name:'试验记录.csv',mimeType:'text/csv',buffer:Buffer.from('独立记录,频率\nX,12345\n')};
   for(const first of [true,false]){
    await p.click('#archive');await p.setInputFiles('#file',doc);await p.click('#upload [type=submit]');
    await p.waitForSelector(first?'text=已保存至项目原件目录':'text=已存在相同内容');await p.waitForSelector('#panel .text');assert.equal(await p.locator('[data-source]').count(),8);
   }
   await p.reload();await p.waitForSelector('[data-source^=X]');await p.click('[data-source^=X]');await p.waitForSelector('text=X,12345');
   await p.click('#back');await p.waitForSelector('[data-code=K001]');assert.equal(await p.locator('.card').count(),3);
   await p.click('#add');
   for(const field of ['name','subject','tags','rule','scope','limits'])await p.fill('#'+field,'临时核对'+field);
   const newDoc=await p.locator('#pointer option[value^=X]').getAttribute('value');
   await p.selectOption('#pointer',newDoc);await p.fill('#range','3');await p.click('#insert');
   await p.click('#save button[type=submit]');await p.waitForSelector('text=引用行号超出原件范围');
   await p.fill('#source','');await p.fill('#range','2');await p.click('#insert');
   await p.click('#save button[type=submit]');await p.waitForSelector('[data-code=K006]');
   await p.locator('.source a').click();await p.waitForSelector('#panel .mark');
   assert.equal(await p.locator('#panel .mark p').innerText(),'X,12345');
  }
  await p.click('#stop');await p.waitForSelector('text=已停止。');assert.deepEqual(errors,[]);
  console.log('OK desktop role',role)
 }finally{
  await p.close();
  if(proc.exitCode===null)await Promise.race([new Promise(r=>proc.once('exit',r)),new Promise(r=>setTimeout(r,1200))]);
  if(proc.exitCode===null)proc.kill();
 }
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH || undefined,headless:true,args:['--disable-background-networking','--no-first-run']});
 try{for(const r of ['member','newcomer','visitor'])await run(browser,r)}
 finally{await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)})
