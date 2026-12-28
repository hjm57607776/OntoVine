'use strict';
const query=(action,data={})=>api('calculations/'+action,data);
const states={approved:'已核准',pending:'待核准',paused:'已暂停',stale:'需重查原件',available:'可用',active:'已关联',review:'等你核对',dismissed:'已排除'};
const badge=s=>make('span',states[s]||s,'state '+s);
const numeric=v=>v==null?'—':typeof v==='number'?String(Number(v.toPrecision(8))):String(v);
const stamp=v=>v?new Date(v).toLocaleString('zh-CN',{hour12:false}):'';
const label=r=>(r.kind==='run'?r.batch+' 批复算':r.kind==='citation'?'引用答复':'St 比较')+' · '+r.id.slice(-7);
let data,current,plan,target,busy=false;
async function act(fn){
 if(busy)return;
 busy=true;document.querySelector('main').inert=true;
 const warn=$('create').open?'newError':$('correction').open?'fixError':'warn';
 $(warn).textContent='';msg('');
 try{await fn()}
 catch(err){
  const text=err.message||'操作未完成，请重新核对项目状态。';
  if(warn==='warn'||!$(warn).closest('dialog').open)msg(text);else $(warn).textContent=text;
 }finally{busy=false;document.querySelector('main').inert=false}
}
function sourceLink(ref,text){
 const a=make('a',text,'jump');
 a.href='/evidence#'+encodeURIComponent(ref.code)+':'+ref.version+(ref.first?':'+ref.first+'-'+(ref.last||ref.first):'');
 a.target='_blank';a.rel='noopener';return a;
}
function choices(id,items){
 const select=$(id),old=select.value;
 select.replaceChildren(...items.map(([value,text])=>new Option(text,value)));
 if(items.some(p=>p[0]===old))select.value=old;
}
function inputMode(){
 const custom=$('preset').value==='manual';
 $('manual').hidden=!custom;
 for(const id of ['batch','card','series','reference'])$(id).required=custom;
}
function openRun(){
 const {hits,batches}=data.catalog;
 choices('preset',[...batches.map(b=>[b,b+' 批 · 已登记的工况和时序']),['manual','自行选择项目原件']]);
 for(const id of ['card','series','reference']){
  const items=hits.filter(r=>(id==='series'?/\.csv$/i:/\.txt$/i).test(r.path));
  choices(id,[['','选择已保存的原件'],...items.map(r=>[r.code,r.path.split('/').pop()+' · '+r.code+' v'+r.version])]);
 }
 if(!$('reference').value&&hits.some(r=>r.code==='P1'))$('reference').value='P1';
 inputMode();$('newError').textContent='';$('create').showModal();
}
function viewRecords(){
 $('count').textContent=data.records.length+' 份';
 $('records').replaceChildren(...data.records.map(r=>{
  const b=button('',()=>act(()=>openRecord(r.id)),'record');
  b.setAttribute('aria-pressed',String(r.id===current));
  b.append(group('row',make('b',label(r)),make('span','','push'),badge(r.status)),make('small',stamp(r.created_at)+' · '+r.actor));return b;
 }));
 if(!data.records.length)$('records').append(make('p','暂无记录。'));
 const options=data.records.filter(r=>r.kind==='run'&&r.status==='approved').map(r=>[r.id,label(r)]);
 choices('left',options);
 choices('right',options.length<2?[['','暂无可对照的批次']]:options);
 $('left').disabled=$('right').disabled=options.length<2;
 if(options.length>1&&$('left').value===$('right').value)$('right').selectedIndex=$('left').selectedIndex===0?1:0;
 $('compareBtn').disabled=options.length<2;
 if(options.length<2)$('compareBtn').textContent='还需 '+(2-options.length)+' 份已核记录';
 else $('compareBtn').textContent='生成比较草稿';
}
function correction(node){
 target=node.id;plan=null;
 $('targetLabel').textContent='要核对的内容　'+node.label;
 $('reason').value='';$('fixError').textContent='';resetPreview();$('correction').showModal();
}
function resetPreview(){
 plan=null;$('impact').replaceChildren();$('previewBtn').textContent='预览影响';$('previewBtn').disabled=false;
}
function showPreview(p){
 const impact=$('impact'),paths=group('paths');impact.replaceChildren(make('h3','将暂停 '+p.affected.length+' 项'));
 for(const id of p.affected){
  const path=p.paths[id]||[id];
  paths.append(make('p',path.map(k=>p.labels[k]||k).join(' → '),'note'));
 }
 if(p.history&&(p.history.mine.length||p.history.others)){
  impact.append(make('p','其中有 '+p.history.mine.length+' 条我的聊天答复，另有 '+p.history.others+' 条其他或未登记归属的答复。','subtle'));
 }
 const keep=make('details');keep.append(make('summary','保持可用 · '+p.retained.length+' 项'),
  make('p',p.retained.map(id=>p.labels[id]||id).join('、'),'keep'));
 const ck=make('input');ck.type='checkbox';ck.id='confirmImpact';
 ck.onchange=()=>{$('previewBtn').disabled=!ck.checked};
 const consent=make('label',' 我已核对哪些计算、比较和答复会暂停');consent.prepend(ck);
 paths.append(keep);impact.append(paths,consent);$('previewBtn').disabled=true;$('previewBtn').textContent='确认暂停';
}
function nodeView(node,names,boxes){
 const box=make('details','','node');boxes.set(node.id,box);
 const head=make('summary');
 head.append(make('span',node.label),make('span','','push'),make('span',numeric(node.value)+(node.value!=null&&node.unit&&node.key!=='time'?' '+node.unit:''),'num'),badge(node.status));
 const panel=group('info');
 if(node.formula)panel.append(make('p',node.formula));
 if(node.depends.length){
  const links=group('links',make('small','这一步用到了'));
  for(const id of node.depends){
   const local=names.get(id);
   if(local)links.append(button(local,()=>{const el=boxes.get(id);el.open=true;el.scrollIntoView({block:'center'})}));
   else links.append(make('span',id,'subtle'));
  }
  panel.append(links);
 }
 for(const ref of node.refs){
  const lines=ref.first?' · 第 '+ref.first+(ref.last&&ref.last!==ref.first?'–'+ref.last:'')+' 行':'';
  panel.append(group('links',sourceLink(ref,ref.code+' v'+ref.version+lines+(ref.column?' · '+ref.column:''))));
 }
 if(node.status==='available')panel.append(button('提出更正',()=>correction(node)));
 panel.append(make('small','步骤编号　'+node.id,'subtle'));
 box.append(head,panel);return box;
}
function drawRecord(r){
 const pane=$('detail');
 const heading=group('row',make('h2',label(r)),badge(r.status),make('span','','push'));
 if(r.status==='pending')heading.append(button('核准记录',()=>act(async()=>{
  if(!confirm('已核对输入、计算依据和适用范围，确认核准这份记录？'))return;
  await query('approve',{id:r.id,checked:true});await reload(r.id);toast('记录已核准');
 }),'primary'));
 pane.replaceChildren(heading,make('p',r.actor+' 创建于 '+stamp(r.created_at)+' · 记录编号 '+r.id,'subtle'));
 if(r.approved_by)pane.append(make('p','核准人 '+r.approved_by+' · '+stamp(r.approved_at),'subtle'));
 if(r.method)pane.append(make('p','计算方法　'+r.method,'subtle'));
 if(r.status==='pending')pane.append(make('p','这是系统算出的草稿。请展开下方计算步骤，核对材料、单位和时间段。确认无误后，点上方「核准记录」。','hintText'));
 if(r.warning)pane.append(make('p',r.warning,'note'));
 const metrics=group('metrics');
 const fields=r.kind==='run'?[['speed','均速 · m/s'],['re','雷诺数 Re'],['frequency','频率 · Hz'],['st','斯特劳哈尔数 St']]:[['delta_st','St 差值 · 本次减对照']];
 for(const [key,name] of fields)metrics.append(group('',make('small',name),make('b',numeric(r.values[key]))));
 if(r.kind==='run')pane.append(make('p','Re 用来描述流动状态。St 把频率、直径和速度换算成一个没有单位的数，便于比较不同工况。下方每个数值都可以展开看公式。','hintText'));
 if(r.kind==='citation'){
  pane.append(make('h3',r.question),make('p',r.answer||'当前引用已暂停，请核对上游依据。','info'));
 }else pane.append(metrics);
 if(r.status==='approved'&&r.kind!=='citation')pane.append(citationForm(r));
 if(r.kind==='run'){
  const versions=data.records.filter(x=>x.kind==='run'&&x.batch===r.batch&&x.id!==r.id);
  if(versions.length){
   const history=group('links',make('small','同批其他输入'));
   for(const x of versions)history.append(button(label(x)+' · '+states[x.status],()=>act(()=>openRecord(x.id))));
   pane.append(history);
  }
 }
 if(r.parents?.length){
  const chain=group('links',make('small',r.kind==='citation'?'答复依据':'比较依据'));
  for(const id of r.parents){
   const parent=data.records.find(x=>x.id===id);
   chain.append(button(parent?label(parent):id,()=>act(()=>openRecord(id))));
  }
  pane.append(chain);
 }
 if(r.sources?.length){
  const refs=make('details');refs.append(make('summary','原件与版本 · '+r.sources.length+' 份'));
  for(const s of r.sources){
   refs.append(group('links',sourceLink(s,(s.name||s.code)+' · v'+s.version),make('small',s.valid?'已核对':'需重查')),
    make('p',s.sha256,'subtle'));
  }
  pane.append(refs);
 }
 if(r.peaks?.length){
  const peaks=make('details');peaks.append(make('summary','同一周期位置的波峰 · '+r.peaks.length+' 个'),
   make('p',r.peaks.map(p=>'第 '+p.line+' 行 / '+p.time+' s').join('　·　')));
  pane.append(peaks);
 }
 const names=new Map(r.nodes.map(n=>[n.id,n.label])),boxes=new Map();
 const nodes=group('');nodes.id='nodes';
 nodes.append(make('h3','每一步怎么算出来的？'),make('p','展开一项看它用了哪些数据。发现问题就点「提出更正」，先预览哪些结论会受影响。'));
 for(const n of r.nodes)nodes.append(nodeView(n,names,boxes));
 pane.append(nodes);
}
function citationForm(r){
 const box=make('details');box.append(make('summary','保存带出处的数值答复'));
 const f=make('form'),q=make('input'),item=make('select');
 q.required=true;q.maxLength=300;q.placeholder='填写原始问题，答复按所选量和值生成';q.setAttribute('aria-label','引用问题');
 for(const n of r.nodes)if(['st','re','frequency','speed','periods','duration','diameter','nu','umax','integration','step','delta_st'].includes(n.key))
  item.add(new Option(n.label+' · '+numeric(n.value)+' '+(n.unit||''),n.key));
 item.setAttribute('aria-label','引用量');f.id='cite';f.append(q,item,make('button','核对并保存答复','primary'));
 f.onsubmit=e=>{
  e.preventDefault();act(async()=>{
   if(!confirm('确定所选数值和适用范围能回答这个问题？上游依据变化时这份答复会一起复核。'))return;
   const result=await query('cite',{id:r.id,key:item.value,question:q.value.trim(),checked:true});
   await reload(result.id);toast('已保存带出处的答复');
  });
 };
 box.append(f);return box;
}
function showHistoryMode(value){
 $('runsPanel').hidden=value;$('historyPanel').hidden=!value;
 $('runsTab').setAttribute('aria-pressed',String(!value));
 $('historyTab').setAttribute('aria-pressed',String(value));
 $('newRun').hidden=value;
}
function viewRun(id){
 showHistoryMode(false);
 window.history.replaceState(null,'',location.pathname);
 return act(async()=>{await reload(id);$('detail').scrollIntoView({block:'start'})});
}
function chooseLink(link,decision){
 const prompts={
  confirm:'我已核对问题、批次和出处，确定这条回答用到了这个数值。以后该数值被暂停，这条回答也会暂停。',
  dismiss:'这条回答没有引用这项计算。排除后，它不会随这项计算一起暂停。确认排除？',
  reset:'撤销这次人工判断，重新按系统的识别结果处理？'
 };
 if(!confirm(prompts[decision]))return;
 act(async()=>{
  await query('history_decide',{id:link.id,decision,checked:true});
  await reload(current);toast('已更新这条聊天的计算依据。');
 });
}
function historyCard(item){
 const card=group('chatItem',group('row',make('h3',item.question||'未记录问题'),make('span','','push'),badge(item.status)),
  make('small',stamp(item.created_at)),make('p',item.answer||'计算依据正在复核。为避免误用，暂不展示这条答复。',item.answer?'chatAnswer':'note'));
 card.dataset.history=item.id;
 for(const link of item.links){
  const source=data.records.find(x=>x.id===link.record_id);
  const name=link.batch+' · '+link.label;
  const mark={auto:'自动识别',confirmed:'你已确认',candidate:'可能引用',dismissed:'已排除'}[link.decision];
  const line=group('links',make('b',name),make('small',mark+'　'+(states[link.status]||'')));
  if(source)line.append(button('核对计算记录',()=>viewRun(source.id)));
  if(link.decision==='candidate')line.append(button('确认引用',()=>chooseLink(link,'confirm'),'primary'));
  if(['candidate','auto'].includes(link.decision))line.append(button('排除误认',()=>chooseLink(link,'dismiss')));
  else line.append(button('撤销人工判断',()=>chooseLink(link,'reset')));
  card.append(line,make('p',link.reason,'subtle'));
 }
 for(const id of item.events||[]){
  const event=data.events.find(x=>x.id===id);
  if(event)card.append(make('p',(event.active?'暂停原因　':'已解除　')+event.reason,'subtle'));
 }
 return card;
}
let chatItems=[];
function paintHistory(focus){
 const filter=$('historyFilter').value;
 const visible=chatItems.filter(item=>filter==='all'||item.status===filter||(filter==='blocked'&&['paused','stale'].includes(item.status)));
 $('historyList').replaceChildren(...visible.map(historyCard));
 if(!visible.length)$('historyList').append(make('p',chatItems.length?'这个筛选条件下没有回答。':'还没找到相关聊天。核准一份复算后，知藤会检查已有和新保存的知识库对话。','intro'));
 if(focus){
  const target=[...$('historyList').children].find(x=>x.dataset.history===focus);
  if(target){target.classList.add('focusChat');target.scrollIntoView({block:'center'})}
 }
}
async function showHistory(id){
 chatItems=[];
 $('historyList').replaceChildren();$('chatSummary').textContent='正在核对聊天中的批次、数值和原始记录…';
 showHistoryMode(true);
 const result=await query('history');
 chatItems=result.items;
 $('chatSummary').textContent='已检查我的 '+result.scanned+' 条答复，找到 '+chatItems.length+' 条关联或线索。'
  +(result.anonymous?'另有 '+result.anonymous+' 条旧答复未登记归属，只统计影响，不展示原文。':'');
 if(id)$('historyFilter').value='all';
 paintHistory(id);
}
function openHistory(id){
 window.history.replaceState(null,'',location.pathname+'#history'+(id?'='+encodeURIComponent(id):''));
 act(()=>reload(current));
}
$('historyFilter').onchange=()=>paintHistory();
$('historyTab').onclick=()=>openHistory();
$('runsTab').onclick=()=>viewRun(current);
$('eventLink').onclick=()=>act(async()=>{
 window.history.replaceState(null,'',location.pathname);showHistoryMode(false);
 await reload(current);$('eventLog').focus();$('eventLog').scrollIntoView({block:'center'});
});
$('demoGuide').onclick=()=>{
 const open=$('example').hidden;
 $('example').hidden=!open;$('demoGuide').setAttribute('aria-expanded',String(open));
 $('demoGuide').textContent=open?'收起例子':'用例子看一遍';
};
$('exampleToggle').onclick=()=>{
 const toggle=$('exampleToggle'),paused=toggle.getAttribute('aria-pressed')!=='true';
 toggle.setAttribute('aria-pressed',String(paused));toggle.textContent=paused?'还原示例':'模拟时间列出错';
 $('example').classList.toggle('problem',paused);
 const labels=paused?['时间单位有误','频率需重算','St 暂停使用','隐藏受影响的答复']:['采样时间列','频率 3 Hz','St = 0.30','“A 批的 St 是 0.30”'];
 document.querySelectorAll('.sampleFlow b').forEach((b,i)=>{b.textContent=labels[i]});
 $('sampleResult').textContent=paused?'时间算错了，频率就不可靠。St 用了频率，引用它的回答也要停用。直径和速度没用到时间列，仍可使用。':'直径和速度来自工况卡。它们不需要时间列，仍然可以使用。';
};
function drawEvents(){
 $('eventCount').textContent=data.events.filter(e=>e.active).length+' 项生效';
 $('events').replaceChildren(...data.events.map(e=>{
  const box=group('event',group('row',make('b',e.label||e.target),make('span','','push'),badge(e.active?'paused':'已解除')),
   make('p',e.reason),make('small',stamp(e.opened_at)+' · '+e.actor+' · 影响 '+e.affected.length+' 项'));
  const affected=new Set(e.affected);
  const trace=make('details');
  trace.append(make('summary','查看当时新增暂停的记录'));
  for(const r of data.records){
   const fields=Object.entries(r.node_labels).filter(([id])=>affected.has(id)).map(([,name])=>name);
   if(fields.length)trace.append(group('links',button(label(r),()=>act(async()=>{
    await openRecord(r.id);$('detail').scrollIntoView({block:'start'});
   })),make('small',fields.join('、'))));
  }
  const chatIds=e.affected.filter(key=>key.startsWith('H'));
  if(chatIds.length)trace.append(group('links',make('small','当时还有 '+chatIds.length+' 条聊天答复受到影响。'),button('查看我的聊天',()=>openHistory())));
  if(!affected.size)trace.append(make('p','当时相关计算项已因其他原因暂停。'));
  box.append(trace);
  if(e.active)box.append(group('links',button('复核后解除',()=>act(async()=>{
   if(!confirm('已重新核对原件和依赖，确认解除这次暂停？其他暂停原因仍然有效。'))return;
   const result=await query('restore',{event:e.id,checked:true});await reload(current);toast('本次恢复 '+result.restored.length+' 项');
  }))));
  else box.append(make('p','解除人 '+e.restored_by+' · '+stamp(e.ended_at),'subtle'));
  return box;
 }));
 if(!data.events.length)$('events').append(make('p','尚无纠错记录。'));
}
async function openRecord(id){
 const r=await query('detail',{id});current=r.id;viewRecords();drawRecord(r);
}
async function reload(id){
 if(!$('historyPanel').hidden){
  chatItems=[];$('historyList').replaceChildren();$('chatSummary').textContent='正在核对最新状态…';
 }
 data=await query('state');
 const summary=data.history_summary;
 $('chatCount').textContent=summary&&(summary.paused||summary.review||summary.stale)?' · '+(summary.paused+summary.review+summary.stale)+' 条需核对':'';
 const r=data.records.find(x=>x.id===id)||data.records[0];
 if(r)await openRecord(r.id);
 else viewRecords();
 drawEvents();
 if(!r){
  const start=group('workflow');
  const steps=[
   ['1　你选材料',data.catalog.batches.length?'先选 A 批示例，不需要准备文件。':'在原件管理中保存基准定义、工况卡和升力时序，再选择同一批材料。'],
   ['2　知藤计算','从表格读取时间和数值，按公式算出速度、频率、Re 和 St。'],
   ['3　你来核对','对照原文确认无误后再核准。核准后才能比较和引用。']
  ];
  for(const [title,text] of steps)start.append(group('',make('strong',title),make('p',text)));
  $('detail').replaceChildren(make('h2','第一次怎么用？'),start,button('选择复算材料',openRun,'primary'));
  const a=make('a','去保存原件','jump');a.href='/evidence';$('detail').append(a);
 }
 if(location.hash.startsWith('#history'))await showHistory(location.hash.split('=')[1]);
 else showHistoryMode(false);
}
for(const b of document.querySelectorAll('[data-close]'))b.onclick=()=>b.closest('dialog').close();
$('preset').onchange=inputMode;$('reason').oninput=resetPreview;
$('newRun').onclick=()=>{if(data)openRun()};$('refresh').onclick=()=>act(()=>reload(current));
$('newForm').onsubmit=e=>{
 e.preventDefault();act(async()=>{
  const v=$('preset').value==='manual'?{batch:$('batch').value.trim(),card_code:$('card').value,series_code:$('series').value,reference_code:$('reference').value}:{batch:$('preset').value};
  const r=await query('run',v);$('create').close();await reload(r.id);toast('已保存复算记录');
 });
};
$('compare').onsubmit=e=>{
 e.preventDefault();act(async()=>{
  const left=$('left').value,right=$('right').value;
  if(left===right)throw Error('请选择两份不同的复算记录。');
  const r=await query('compare',{left,right});await reload(r.id);toast('已生成比较草稿');
 });
};
$('fixForm').onsubmit=e=>{
 e.preventDefault();act(async()=>{
  const reason=$('reason').value.trim();
  if(!plan){
   const p=await query('preview',{target,reason});
   if($('reason').value.trim()===reason){plan=p;showPreview(p)}
  }else if($('confirmImpact').checked){
   const token=plan.token;resetPreview();
   const res=await query('apply',{target,reason,token,checked:true});$('correction').close();
   await reload(current);toast('已暂停 '+res.paused.length+' 项');
  }
 });
};
if(projectId)$('projectName').textContent=projectId+' / '+projectUser+'　·　圆柱绕流后处理';
if(sharedMode){
 $('refresh').title='查看同事最近的核准、暂停和恢复操作';
 document.addEventListener('visibilitychange',()=>{
  if(!document.hidden&&!$('historyPanel').hidden&&!busy){
   act(()=>reload(current));
  }
 });
}
const initialRecord=location.hash.match(/^#record=([RDQ][0-9a-f]{24})$/)?.[1];
act(()=>reload(initialRecord));
