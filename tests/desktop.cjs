const {chromium}=require('playwright');
const {spawn}=require('child_process'),assert=require('assert/strict');
(async()=>{
 const proc=spawn("python",["-B","-m","tests.isolated_server"],{cwd:__dirname+"/../",windowsHide:true});
 proc.stderr.pipe(process.stderr);
 const url=await new Promise((res,rej)=>{proc.stdout.once('data',d=>res(d.toString().trim()));proc.once('exit',()=>rej(Error('startup failed')))});
 const b=await chromium.launch({executablePath:process.env.CHROME_PATH || undefined,headless:true,args:['--disable-background-networking','--no-first-run']})
 try{
 const p=await b.newPage({viewport:{width:1370,height:920}}),errors=[];
 p.setDefaultTimeout(3600);p.on('pageerror',e=>errors.push(e.message));p.on('dialog',d=>d.accept());
 await p.goto(url+'/library');await p.waitForSelector('[data-code=K001]');
 await p.screenshot({path:'artifacts/screenshots/knowledge-desktop.png'});
 const rows=()=>p.locator('.card').count();assert.equal(await rows(),3);
 assert.equal(await p.locator('input[type=file]').count(),0);
 for(const w of [1920,1366,1080,980]){
 await p.setViewportSize({width:w,height:810});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 }
 await p.fill('#q','雷诺数');await p.press('#q','Enter');await p.waitForFunction(()=>document.querySelectorAll('.card').length===1);assert(await p.locator('[data-code=K001]').isVisible());
 await p.click('#clear');await p.waitForSelector('[data-code=K002]');
 await p.click('[data-area=pending]');await p.waitForSelector('[data-code=E005]');assert.equal(await rows(),2);
 await p.click('#add');await p.selectOption('#type','经验');
 for(const [k,v] of Object.entries({name:'试验经验',subject:'试验课题',tags:'连续性',rule:'记录核对过程',scope:'试算阶段',limits:'仅供测试',source:'试验记录'})){await p.fill('#'+k,v)}
 await p.click('#save button[type=submit]');await p.waitForSelector('[data-code=E006][aria-pressed=true]');
 await p.getByText('确认收录',{exact:true}).click();await p.waitForSelector('[data-area=main][aria-pressed=true]');
 await p.getByText('修订条目',{exact:true}).click();await p.fill('#rule','记录复核过程');await p.click('#save button[type=submit]');await p.waitForSelector('[data-area=pending][aria-pressed=true]');
 await p.selectOption('#right select','1');await p.waitForSelector('text=记录核对过程');
 await p.getByText('回到最新版',{exact:true}).click();await p.getByText('停用',{exact:true}).click();
 await p.waitForSelector('[data-area=off][aria-pressed=true]');assert.equal(await rows(),1);
 await p.click('#stop');await p.waitForSelector('text=已停止。');
 assert.deepEqual(errors,[]);console.log('OK: desktop search, isolated suggestions, create, approve, edit, history, retire, exit')
 }finally{await b.close();if(proc.exitCode===null)proc.kill()}
})().catch(e=>{console.error(e);process.exit(1)})
