// Exercise real imports, a real login and persisted corrections on temporary storage.
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const { randomBytes } = require('crypto');
const path = require('path'), assert = require('assert/strict');
const files = require('../source_manifest.json');
const root = path.resolve(__dirname, '..');
const imageDir = 'artifacts/screenshots/';
async function run(browser) {
  const password = randomBytes(24).toString('hex');
  const proc = spawn('python', ['-B', '-m', 'tests.isolated_project'], {
    cwd:root, windowsHide:true,
    env:{...process.env,TEST_LOGIN:password, ONTOVINE_MODEL_PROVIDER:'local',
         ONTOVINE_MODEL_URL:'http://127.0.0.1:1/v1/chat/completions', ONTOVINE_MODEL_NAME:'trial-model'}
  });
  proc.stderr.pipe(process.stderr);
  const url = await new Promise((res,rej)=>{
    proc.stdout.once('data',d=>res(d.toString().trim()));
    proc.once('exit',()=>rej(Error('startup failed')));
  });
  const ctx = await browser.newContext({viewport:{width:1366,height:910},
    httpCredentials:{username:'reviewer',password,origin:url}});
  const p = await ctx.newPage();
  p.setDefaultTimeout(6500);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  p.on('dialog',d=>d.accept());
  const item=code=>p.locator('#records .record').filter({hasText:code});
  const time=p.locator('.node').filter({hasText:'采样时间列'}).first();
  async function approve(){
    await p.getByRole('button',{name:'核准记录',exact:true}).click();
    await p.waitForSelector('#detail>.row .approved');
  }
  async function selectFile(id,code){
    const option=p.locator('#'+id+' option').filter({hasText:path.basename(files[code].path)});
    await p.selectOption('#'+id,await option.getAttribute('value'));
  }
  try {
    await p.goto(url+'/memory');
    await p.waitForSelector('#desk');
    assert.match(await p.innerText('#scope'),/trial \/ reviewer/);
    assert.equal(await p.isVisible('#demo'),false);
    assert.match(await p.innerText('#modelTarget'),/本机模型.*trial-model/);
    assert.equal(await p.isVisible('#secret'),false);
    await p.click('#connect');
    await p.waitForSelector('text=已启用模型 · 管理连接');
    await p.fill('#topic','测试撤回'); await p.fill('#message','复核当前原话的适用条件。');
    await p.check('#send');
    const waiting=new Promise((res,rej)=>{
      const timer=setTimeout(()=>rej(Error('slow model did not start')),6000);
      proc.stdout.once('data',d=>{clearTimeout(timer);res(d.toString().trim())});
    });
    await p.click('#live .primary');
    assert.equal(await waiting,'waiting');
    await p.click('#grantPanel summary');
    const withdrew=p.waitForResponse(r=>r.url().endsWith('/memory/withdraw')&&r.status()===200);
    const reopened=p.waitForEvent('load');
    await p.click('#grants button');
    await withdrew;await reopened;
    await p.waitForSelector('#desk');
    assert.equal(await p.isVisible('#grantPanel'),false);
    assert.match(await p.innerText('#waiting'),/0 条待核/);
    await p.click('#connection');
    await p.click('#disconnect');
    await p.waitForSelector('#config[open]');
    await p.goto(url+'/evidence');
    await p.waitForSelector('#panel .blank:has-text("本项目尚无原件")');
    assert.equal(await p.isVisible('#sampleCompute'),false);
    for(const code of ['P1','A','A-CL','B','B-CL']){
      await p.click('#archive');
      await p.setInputFiles('#file',path.join(root,'examples','首轮样例',files[code].path));
      await p.click('#upload .primary');
      await p.waitForSelector('#saving',{state:'hidden'});
      await p.locator('[data-source]').nth(['P1','A','A-CL','B','B-CL'].indexOf(code)).waitFor();
      await p.waitForSelector('#panel .text');
    }
    assert.equal(await p.locator('[data-source]').count(),5);
    await p.click('#calculationDesk');
    await p.waitForSelector('#detail .workflow');
    for(const batch of ['A','B']){
      await p.click('#newRun');
      await p.fill('#batch',batch);
      await selectFile('reference','P1');await selectFile('card',batch);await selectFile('series',batch+'-CL');
      await p.click('#newForm .primary');
      await approve();
      assert.match(await p.innerText('#detail h2'),new RegExp(batch+' 批'));
      if(batch==='A'){
        assert.deepEqual(await p.locator('.metrics b').allTextContents(),['1','100','3','0.3']);
        await p.getByText('保存带出处的数值答复').click();
        await p.fill('#cite input','A 批 St 是多少？');
        await p.selectOption('#cite select','st');
        await p.click('#cite button');
        await p.waitForSelector('#detail h3:has-text("A 批 St")');
        assert.match(await p.innerText('#detail'),/0\.3/);
      }
    }
    await p.click('#compareBtn');await approve();
    await item('A 批').click();
    await time.locator('summary').click();
    const [source]=await Promise.all([ctx.waitForEvent('page'),time.locator('.jump').click()]);
    await source.waitForSelector('#panel .mark');
    assert.match(await source.locator('#panel .mark').first().innerText(),/A,/);
    await source.close();
    await p.screenshot({path:imageDir+'calculations.png'});
    await time.getByText('提出更正').click();
    await p.fill('#reason','时间单位待复核');
    await p.click('#previewBtn');
    await p.waitForSelector('#confirmImpact');
    assert.match(await p.innerText('#impact'),/→/);
    await p.screenshot({path:imageDir+'impact.png'});
    await p.check('#confirmImpact');
    await p.click('#previewBtn');
    await p.waitForSelector('#detail>.row .paused');
    assert.deepEqual(await p.locator('.metrics b').allTextContents(),['1','100','—','—']);
    await p.reload();
    await p.waitForSelector('#events .event');
    assert.equal(await p.locator('#records .paused').count(),3);
    assert.match(await item('B 批').innerText(),/已核准/);
    await item('引用答复').click();
    await p.waitForSelector('#detail .info:has-text("已暂停")');
    await item('B 批').click();
    await p.waitForSelector('#detail>.row .approved');
    await p.click('#events details summary');
    assert.equal(await p.locator('#events details button').count(),3);
    await p.locator('#events details button').filter({hasText:'引用答复'}).click();
    await p.waitForSelector('#detail .info:has-text("已暂停")');
    assert.doesNotMatch(await p.innerText('#detail'),/0\.3/);
    await p.getByText('复核后解除').click();
    await p.waitForSelector('#detail>.row .approved');
    assert.equal(await p.locator('#records .approved').count(),4);
    assert.equal(await p.locator('#events details button').count(),3);
    assert.match(await p.innerText('#detail'),/0\.3/);
    for(const width of [1024,1366,390]){
      await p.setViewportSize({width,height:850});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'layout width '+width);
    }
    assert.deepEqual(errors,[]);
    console.log('OK project login, local model controls, live withdrawal, 5 uploads, 2 runs, comparison, citation, pause and restore');
  } catch(e) {
    console.error(errors,await p.locator('#warn,#newError,#error,#fixError').allTextContents());
    await p.screenshot({path:imageDir+'calc-error.png'});throw e;
  } finally {
    await p.click('#stop',{timeout:1400}).catch(()=>{});
    await ctx.close();
    if(proc.exitCode===null)await Promise.race([new Promise(r=>proc.once('exit',r)),new Promise(r=>setTimeout(r,1800))]);
    if(proc.exitCode===null)proc.kill();
  }
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true,args:['--disable-background-networking','--no-first-run']});
  try{await run(browser)}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
