const {chromium}=require('playwright');
const {spawn}=require('child_process'),assert=require('assert/strict');
(async()=>{
 const proc=spawn("python",["-B","-m","tests.dialogue_server"],{cwd:__dirname+"/../",windowsHide:true});
 proc.stderr.pipe(process.stderr);
 const url=await new Promise((res,rej)=>{proc.stdout.once('data',d=>res(d.toString().trim()));proc.once('exit',()=>rej(Error('startup failed')))});
 const b=await chromium.launch({executablePath:process.env.CHROME_PATH || undefined,headless:true,args:['--disable-background-networking','--no-first-run']});
 const p=await b.newPage({viewport:{width:1366,height:870}}),errors=[];
 p.setDefaultTimeout(8500);p.on('pageerror',e=>{console.log(e.message);errors.push(e.message)});p.on('dialog',d=>d.accept());
 const shot=name=>p.screenshot({path:'artifacts/screenshots/'+name+'.png'});
 const click=async text=>p.getByText(text,{exact:true}).filter({visible:true}).first().click();
 try{
  await p.goto(url+'/library');
  const ask=async t=>{await p.fill('#q',t);await p.press('#q','Enter')};
  const close=()=>p.click('#researchClose');
  await ask('把单元划得更密，解还会不会变？');
  await p.waitForSelector('#items [data-code=K003] .retrievalTag:text("语义相近")');
  await p.waitForSelector('#questionScope:has-text("尚未核实能否回答")');
  await ask('收敛');await p.waitForSelector('#questionScope button:text("数值验证")');
  await p.click('#questionScope button:text("数值验证")');await p.waitForSelector('#questionScope button:text("恢复全部课题")');
  assert.equal(await p.inputValue('#topic'),'数值验证');await p.click('#questionScope button');
  await ask('把单元划得更密，解还会不会变？');
  await p.selectOption('#strategy','lexical');await p.waitForSelector('#items .blank');
  await p.selectOption('#strategy','vector');await p.waitForSelector('#items [data-code=K003]');
  await ask('W001');await p.waitForSelector('#wikiHits summary:text("W001")');
  await p.locator('#wikiHits summary').first().click();
  await p.locator('#wikiHits summary').nth(1).click();await click('回查这版卡片');
  await p.waitForSelector('#right select');await shot('research');
  for(const width of [960,1366,1920]){
   await p.setViewportSize({width,height:900});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  await p.setViewportSize({width:1366,height:880});
  await p.click('#rangeOpen');await click('示例 · P1 的 St 区间');
  await p.waitForSelector('#researchBody p:has-text("1 批在范围内")');
  assert.equal(await p.locator('#researchBody td:text("范围外")').count(),1);
  await close();await p.click('#timeOpen');await p.waitForSelector('#researchBody summary:has-text("K001")');await close();
  await p.click('#wikiOpen');await click('新建专题');
  for(const k of ['title','topic','tags','scope','rule','limits','next'])await p.fill('#researchBody [name='+k+']','虚构的核对专题'+k);
  await p.locator('.atomPick input').first().check();await click('保存草稿');await click('确认正文');
  await p.waitForSelector('#researchBody summary:has-text("本机已核")');await close();
  await p.click('#chatOpen');await p.waitForSelector('#connectNow');
  await p.fill('#apiSecret',['sk','dummy-local-only'].join('-'));await p.click('#connectNow');
  await p.waitForSelector('#disconnect');await p.fill('#talkText','我更正，二维抛物线入口应使用截面平均速度');await p.click('#sendTalk');
  await p.waitForSelector('#drafts h3:has-text("纠错候选")');await click('核实并登记');
  await p.waitForSelector('#chatMessage:has-text("仍需复核")');await p.click('#disconnect');await p.waitForSelector('#connectNow');
  await p.click('#chatClose');await p.click('#relationsOpen');await p.waitForSelector('#researchBody td:text("推断")');
  await close();await p.click('#stop');await p.waitForSelector('text=已停止。');
  assert.deepEqual(errors,[]);console.log('OK desktop vectors, topics, references, range, history, chat with stub, candidate registration, links');
 }catch(e){console.log((await p.locator('body').innerText()).slice(-650));throw e}
 finally{await b.close();if(proc.exitCode===null)proc.kill()}
})().catch(e=>{console.error(e);process.exit(1)})
