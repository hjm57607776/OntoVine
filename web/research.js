'use strict';
const bodyR=$('researchBody'),dlgR=$('researchDialog');
function labelR(text,node){const l=make('label',text);l.append(node);return l}
function selectR(id,opts){
 const el=make('select');el.id=id;
 for(const [k,text] of Object.entries(opts))el.add(new Option(text,k));return el;
}
function textR(id,hint,type='text'){const el=make('input');el.id=id;el.type=type;el.placeholder=hint;return el}
function tableR(labels,rows){
 const tab=make('table'),head=make('tr');
 for(const t of labels)head.append(make('th',t));tab.append(head);
 for(const r of rows){const tr=make('tr');for(const x of r){const td=make('td');td.append(x);tr.append(td)}tab.append(tr)}
 return tab;
}
function startR(title){
 $('researchTitle').textContent=title;$('researchError').textContent='';bodyR.replaceChildren();
 if(!dlgR.open)dlgR.showModal();
}
function actionR(fn){return async()=>{try{$('researchError').textContent='';await fn()}catch(e){$('researchError').textContent=e.message}}}
$('researchClose').onclick=()=>dlgR.close();
function pageView(r){
 const d=make('details','','wikiRow');
 d.append(make('summary',r.code+'　'+r.title+'　·　'+(r.match||r.state)+'　v'+r.version));
 if(r.outdated.length)d.append(make('p','引用已变更，正文仅供回查。','originConflict'));
 for(const [k,head] of [['scope','适用范围'],['rule','当前认识'],['limits','争议与限制'],['next','下一步']])d.append(make('p',head+'　'+r[k]));
 d.append(make('small','引用的记忆　'+r.links.length+' 条　·　相同记录只算一份依据'));
 for(const ref of r.links){
  const item=make('details');
  item.append(make('summary',ref.kind+'　'+ref.title+' · v'+ref.version),make('p',ref.text),make('p',ref.scope),make('p',ref.limits),make('small',ref.source));
  if(ref.kind!=='复核方法')item.append(button('回查这版卡片',()=>{if(dlgR.open)dlgR.close();openDoc(ref.code,ref.version)}));
  d.append(item);
 }
 return d;
}
function showPages(data){
 const box=$('wikiHits');box.replaceChildren();box.hidden=true;
 if(!data||(!data.hits.length&&!data.limited.length))return;
 box.hidden=false;box.append(make('h2','问题专题　'+data.hits.length));
 for(const r of data.hits)box.append(pageView(r));
 for(const r of data.limited)box.append(make('p',r.title+'　'+r.reason,'originConflict'));
}
async function wiki(){
 startR('问题专题 · 当前认识与出处');
 const {hits,atoms}=await api('pages',{manage:true});
 const editPage=(r={})=>{
  startR(r.code?'修订问题专题':'新建问题专题');
  const form=make('form'),fields={};
  for(const [k,t] of Object.entries({title:'团队持续追问的问题',topic:'课题',tags:'别名与典型问法',scope:'对象和适用范围',rule:'目前能确认的内容',limits:'争议、反例与限制',next:'下一步核查'})){
   const el=make(['rule','limits','scope','next'].includes(k)?'textarea':'input');el.value=r[k]||'';el.name=k;el.required=true;
   form.append(labelR(t,el));fields[k]=el;
  }
  const pick=group('atomPick');form.append(make('h3','引用已核版本'),pick);
  for(const a of atoms){
   const cb=make('input');cb.type='checkbox';cb.value=a.key;cb.checked=r.refs?.includes(a.key)||false;
   pick.append(labelR(a.title+' · v'+a.version,cb));
  }
  form.append(make('p','提交草稿后，旧正文退出默认检索。新版本需要重新复核。'),make('button','保存草稿','primary'),button('返回',actionR(wiki)));
  form.onsubmit=e=>{e.preventDefault();actionR(async()=>{
   const data=Object.fromEntries(Object.entries(fields).map(([k,el])=>[k,el.value.trim()]));
   data.refs=Array.from(pick.querySelectorAll(':checked'),cb=>cb.value);
   await api('writePage',{action:'draft',code:r.code||'',expected:r.version||0,data});await wiki();await search();
  })()};
  bodyR.append(form);
 };
 bodyR.append(group('row',make('small','专题引用当前获准的单条记忆。停用或修订后需重新核查所引用的版本。'),button('新建专题',()=>editPage(),'primary')));
 for(const r of hits){
  const actions=group('row',make('small',r.topic+'　'+r.state),button('修订专题',()=>editPage(r)));
  for(const [verb,title] of Object.entries({approve:'确认正文',retire:'停用专题'})){
   if((verb==='approve'&&r.state!=='草稿')||r.state==='已停用')continue;
   actions.append(button(title,actionR(async()=>{
    if(!confirm('已核实引用和适用范围，确定'+title+'？'))return;
    await api('writePage',{code:r.code,expected:r.version,action:verb});await wiki();await search();
   })));
  }
  bodyR.append(group('box',pageView(r),actions));
 }
}
$('wikiOpen').onclick=actionR(wiki);
$('relationsOpen').onclick=actionR(async()=>{
 startR('沿本体查关系');
 const q=textR('edgeQuery','输入方法、案例或材料编号'),sel=selectR('edgeField',{'':'全部关系'}),out=group('');
 const run=actionR(async()=>{
  const d=await api('links',{q:q.value.trim(),relation:sel.value});
  if(sel.options.length===1)for(const r of d.relations)sel.add(new Option(r,r));
  out.replaceChildren(make('p','共 '+d.items.length+' 条。推断只解释关联，不能据此批准或共享方法。'),
   tableR(['起点','关系','终点','来源'],d.items));
 });
 bodyR.append(make('p','沿着方法找案例和材料。选“另有同源转述”可以区分纪要与当时参与计算的材料。'),group('row',q,sel,button('查关系',run,'primary')),out);sel.onchange=run;await run();
});
$('timeOpen').onclick=actionR(async()=>{
 startR('查历史版本');
 const q=textR('timeQuery','编号或文字，例如 K001'),cut=textR('until','','datetime-local'),out=group('');
 cut.step='1';
 const kind=selectR('timeMode',{asof:'截止时每项的最后一版',history:'截止时全部版本'});
 const run=actionR(async()=>{
  const d=await api('timeline',{q:q.value.trim(),until:cut.value?new Date(cut.value).toISOString():'',history:kind.value==='history'});
  out.replaceChildren(make('p','按本机记录时间查看，共 '+d.items.length+' 项。历史版本只用于解释当时记录，使用前仍需核对现行版本。'));
  for(const r of d.items){
   const box=make('details','','wikiRow');
   box.append(make('summary',r.kind+' · '+(r.kind==='方法'?r.source:r.code)+'　'+r.title+'　v'+r.version+' · '+r.state),
   make('p',r.detail),make('small',r.source+'　·　记录于 '+new Date(r.stamp).toLocaleString()),
   make('p','当前已到 v'+r.latest+'　'+r.current,r.latest!==r.version?'originConflict':''));
   if(r.kind==='知识卡')box.append(button('查看当时版本',()=>{dlgR.close();openDoc(r.code,r.version)}));
   out.append(box);
  }
 });
 bodyR.append(make('p','例如回查上周写报告时依据的是哪一版方法。截止时间可留空，按电脑本地时间解释。'),group('row',q,cut,kind,button('查版本',run,'primary')),out);
 await run();
});
$('rangeOpen').onclick=actionR(async()=>{
 startR('按数值区间找算例');
 const units={re:['无量纲'],st:['无量纲'],frequency:['Hz'],diameter:['m','mm'],speed:['m/s','cm/s'],nu:['m²/s'],step:['s','ms'],integration:['s','ms'],periods:['个']};
 const metric=selectR('metric',{re:'雷诺数 Re',st:'斯特劳哈尔数 St',frequency:'频率',diameter:'圆柱直径',speed:'平均速度',nu:'运动黏度',step:'导出间隔',integration:'积分步长',periods:'完整周期数'});
 const unit=selectR('unit',{}),low=textR('lower','不限','number'),high=textR('upper','不限','number'),out=group('');
 low.step=high.step='any';
 const clear=()=>out.replaceChildren();
 metric.onchange=()=>{unit.replaceChildren(...units[metric.value].map(x=>new Option(x,x)));low.value=high.value='';clear()};
 metric.onchange();low.value='80';high.value='120';low.oninput=high.oninput=unit.onchange=clear;
 const run=actionR(async()=>{
  const d=await api('ranges',{metric:metric.value,unit:unit.value,lo:low.value,hi:high.value});
  const rows=d.rows.map(r=>{
   const a=make('a',r.sources.join('、'));a.href='/evidence#'+r.batch+':'+r.sources[1].split(' v')[1];
   return [r.batch,String(Number(r.value.toPrecision(10)))+' '+r.unit,r.within?'范围内':'范围外',r.span.length?r.span.join('–')+' s':'已暂停',a];
  });
  out.replaceChildren(make('p',d.label+'　·　'+d.rows.filter(r=>r.within).length+' 批在范围内。按未舍入值判断，包含上下限。'),
    tableR(['批次','本批数值','筛选结果','窗口','复算依据'],rows));
  for(const r of d.missing)out.append(make('p',r.batch+' 暂停　'+r.why,'originConflict'));
 });
 bodyR.append(make('p','从获准的登记算例实时复算，不保存采样点。数值落入区间只说明达到筛选条件，仍要另核几何、定义和稳定窗口。'),
  group('row rangebar',labelR('指标',metric),labelR('下限',low),labelR('上限',high),labelR('单位',unit),button('复算并筛选',run,'primary')),
  group('row',button('示例 · P1 的 St 区间',()=>{metric.value='st';metric.onchange();low.value='0.2950';high.value='0.3050';run()}),make('small','仅用于几何和入口可比的二维基准。')),out);
 await run();
});
let chatSession='',chatReady=false,chatBusy=false;
const chatAct=fn=>async()=>{
 $('chatMessage').textContent='';
 try{await fn()}catch(e){$('chatMessage').textContent=e.message}
};
function markChat(block,match){
 const link=block.nextElementSibling;
 if(!link?.classList.contains('calcJump'))return;
 const labels={active:'已找到对应的计算记录',paused:'计算依据已暂停',stale:'原件已经失效',review:'有多个可能的依据，请核对',dismissed:'已排除此关联'};
 const held=['stale','paused'].includes(match?.status);
 if(held){
  block.textContent='这条答复的计算依据需要复核，已停止使用。';
  block.dataset.held='1';
 }else if(block.dataset.held){
  block.textContent='这条答复曾经暂停。请打开聊天记录查看最新状态。';
 }
 link.hidden=!match&&!block.dataset.held;
 link.href='/calculations#history'+(match?'='+encodeURIComponent(match.id):'');
 link.textContent=(labels[match?.status]||'查看历史答复')+' · 查看依据';
}
async function refreshChatStatus(){
 const blocks=[...$('chatLines').querySelectorAll('[data-turn]')];if(!blocks.length)return;
 const result=await api('calculations/history',{});
 const records=new Map(result.items.map(x=>[x.turn_id,x]));
 for(const block of blocks)markChat(block,records.get(block.dataset.turn));
}
document.addEventListener('visibilitychange',()=>{
 if(!document.hidden&&$('chat').open)refreshChatStatus().catch(()=>{$('chatMessage').textContent='未能核对最新计算状态，请重新登录后查阅。'});
});
async function inbox(){
 const d=await api('inbox',{});
 await modelPanel();await refreshChatStatus();
 $('connectBox').hidden=d.ready;$('disconnect').hidden=!d.ready;
 $('connectionState').textContent=d.ready?'已启用本次连接。':'尚未启用。可先查看待核候选。';
 chatReady=d.ready;$('sendTalk').disabled=chatBusy||!chatReady;
 $('drafts').replaceChildren(make('h3','等你核对的对话草稿　'+d.items.length));
 for(const c of d.items){
  const box=group('box',make('h3',(c.kind==='fact'?'事实候选　':'纠错候选　')+c.title),make('p','对话摘句　'+c.quote));
  for(const [k,t] of Object.entries({before:'原判断',after:'核实内容',reason:'依据',condition:'适用条件',action:'下次先查',stop:'停止条件'}))
   if(c[k])box.append(make('p',t+'　'+c[k]));
  const link=make('a','核对 '+c.source+' v'+c.version+' 原件');link.href='/evidence#'+c.source+':'+c.version;link.target='_blank';box.append(link);
  const follow=group('');
  const resolve=async(decision,extra={})=>{
   const r=await api('candidate',{id:c.id,decision,...extra});
   if(r.needsReview){
    const why=textR('note'+c.id,'为何判为转述或独立复核？');
    follow.replaceChildren(make('p','相近案例需核对来源。没有把握可先保留候选。'),why);
    const pick=(text,k)=>button(text,chatAct(()=>resolve('accept',{disposition:k,confirmation:r.confirmation,note:why.value})));
    for(const h of r.needsReview){
     follow.append(make('p',h.event+'　'+h.issue+'　'+h.after),make('small',[...h.refs,...h.signals,...h.conflicts].join('　')));
     if(h.mergeable)follow.append(pick('确认是这次复核的转述','retell/'+h.event));
    }
    follow.append(pick('确认是另一次独立复核','independent'));return;
   }
   $('chatMessage').textContent=decision==='reject'?'已不采纳。':'已登记，方法或知识卡仍需复核。';await inbox();
  };
  box.append(group('row',button('核实并登记',chatAct(()=>resolve('accept')),'primary'),button('不采纳',chatAct(()=>resolve('reject')))),follow);
  $('drafts').append(box);
 }
}
$('chatOpen').onclick=chatAct(async()=>{$('sendTalk').disabled=true;$('chat').showModal();await inbox()});
$('chatClose').onclick=()=>{$('apiSecret').value='';$('chat').close()};
$('chat').onclose=()=>{$('apiSecret').value='';search()};
$('newTalk').onclick=()=>{chatSession='';$('shareTurn').checked=false;$('shareFocus').hidden=true;$('shareTopic').value='';$('chatLines').replaceChildren();$('chatMessage').textContent=''};
$('connectNow').onclick=chatAct(async()=>{
 const key=$('apiSecret').value.trim();$('apiSecret').value='';await setModelConnection(true,key);$('newTalk').click();await inbox();
});
$('disconnect').onclick=chatAct(async()=>{await api('connection',{key:''});$('newTalk').click();await inbox()});
$('shareTurn').onchange=()=>{
 $('shareFocus').hidden=!$('shareTurn').checked;
 if($('shareTurn').checked&&!$('shareTopic').value){
  const text=$('talkText').value.trim();
  if(text.length<=150&&/[？?]$/.test(text))$('shareTopic').value=text;
 }
};
$('talkForm').onsubmit=e=>{
 e.preventDefault();const message=$('talkText').value.trim();if(!message||chatBusy||!chatReady)return;
 chatAct(async()=>{
  chatBusy=true;$('sendTalk').disabled=true;
   for(const id of ['newTalk','disconnect','talkText'])$(id).disabled=true;
   $('chatMessage').textContent='正在回答并整理…';
  try{
   const share=$('shareTurn').checked,focus=$('shareTopic').value.trim();
   if(share&&!focus){$('chatMessage').textContent='请写下本轮讨论的问题。原话由 AI 负责整理。';$('shareTopic').focus();return}
   $('shareTurn').checked=false;$('shareFocus').hidden=true;$('shareTopic').value='';
   const prior=await api('memory/ask',{space:'team',question:message}).catch(()=>null);
   const r=await api('talk',{message,session:chatSession});chatSession=r.session;
   const block=make('p','模型　'+r.answer,'tint');
   $('chatLines').append(make('p','你　'+message),block);
   if(r.turn_id){
    block.dataset.turn=r.turn_id;
    $('chatLines').append(make('a','','jump calcJump'));
    markChat(block,r.calculation);
   }
   if(prior?.used_ids.length){
    const cite=make('a','在记忆工作台核对出处','jump');cite.href='/memory#team='+encodeURIComponent(message);
    $('chatLines').append(make('p','另查到团队已核记忆\n'+prior.answer,'memoryText'),cite);
   }
   let summary='';
   if(share){
    $('chatMessage').textContent='正在分析本轮原话，核对已发布的判断…';
    const link=make('a','查看待核草稿','jump');link.href='/memory#team';
    try {
     const batch=await api('memory/form',{space:'team',send:true,question:focus,message});
     summary='团队工作台已整理 '+batch.proposed+' 条判断，请到工作台核对。';
     $('chatLines').append(make('p',summary),link);
    }catch(e){summary='团队草稿未生成。'+e.message;$('chatLines').append(make('p',summary))}
   }
   $('talkText').value='';$('chatMessage').textContent=share?(summary+'　对话　'+r.note):r.note;await inbox();$('chatLines').scrollTop=$('chatLines').scrollHeight;
  }finally{
   chatBusy=false;$('sendTalk').disabled=!chatReady;
   for(const id of ['newTalk','disconnect','talkText'])$(id).disabled=false;
  }
 })();
};
