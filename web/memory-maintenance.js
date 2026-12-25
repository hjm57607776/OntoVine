'use strict';
async function maintenancePanel(){
 if(space!=='team'||!state.member)return;
 const root=panelBox();
 root.replaceChildren(info('正在核对当前可见的判断、来源和专题…'));
 const m=await request('maintenance'), obs=await request('observations'), topics=(await request('topics')).topics;
 const refreshPanel=async()=>{if(panel==='maintView'&&space==='team')await maintenancePanel()};
 const commit=async(action,data={},note='已更新维护记录。')=>{
  const result=await request(action,data);
  $('result').hidden=true;$('result').replaceChildren();
  await refreshPanel();toast(result.processed==null?note:'本轮已处理 '+result.processed+' 项。请检查待核及失败数量。')
 };
 const action=(label,fn,cls='')=>button(label,()=>run(fn),cls);
 const box=heading('01','后台归纳','将首次登记时已有的判断作为基线。之后有新判断时，系统查找可比的旧判断，给出合并、并列或替代建议。未复核的建议不会改写团队结论。');
 const status=make('span',m.enabled?'后台已开启':m.running?'正在处理':'后台未开启','badge');
 box.append(group('row',status,make('b','待归纳 '+m.queued+'　待核 '+m.review+'　待刷新 '+m.topics+'　失败 '+m.failed),
  make('span','','push'),action('更新状态',refreshPanel)));
 if(m.notice)box.append(info(m.notice));
 if(!m.initialized)box.append(checkedAction('我已核对现有记录，今后只归纳增量','登记基线',()=>commit('observation_start',{checked:true})));
 else {
  if(!m.connected)box.append(info('本机可查失效记录和重建专题原文。要生成归纳建议，请在“整理与问答”连接模型。'));
  if(m.enabled)box.append(action('停止后台维护',()=>commit('maintenance_stop',{},'已停止后续发送。已发出的请求可能仍会计费。')));
  if(m.connected){
   const send=(name,verb)=>action(name,async()=>{
    const detail=verb==='start'?'服务运行时每 '+m.interval+' 秒检查一次，数据变化时也会唤醒。直至停止、断开连接或关闭服务。':
     verb==='retry'?'只重试失败的任务。如果上次请求已发出，可能重复计费。':'只执行一轮。';
    if(confirm(detail+'每轮最多处理 '+m.limit+' 项。允许将相关的新旧判断、引文、专题及必要的来源信息发送给 DeepSeek 并产生调用费用吗？'))
     await commit('maintenance_'+verb,{checked:true,send:true});
   });
   const buttons=group('row actions');
   if(!m.enabled)buttons.append(send('开启后台维护','start'),send('只运行一轮','run'));
   if(m.failed)buttons.append(send('重试失败项','retry'));
   box.append(buttons);
  }
 }
 const labels={repeats:'重复',changes:'替代',ends:'终止',unrelated:'无关',extends:'补充',supports:'支持',contradicts:'冲突'};
 const rec=x=>fold(x.text,...x.quotes.map(q=>make('blockquote',q)));
 for(const item of obs.review||[]){
  const p=item.proposal;
  if(!p?.seq)continue;
  const f=fold('等待复核　'+item.new.text,rec(item.new));
  let override=false;
  item.prior.forEach((x,i)=>{
   const effect=p.effects['O'+(i+1)];
   if(['changes','ends'].includes(effect))override=true;
   f.append(info('与第 '+(i+1)+' 条旧判断的关系　'+(labels[effect]||effect||'待核')),rec(x))
  });
  const decide=decision=>commit('observation_decide',{seq:p.seq,checked:true,decision,authority_checked:override&&decision==='accept'});
  if(p.kind==='lasting')f.append(checkedAction(override?'已另行核对替代或终止的授权与适用范围':'已核对新旧引文和条件','采纳关系',()=>decide('accept')));
  f.append(checkedAction('两条判断应各自保留','独立保留',()=>decide('separate')));box.append(f);
 }
 const flags=heading('02','时效与来源','过期、撤回、已复核替代或依赖失效会阻止当前复用。出现新版或存在争议时，先查证适用范围。');
 if(!m.stale.length)flags.append(empty('当前可见范围内没有发现时效异常。'));
 for(const s of m.stale)flags.append(fold((s.blocked?'暂停复用　':'提示核对　')+s.claim,info(s.reason),
  ...s.refs.map(r=>make('blockquote',r.材料编号+' · '+r.位置+'　'+r.摘句))));
 const section=heading('03','专题自动刷新','按一个知识问题组织已核判断。依据变动后旧专题暂停展示。开启后台维护可自动生成新版建议，也可以在本机直接重建原文分组。');
 if(!m.initialized||!obs.fresh)section.append(info('请先登记基线并完成待核归纳。'));
 else{
  const q=make('input');q.type='text';q.placeholder='输入已核判断对应的问题';q.maxLength=500;
  q.setAttribute('aria-label','专题问题');
  section.append(group('row',q,action('跟踪专题',async()=>{
   if(!q.value.trim())throw Error('请填写专题问题。');
   await commit('topic_start',{question:q.value.trim(),checked:true,auto:true},'已登记专题。可在本机重建原文，或等待已授权的后台刷新。')
  },'primary')));
 }
 for(const topic of topics){
  const data=topic.review||topic;
  const label=({current:'已更新',stale:'等待刷新',review:'待核新版',rejected:'已驳回',blocked:'暂无可用依据'})[topic.state];
  const card=fold(label+'　'+(topic.question||'专题暂不可见'));
  for(const part of data.sections||[])card.append(make('h3',part.title),make('p',part.summary),info('依据组　'+part.ids.join('、')));
  for(const g of data.groups||[]){
   const sources=fold('依据组 '+g.id+'　'+g.evidence.length+' 条');
   for(const e of g.evidence)for(const part of [e,...e.limits,...e.explanations])
    sources.append(make('p',part.claim),...part.refs.map(r=>make('blockquote',r.材料编号+' · '+r.位置+'　'+r.摘句)));
   card.append(sources);
  }
  if(topic.review){
   const decide=decision=>commit('topic_decide',{id:topic.id,seq:data.seq,decision,checked:true});
   card.append(checkedAction('已核对各节结论、条件与依据','采用新版',()=>decide('accept')),action('驳回建议',()=>decide('reject')));
  }else if(topic.state!=='blocked'&&!topic.fresh)card.append(action('本机重建原文组',()=>commit('topic_refresh',{id:topic.id})));
  section.append(card);
 }
 root.replaceChildren(box,flags,section);
}
