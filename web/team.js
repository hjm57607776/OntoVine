'use strict';
const team=(name,data={})=>api('team/'+name,data);
let turn=0;
const gates={'':'仅供检索',profile:'二维抛物线入口核对',timing:'稳定窗口与时间轴核对',both:'入口和时序都已核实'};
const renderRule=r=>group('',make('p',r.action),make('small',r.code==='manual'?'提示范围　'+gates[r.gate||'']:''),make('p','适用条件　'+r.condition),make('p','判断理由　'+r.reason),make('p','例外与停止条件　'+r.stop));
async function refreshMatches(area,q,kind,topic,mode=$('strategy').value){
 const n=++turn;$('matches').hidden=true;$('matches').replaceChildren();
 if(area!=='main'||kind==='知识')return;
 const response=await team('find',{q,topic,mode}),{hits}=response;
 if(n!==turn||!hits.length)return response;
 const link=make('a','核对工况与原件 →','jump');link.href='/evidence#check';
 $('matches').append(group('row',make('h2','相关团队经验　'+hits.length),make('small','本机已核 · 仅供核查'),link));
 for(const r of hits){
  const d=make('details');d.append(make('summary',r.title),renderRule(r));
  if(r.match)d.querySelector('summary').append(make('small','　'+r.match,'retrievalTag'));
  if(r.trace){
   const t=r.trace;
   const refs=group('row',make('small','依据　'+t.event+'　·　v'+r.rev));
   for(const ref of t.refs){
    const [key,v]=ref.split(' v');
    if(['A-01','R-01'].includes(key))continue;
    const link=make('a',key+' v'+v,'jump');link.href='/evidence#'+key+':'+v;refs.append(link);
   }
   d.append(group('tint',make('h3',t.issue),make('p',t.after),make('p',t.reason),refs));
  }
  const fb=group('row',make('small','这条方法对当前问题是否有用？'));
  for(const outcome of ['避免误用','没有帮助','条件不符'])fb.append(button(outcome,async()=>{
   await team('feedback',{id:r.id,rev:r.rev,outcome});fb.replaceChildren(make('small','已记录　'+outcome));
  }));
  d.append(fb);$('matches').append(d);
 }
 $('matches').hidden=false;return response;
}
const runTeam=async fn=>{
 $('caseError').textContent='';
 try{await fn()}catch(e){$('caseError').textContent=e.message;$('caseError').scrollIntoView({block:'center'})}
};
const act=(text,fn,cls='')=>button(text,()=>runTeam(fn),cls);
async function updateDesk(){
 const d=await team('desk');$('caseList').replaceChildren();
 const pending=await team('waiting');
 if(pending.items.length){
  const box=group('box',make('h2','来源待核　'+pending.items.length),make('small','不计入独立复核，也不推荐其中的方法。'));
  for(const item of pending.items){
   const q=item.request;
   box.append(make('h3',q.event+'　'+q.issue),make('p',q.before+' → '+q.after),make('p',q.reason),
     make('small',q.source+'　'+Object.values(q.context||{}).join('　')),
     act('重新核对来源',async()=>{
       $('entry').replaceChildren(make('p',q.event+'　'+q.issue+'　·　'+q.source,'tint'));
       await submitCase({...q,slot:item.slot});
     }));
  }
  $('caseList').append(box);
 }
 if(!d.cases.length)$('caseList').append(make('p','目前还没有登记纠错。可以先核对一份样例，看一次纠错怎样产生两条不同的检查方法。','blank'));
 for(const c of d.cases){
  const h=group('row',make('h2',c.event+'　'+c.issue),make('span',c.valid?'原件已核对':'原件需重查','badge'));
  const card=group('box',h,make('p','原判断　'+c.before),make('p','修正后　'+c.after),make('p',c.reason),
   make('small','依据　'+c.refs.join('、')+'　·　独立复核 1 次'));
  const receipts=make('details');receipts.append(make('summary','来源记录　'+c.receipts.length));
  if(c.originReview)receipts.append(make('p','确认独立复核　'+c.originReview.reason));
  if(c.context)receipts.append(make('p','事件线索　'+Object.values(c.context).join('　')));
  for(const r of c.receipts){
   receipts.append(make('p',r.origin+'　'+new Date(r.stamp).toLocaleString()+' 登记'));
   if(r.review)receipts.append(make('small','同源核对　'+r.review+'　'+r.signals.join('、')));
  }
  if(c.event==='R-01')receipts.append(act('登记同源转述',async()=>{await team('record',{example:true,retold:true});await updateDesk()}));
  card.append(receipts);
  for(const r of c.methods){
   const d=make('details'),s=make('summary',r.title);
   s.append(make('span',r.status+' · v'+r.rev+(r.shared?' · 新成员可见':''),'badge'));
   d.append(s,renderRule(r));
   if(r.feedback.length)d.append(make('small',r.feedback.map(i=>'v'+i.rev+' '+i.outcome+' '+i.total+' 次').join('　')));
   const buttons=group('row');
   const decide=(label,action,cls='')=>act(label,async()=>{
    if(action==='通过'&&!confirm('已核对适用正例、例外与缺依据时的停止条件？本次仅作本机复核。'))return;
    if(action==='共享'&&!confirm('只向新成员提供以上通用检查方法。已确认其中没有受限案例信息？'))return;
    await team('decide',{id:r.id,expected:r.rev,action,checked:action==='通过'});await updateDesk();
   },cls);
   if(r.status==='待复核'&&c.valid)buttons.append(decide('复核通过','通过','primary'));
   if(r.status==='本机已核'&&r.code!=='manual'&&(r.shared||c.valid))buttons.append(r.shared?decide('取消共享','取消共享'):decide('允许新成员查阅方法','共享'));
   if(r.status!=='已停用')buttons.append(decide('停用此方法','停用'));
   else buttons.append(decide('重新提请复核','重新提请'));
   if(r.status!=='已停用'&&c.valid)buttons.append(act('修订方法',async()=>{
    card.querySelector('form')?.remove();
    const form=make('form','','tint'),val=methodFields(form,r);
    const label=make('label','这次为什么改'),why=make('input');why.required=true;why.maxLength=210;label.append(why);
    form.append(label,make('p','提交后旧版退出复用与共享。新版单独待核，复核后仅限完整成员查阅。'),make('button','提交修订并送审','primary'),button('取消修订',()=>form.remove()));
    form.onsubmit=e=>{e.preventDefault();runTeam(async()=>{
     await team('revise',{id:r.id,expected:r.rev,method:val(),reason:why.value});await updateDesk();
    })};
    d.append(form);form.scrollIntoView({block:'center'});
   }));
   const log=group('');
   buttons.append(act('查看版本',async()=>{
    if(log.childNodes.length){log.replaceChildren();return}
    const {versions}=await team('history',{id:r.id});
    for(const [index,v] of versions.entries()){
     const row=group('tint',make('h3','v'+v.rev+'　'+v.title),make('small',v.status+(v.shared?' · 当时已共享':'')+'　'+new Date(v.stamp).toLocaleString()),renderRule(v));
     if(v.changeReason&&v.changeReason!==versions[index+1]?.changeReason)row.append(make('p','修订依据　'+v.changeReason));
     log.append(row);
    }
   }));
   d.append(buttons,log);card.append(d);
  }
  if(c.valid)card.append(act('再提炼一条方法',async()=>{
    const form=make('form','','tint'),val=methodFields(form);
    form.append(make('p','新方法单独进入待复核，原有方法的状态保持不变。'),make('button','保存这条方法','primary'));
    form.onsubmit=e=>{e.preventDefault();runTeam(async()=>{
      const d=await team('extend',{event:c.event,method:val()});
      if(d.duplicate){$('caseError').textContent='该方法已存在。';return}
      await updateDesk();
    })};
    card.querySelector('form')?.remove();card.append(form);form.scrollIntoView({block:'center'});
  }));
  $('caseList').append(card);
 }
}
$('cases').onclick=()=>runTeam(async()=>{$('entry').replaceChildren();$('caseDialog').showModal();await updateDesk()});
$('closeCase').onclick=()=>$('caseDialog').close();
$('caseDialog').onclose=()=>search();
async function submitCase(body){
 const d=await team('record',body);
 if(d.needsReview){
  $('relatedCases')?.remove();
  const review=group('box',make('h3',d.needsReview.length?'请核对是否来自同一次复核':'尚未找到可确认的同源候选'),
   make('p','先核对原件、改判和时间线索。确认转述将只追加来源记录。无法判断时可暂存，待后续查证。'));
  review.id='relatedCases';
  const label=make('label','判断依据（没有共同原件时必填）'),why=make('input');
  why.maxLength=180;why.id='originWhy';label.append(why);review.append(label);
  const pick=async disposition=>{
   const hit=d.needsReview.find(c=>'retell/'+c.event===disposition);
   if(disposition!=='defer'&&!(hit?hit.refs.length:d.needsReview.some(c=>c.refs.length))&&!why.value.trim())
     throw new Error('请写明判断为同一次或另一次复核的依据。');
   await submitCase({...body,note:why.value.trim(),confirmation:d.confirmation,disposition});
  };
  for(const c of d.needsReview){
   review.append(make('h3',c.event+'　'+c.issue),make('p',c.before+' → '+c.after),
    make('small',c.refs.length?'共同出处　'+c.refs.join('、'):'无共同原件　·　已有出处　'+c.sources.join('、')));
   if(c.signals.length)review.append(make('p','相近线索　'+c.signals.join('、')));
   if(c.mergeable)review.append(act('仅登记为 '+c.event+' 的转述',()=>pick('retell/'+c.event)));
   else review.append(make('p','禁止合并　'+c.conflicts.join('、'),'originConflict'));
  }
  review.append(act('已核实是独立复核，另建案例',()=>pick('independent')));
  if(!body.slot)review.append(act('暂存待查',()=>pick('defer')));
  $('entry').append(review);
  const form=$('entry').querySelector('form');if(form)form.oninput=()=>review.remove();
  review.scrollIntoView({block:'center'});return;
 }
 $('entry').replaceChildren(make('p',d.deferred?'已存入来源待核区，未形成新的案例或方法。':d.duplicate?'该复核已登记，未增加独立验证次数。':'已保存案例，方法逐条待复核。','tint'));
 await updateDesk();
}
$('sample').onclick=()=>runTeam(async()=>{
 const d=await team('prepare');
 const box=group('tint',make('h3','同一批信号，为什么分母改了？'),make('p',d.before+' '+d.after),make('p',d.reason));
 for(const lines of [d.draft,d.review]){
  const ref=make('details');ref.append(make('summary',lines[0]),make('p',lines.slice(1).join('\n'),'case-text'));box.append(ref);
 }
 for(const rule of Object.values(d.methods))box.append(make('p','待复核　'+rule.title+'。'+rule.action));
 box.append(act('核实并记录这次纠错',()=>submitCase({example:true}),'primary'));
 $('entry').replaceChildren(box);
});
function methodFields(form,rule={}){
 const fields={title:'方法标题',tags:'检索词',condition:'什么时候适用',action:'先检查什么',reason:'为什么这样检查',stop:'例外和停止条件'};
 const nodes={};
 for(const k in fields){
  const lab=make('label',fields[k]),el=make('input');el.required=true;el.maxLength=k==='title'?100:210;el.value=rule[k]||'';lab.append(el);form.append(lab);nodes[k]=el;
 }
 const holder=make('label','在哪些工况下提醒完整成员'),gate=make('select');
 for(const [key,text] of Object.entries(gates))gate.add(new Option(text,key));
 gate.value=rule.gate||({speed:'profile',cycle:'timing'}[rule.code]||'');gate.name='gate';nodes.gate=gate;
 holder.append(gate);form.append(holder,make('small','选定的前提由系统核实。其余文字条件仍需使用者确认。'));
 return ()=>Object.fromEntries(Object.keys(nodes).map(k=>[k,nodes[k].value.trim()]));
}
$('manual').onclick=()=>runTeam(async()=>{
 const {hits}=await api('sources',{}),form=make('form','','tint');
 const values={};
 const add=(k,label,max=200)=>{
  const wrap=make('label',label),e=make('input');e.required=true;e.maxLength=max;wrap.append(e);form.append(wrap);values[k]=e;
 };
 const select=make('select');for(const h of hits)select.add(new Option(h.code+' · '+h.path.split('/').pop(),h.code));
 const lab=make('label','已核实的复核原件');lab.append(select);form.append(lab);
 const topic=make('select');topic.name='caseTopic';topic.add(new Option('暂不指定课题',''));
 for(const opt of Array.from($('topic').options).slice(1))topic.add(new Option(opt.text,opt.value));
 const topicLabel=make('label','归入课题');topicLabel.append(topic);form.append(topicLabel);
 add('event','来源事件编号，重送时沿用原编号',55);add('issue','要解决的问题',120);add('before','原判断');add('after','修正后');add('reason','改判依据与仍待查的问题');
 const extra=make('details');extra.append(make('summary','补充原复核线索（可选）'));
 const clues={};
 for(const [k,title] of Object.entries({batch:'工况批次，例如 A',day:'原复核日期',group:'复核小组',window:'统计窗口，例如 5.00 至 7.00 s'})){
  const lab=make('label',title),value=make('input');value.name=k;value.maxLength=45;if(k==='day')value.type='date';
  lab.append(value);extra.append(lab);clues[k]=value;
 }
 form.append(extra);
 const method=methodFields(form);
 const hold=make('select');hold.name='originHold';hold.add(new Option('先找同源候选，未命中则登记案例',''));hold.add(new Option('来源不确定，先暂存待查','hold'));
 const choice=make('label','来源处理');choice.append(hold);form.append(choice);

 form.append(make('p','仅记录提炼结果。手工整理的方法由完整成员复核，当前仅限完整成员查阅。'),make('button','保存到待复核','primary'));
 form.onsubmit=e=>{
  e.preventDefault();const val=k=>values[k].value.trim();
  runTeam(()=>submitCase({event:val('event'),issue:val('issue'),before:val('before'),after:val('after'),reason:val('reason'),source:select.value,topic:topic.value,
   hold:hold.value==='hold',context:Object.fromEntries(Object.entries(clues).map(([k,e])=>[k,e.value.trim()])),method:method()}));
 };
 $('entry').replaceChildren(form);
});
