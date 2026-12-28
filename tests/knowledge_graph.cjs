// Desktop exercise with an isolated database and archived test material.
const {chromium}=require('playwright');
const path=require('node:path'),assert=require('node:assert/strict'),cp=require('node:child_process'),readline=require('node:readline');
const py=`from tempfile import TemporaryDirectory
from pathlib import Path
from tests.test_evidence import make_project
from server import Server,Library,Originals
from benchmarks.ontology_case import approve
from team_memory.memory_hub import examples,documents,replay
with TemporaryDirectory() as tmp:
    lib=Library(Path(tmp)/"sample.sqlite3")
    lib.seed()
    with Server(lib,0,Originals(make_project(tmp),"member")) as app:
        h=app.memory
        data=examples()[1]
        docs=documents(data)
        h._sources=lambda space:docs
        h._store("team").save_draft(replay(data),docs)
        approve(h)
        print(app.url,flush=True)
        while not app.stopping:app.handle_request()`;
const app=cp.spawn('python',['-B','-c',py],{cwd:path.resolve(__dirname,'..'),windowsHide:true,stdio:['ignore','pipe','inherit']});
(async()=>{
 let browser;
 try{
 const rl=readline.createInterface({input:app.stdout});
 const url=await new Promise(ok=>rl.once('line',ok));
 browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH || undefined});
 const page=await browser.newPage({viewport:{width:1440,height:960}});
 page.setDefaultTimeout(15000);
 const errors=[];page.on('pageerror',er=>errors.push(er.message));
 await page.goto(url+'/memory#team');
 await page.waitForSelector('#guideSteps b');
 assert.equal(await page.locator('#guideSteps b').count(),3);
 await page.click('#walkthrough summary');
 await page.waitForSelector('#guideExample:has-text("入口速度")');
 await page.screenshot({path:'artifacts/screenshots/memory-home.png'});
 await page.click('#graphView');
 await page.getByText(/可追溯的连线/).waitFor();
 await page.locator('#secondary input[type=search]').fill('圆管');
 await page.locator('.mapLine').first().click();
 await page.locator('.mapProof .quote').first().waitFor();
 assert.match(await page.locator('.mapProof').innerText(),/1\/2/);
 assert.doesNotMatch(await page.locator('.mapProof').innerText(),/2\/3/);
 await page.locator('.mapProof .mapVersions').first().click();
 await page.locator('.mapHistory .mapVersion').first().waitFor();
 await page.locator('.mapNode').first().click();
 await page.locator('#secondary details').first().locator('summary').click();
 await page.locator('#secondary .quote').first().waitFor();
 assert.equal(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),true);
 await page.screenshot({path:'artifacts/screenshots/knowledge-graph.png'});
 await page.setViewportSize({width:390,height:844});
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'mobile graph');
 await page.setViewportSize({width:1440,height:960});
 await page.click('#taxView');
 await page.getByText(/审核概念、关系和说法/).waitFor();
 await page.waitForSelector('#guideSteps:has-text("叫法")');
 await page.click('#maintView');
 await page.waitForSelector('#secondary:has-text("对照新旧结论")');
 await page.waitForSelector('#guideSteps:has-text("重复")');
 await page.click('#revView');
 await page.waitForSelector('#secondary:has-text("检查一批结论")');
 await page.screenshot({path:'artifacts/screenshots/memory-revision.png'});
 await page.click('#homeView');
 await page.check('#lessons');
 await page.fill('#question','圆管的中心峰值怎么换算截面均速？');
 await page.click('#ask button');
 await page.getByText('过往尝试与经验').waitFor();
 assert.match(await page.locator('#result').textContent(),/1\/2/);
 await page.uncheck('#useGraph');await page.click('#ask button');
 await page.getByText('过往尝试与经验').waitFor();
 assert.doesNotMatch(await page.locator('#result').textContent(),/沿关系补入/);
 await page.click('#demo');
 await page.locator('#graphView').waitFor({state:'hidden'});
 await page.locator('#findOptions').waitFor({state:'hidden'});
 await page.waitForSelector('#guideSteps:has-text("示例")');
 await page.click('#labView');
 await page.waitForSelector('#secondary:has-text("W 批")');
 await page.waitForSelector('#guideSteps:has-text("虚构数据")');
 await page.click('#homeView');
 await page.waitForSelector('#demoPanel');
 await page.waitForSelector('body:not(.busy) #demoPanel');
 await page.waitForSelector('#source b');
 await page.screenshot({path:'artifacts/screenshots/memory-demo.png'});
 for(const width of [1080,760,390]){
  await page.setViewportSize({width,height:850});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'width '+width);
 }
 assert.equal(await page.locator('#warn').isVisible(),false);
 assert.deepEqual(errors,[]);
 page.on('dialog',d=>d.accept());await page.click('#stop');
 await page.locator('.blank').waitFor();
 console.log('OK graph, provenance, past attempts, search toggle, isolated demo');
 }finally{if(browser)await browser.close();if(app.exitCode===null)app.kill()}
})().catch(e=>{console.error(e);process.exitCode=1});
