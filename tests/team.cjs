const {chromium}=require('playwright');
const {spawn}=require('child_process'),assert=require('assert/strict');
(async()=>{
 const proc=spawn("python",["-B","-m","tests.isolated_server"],{cwd:__dirname+"/../",windowsHide:true});
 proc.stderr.pipe(process.stderr);
 const url=await new Promise((res,rej)=>{proc.stdout.once('data',d=>res(d.toString().trim()));proc.once('exit',()=>rej(Error('startup failed')))});
 const b=await chromium.launch({executablePath:process.env.CHROME_PATH || undefined,headless:true,args:['--disable-background-networking','--no-first-run']});
 const p=await b.newPage({viewport:{width:1366,height:870}}),errors=[];
 p.setDefaultTimeout(3600);p.on('pageerror',e=>{console.log(e.message);errors.push(e.message)});p.on('dialog',d=>d.accept());
 const shot=name=>p.screenshot({path:'artifacts/screenshots/'+name+'.png'});
 const click=async text=>p.getByText(text,{exact:true}).filter({visible:true}).first().click();
 try{
  await p.goto(url+'/library');await p.click('#cases');await p.click('#sample');await click('核实并记录这次纠错');await p.waitForSelector('#caseList .box');
  await p.locator('#caseList summary').first().click();await click('登记同源转述');await p.waitForSelector('text=来源记录　2');
  await p.locator('#caseList summary').nth(1).click();await click('复核通过');await p.waitForSelector('text=本机已核 · v2');
  await p.locator('#caseList summary').nth(1).click();await click('允许新成员查阅方法');await p.waitForSelector('text=新成员可见');
  await p.locator('#caseList summary').nth(2).click();await click('复核通过');await p.waitForSelector('text=本机已核 · v2');
  await shot('team-case');await p.click('#closeCase');
  await p.fill('#q','St');await p.press('#q','Enter');await p.waitForSelector('#matches details');assert.equal(await p.locator('#matches details').count(),2);
  await p.click('#matches a');await p.waitForSelector('#batch option[value=B]',{state:'attached'});await p.selectOption('#batch','B');
  await p.fill('#speed','1.5');await p.fill('#periods','7');await p.click('#checkMethod');
  await p.waitForSelector('text=所填速度与本批');await p.waitForSelector('text=所填周期数');await click('避免误用');await p.waitForSelector('text=已记录　避免误用');
  await p.selectOption('#profile','uniform');await p.selectOption('#timing','unknown');await p.click('#checkMethod');
  await p.waitForSelector('text=均匀入口不套用');await p.waitForSelector('text=能否提供可确认');
  await p.click('#checkMethod');await p.waitForSelector('text=输出时间仍未确认');
  assert.equal(await p.locator('#adviceList').getByText('能否提供可确认',{exact:false}).count(),0);
  await p.waitForSelector('#tasks option:nth-child(2)',{state:'attached'});
  await p.reload();await p.waitForSelector('#tasks option:nth-child(2)',{state:'attached'});
  await p.selectOption('#tasks',{index:1});await p.click('#continueTask');await p.waitForSelector('#taskStatus:text("已恢复")');
  assert.equal(await p.inputValue('#batch'),'B');assert.equal(await p.inputValue('#timing'),'unknown');assert.equal(await p.inputValue('#profile'),'uniform');
  assert.equal(await p.locator('#adviceList .box').count(),0);
  await p.click('#checkMethod');await p.waitForSelector('text=输出时间仍未确认');
  await p.click('#freshTask');await p.fill('#taskName','B 第二个核对');await p.click('#saveTask');
  await p.waitForSelector('#tasks option:nth-child(3)',{state:'attached'});
  for(const width of [960,1366]){
   await p.setViewportSize({width,height:900});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  await shot('team-resume');await p.click('#finishTask');
  await p.waitForSelector('#tasks option:nth-child(3)',{state:'detached'});await p.click('#back');
  await p.click('#cases');await p.click('#manual');
  await p.locator('#entry select').first().selectOption('T1');await p.selectOption('[name=caseTopic]','理论研究');
  const fill=async(sel,values)=>{
    const elements=p.locator(sel);assert.equal(await elements.count(),values.length);
    for(const [i,v] of values.entries())await elements.nth(i).fill(v);
  };
  await fill('#entry form > label > input',['T-101','能否归因于侧壁？','已有结论','尚缺证据','需要排除数值误差','先检查边界','通道研究','改变通道高度','核对边界条件','排除混杂','缺工况时暂停']);
  await p.click('#entry button');await p.waitForSelector('#caseList h2:has-text("T-101")');
  await p.locator('#caseList .box').first().getByText('再提炼一条方法').click();
  await fill('#caseList form input',['核对数值误差','数值敏感性','网格条件不同','做网格对照','核对离散误差','缺网格时暂停']);
  await p.click('#caseList form button');await p.waitForSelector('#caseList .box:first-child summary:has-text("核对数值误差")');
  await p.locator('#caseList .box').first().locator('summary').nth(1).click();await click('复核通过');
  await p.waitForSelector('#caseList .box:first-child .badge:text("本机已核")');await p.click('#closeCase');
  await p.fill('#q','归因');await p.press('#q','Enter');await p.waitForSelector('#matches summary:text("先检查边界")');assert.equal(await p.locator('#matches details').count(),1);
  await p.waitForSelector('#matches .tint');assert((await p.locator('#matches .tint').innerText()).includes('尚缺证据'));
  await p.selectOption('#topic','圆柱绕流');await p.waitForSelector('#matches',{state:'hidden'});
  await p.selectOption('#topic','理论研究');await p.waitForSelector('#matches summary:text("先检查边界")');
  await p.click('#cases');await p.click('#manual');await p.locator('#entry select').first().selectOption('A');
  await fill('#entry form > label > input',['转述-12','入口速度取哪个','峰值','平均速度','同一个复核','核对均速','参考量','二维通道','先查工况','定义限定','其他剖面要停']);
  await p.click('#entry form button');await p.waitForSelector('#relatedCases');
  await click('仅登记为 R-01 的转述');await p.waitForSelector('text=来源记录　3');await p.click('#closeCase');
  await p.goto(url+'/evidence');
  await p.click('#archive');
  await p.setInputFiles('#file',{name:'复核纪要.txt',mimeType:'text/plain',buffer:Buffer.from('虚构复核摘录。入口最大流速，St 为 0.20，后来采用截面均速，St 为 0.30。')});
  await p.click('#upload button[type=submit]');await p.waitForSelector('#saving',{state:'hidden'});
  await p.click('#back');await p.click('#cases');await p.click('#manual');
  const src=await p.locator('#entry select').first().locator('option').last().getAttribute('value');
  assert(src.startsWith('X'));await p.locator('#entry select').first().selectOption(src);
  await fill('#entry form > label > input',['组会摘录-9','分母口径','入口最大流速，St 为 0.20','截面均速，St 为 0.30','另见纪要','核查截面','通道','抛物线','查均速','基准口径','其他剖面停']);
  await p.click('#entry form button');await p.waitForSelector('#relatedCases:has-text("无共同原件")');
  await p.click('#relatedCases button:text("暂存待查")');await p.waitForSelector('text=来源待核　1');
  await p.reload();await p.click('#cases');await click('重新核对来源');await p.waitForSelector('#originWhy');
  await p.fill('#originWhy','已请复核人核实为同一次改判。');await shot('team-origin');
  await click('仅登记为 R-01 的转述');await p.waitForSelector('text=来源记录　4');await p.click('#closeCase');
  await p.click('a[href="/structure"]');await p.waitForSelector('#board tbody td');
  for(const width of [980,1100,1366]){
   await p.setViewportSize({width,height:900});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  await shot('team-structure');
  await p.click('#queue');await p.fill('#term','入口速度');await p.fill('#why','材料未说明是峰值还是平均值');await p.click('#propose button');await p.waitForSelector('#proposals .box');
  await p.selectOption('#choice','new');await p.fill('#term','边界条件');await p.fill('#why','需要单独限定入口边界。');await p.click('#propose button');
  await p.waitForFunction(()=>document.querySelectorAll('#proposals .box').length===2);
  await p.locator('#proposals .box').first().getByText('新增定义').click();
  await p.fill('#desc','对边界上的物理量施加的约束');await p.selectOption('#parent','Condition');
  await p.click('#accept');await p.check('#approve');await p.click('#accept');await p.waitForSelector('#board strong:text-is("边界条件")');
  await p.waitForFunction(()=>document.querySelector('#ver').value==='2');
  await p.click('#new');await p.fill('#defName','边界条件');await p.fill('#desc','重复测试');await p.fill('#reason','重复测试');await p.click('#accept');await p.waitForSelector('#error:not(:empty)');await p.click('#cancel');
  await p.locator('#tabs button').nth(2).click();
  for(const [type,name] of [['Activity','仿真复核'],['Material','工况说明']]){
    await p.click('#new');await p.selectOption('#type',type);await p.fill('#instance',name);await p.click('#accept');await p.waitForSelector('#board tbody td');
    await p.waitForSelector('#editDef',{state:'hidden'});
  }
  await p.locator('#tabs button').nth(3).click();await p.click('#new');await p.selectOption('#predicate','uses');await p.click('#accept');
  await p.waitForSelector('text=类型不符');await p.selectOption('#from',{index:1});await p.selectOption('#to',{index:0});await p.click('#accept');await p.check('#approve');
  await shot('team-direction');await p.click('#accept');await p.waitForSelector('#board tbody td');
  const dl=p.waitForEvent('download');await p.click('#export');assert.match((await dl).suggestedFilename(),/\.jsonld$/);
  await p.click('#infer');await p.waitForSelector('#facts td:text("可追溯到材料")');
  await p.waitForSelector('#facts td:text("带有适用条件的方法")');await p.waitForSelector('#facts td:text("另有同源转述")');await p.click('#hideRules');
  await p.locator('#tabs button').first().click();
  let parent='Material';
  for(const [label,policy] of [['工况材料','batch'],['仿真工况','simulation']]){
   await p.click('#new');await p.fill('#defName',label);await p.fill('#desc','仿真检查');await p.fill('#reason','本地核验');
   if(parent==='Material')await p.selectOption('#parent',parent);
   else await p.selectOption('#parent',{label:parent});
   await p.selectOption('#policy',policy);await p.click('#accept');await p.check('#approve');await p.click('#accept');
   await p.waitForSelector('#board strong:text-is("'+label+'")');parent=label;
  }
  await p.locator('#tabs button').nth(2).click();await p.click('#new');
  await p.selectOption('#type',{label:'仿真工况'});await p.fill('#instance','检查本批工况');
  await p.selectOption('#src','A-CL');await p.click('#accept');await p.waitForSelector('#error:text("运动黏度")');
  await p.selectOption('#src','A');await p.click('#accept');await p.waitForSelector('#board td:text("检查本批工况")');
  await p.goto(url+'/library');await p.click('#cases');
  const card=p.locator('#caseList .box').filter({hasText:'R-01'}).last();
  const first=async()=>card.locator('summary').nth(1).click();
  await first();await card.getByText('修订方法',{exact:true}).first().click();
  await card.locator('form input').first().fill('复查入口与时间窗');await card.locator('select[name=gate]').selectOption('both');
  await card.locator('form input').last().fill('加入时间窗限制');await card.getByText('提交修订并送审').click();
  await p.waitForSelector('#caseList .badge:text("待复核 · v4")');await first();
  await card.getByText('查看版本',{exact:true}).first().click();await p.waitForSelector('text=修订依据　加入时间窗限制');
  await card.getByText('复核通过',{exact:true}).first().click();await p.waitForSelector('#caseList .badge:text("本机已核 · v5")');
  await p.goto(url+'/evidence#check');await p.waitForSelector('#batch option[value=B]',{state:'attached'});await p.selectOption('#batch','B');
  await p.click('#checkMethod');await p.waitForSelector('text=请人工核实其余条件');
  assert.deepEqual(errors,[]);await p.click('#stop');await p.waitForSelector('text=已停止。');
  console.log('OK: correction → review → query → batch guidance, proposal → review → add → duplicate → directed link → JSON-LD');
 }catch(e){console.log((await p.locator('body').innerText()).slice(-670));throw e}
 finally{await b.close();if(proc.exitCode===null)proc.kill()}
})().catch(e=>{console.error(e);process.exit(1)})
