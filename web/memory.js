'use strict';
let space='demo',state,caseId='1',busy=false;
const votes={helpful:'有帮助',scope:'条件不符',missing:'缺少依据',incorrect:'判断有误'};
const run=async fn=>{
 if(busy)return;
 busy=true;msg('');document.body.classList.add('busy');$('desk').inert=true;$('ask').inert=true;
 try{await fn()}catch(e){if($('result').textContent.startsWith('正在核对'))$('result').hidden=true;msg(e.message||'操作未完成');$('warn').scrollIntoView({block:'nearest'})}
 finally{busy=false;document.body.classList.remove('busy');$('desk').inert=false;$('ask').inert=false}
};
function request(action,data={}){return api('memory/'+action,{space,...data})}
function fold(title,...children){
 const e=make('details');e.append(make('summary',title),...children);return e;
}
function ruleCheck(steps){
 const rows=steps.map(row=>{
  const op=({'<=':'≤','>=':'≥'})[row.operator]||row.operator;
  const value=row.absolute?'|'+row.given+'|':row.given;
  const rule=value+row.unit+' '+op+' '+row.threshold+row.unit;
  return group('quote',make('small',row.quantity+'　·　依据 '+row.refs.map(n=>'['+n+']').join(' ')),
    make('div',(row.expression?row.expression+'　→　':'')+rule+'　'+(row.satisfied?'满足这个数值条件':'不满足这个数值条件')));
 });
 return fold('查看题设数值与原件判据的比较',
  make('p','左侧使用本次提问的数值或据此算出的差值。适用对象、工况和例外仍需单独核对。','minor'),...rows);
}
function quote(r){
 return group('quote',make('small',(r.n?'['+r.n+']　':'')+r.材料编号+'　·　版本 '+r.版本+'　·　'+r.位置),make('div',r.摘句))
}
function empty(text){return make('div',text,'empty')}
function example(){
 const c=state.cases.find(x=>x.id===caseId);
 if(!c)return;
 $('cases').replaceChildren(...state.cases.map(x=>{
  const b=button(x.name,()=>{caseId=x.id;example();$('report').replaceChildren()});
  b.setAttribute('aria-pressed',String(x.id===caseId));return b
 }));
 $('source').replaceChildren(make('b',c.question));
 for(const [id,doc] of Object.entries(c.documents)){
  for(const [pos,text] of Object.entries(doc))$('source').append(group('',make('p',id+'　·　'+pos,'minor'),make('div',text)));
 }
}
function entry(row,pending){
 const e=group('entry',make('small',row.question),make('h3',row.claim),...row.refs.map(quote));
 for(const item of row.limits)e.append(make('div','限制　'+item.claim,'limit'),...item.refs.map(quote));
 for(const item of row.explanations){
  const exp=fold('解释　'+item.claim,...item.refs.map(quote));exp.open=pending;e.append(exp);
 }
 if(!pending){
  const b=button('带入原问题',()=>{$('question').value=row.question;$('question').focus();window.scrollTo(0,0)});
  const controls=group('row actions',b,make('small','版本 '+row.version+'　·　'+row.id));
  if(state.member&&row.version>1)controls.append(button('修订历史',()=>run(async()=>{
   const versions=await request('history',{id:row.id});
   const list=fold('仅供追溯，日常复用只使用现行版',...versions.versions.map(x=>group('quote',make('b','版本 '+x.version+(x.current?' · 现行':' · 历史')),make('p',x.claim),...[...x.limits,...x.explanations].map(c=>make('p',c.claim)),make('small',x.decided_at))));
   list.open=true;controls.after(list);controls.lastChild.remove()
  })));
  e.append(controls);return e
 }
 for(const text of [...row.blockers,...row.review_notes])e.append(make('p',text,'note'));
 const details=row.atoms.map(a=>make('p',a.编号+'　'+a.完整陈述));
 for(const r of row.relations)details.push(make('p',r.依据编号+' → '+r.目标编号+'　'+r.关系+'　·　'+r.处理));
 if(row.ontology_proposals.length)details.push(make('p','这是系统建议的分类。核准结论后，分类仍需要单独审核。','minor'));
 for(const r of row.ontology_proposals)details.push(make('p',r.类型+'　'+(r.候选.名称||r.候选.关系||'待核')+'　'+(r.隔离?'隔离':'候选')));
 e.append(fold('看这段话被拆成了哪些结论、联系和分类',...details));
 const ck=make('input');ck.type='checkbox';ck.disabled=!row.can_accept;
 const label=make('label','我已逐项核对原话和适用条件');label.prepend(ck);
 function decide(decision){
  run(async()=>{
   await request('decide',{id:row.id,decision,checked:ck.checked});
   $('result').hidden=true;await refresh();
   toast(decision==='accept'?'已核准。现在可以在上方提问，查看结论和出处。':'已驳回，不参与回答。')
  });
 }
 const ok=button('核准',()=>decide('accept'),'primary');ok.disabled=true;
 ck.onchange=()=>{ok.disabled=!(ck.checked&&row.can_accept)};
 const no=button('驳回',()=>{if(confirm('驳回后本条不参与检索。确认驳回这条判断？'))decide('reject')});
 e.append(group('row actions',label,make('span','','push'),no,ok));return e
}
function renderVotes(){
 $('votes').textContent=Object.entries(votes).map(([k,t])=>t+' '+(state.feedback[k]||0)).join('　')
}
const guides={
 demo:['先选一组示例，看看一段对话怎样变成可查的经验。','系统从原话中提炼结论，标出出处和限制。','核对草稿后点「核准」，再试着用自己的话提问。'],
 team:['有问题就直接查。有新经验要分享，再把讨论整理成草稿。','系统会列出相关结论和原话，整理时会提示重复内容。','只在发布新结论前核对出处和条件。日常查阅无需审批。'],
 reader:['把你正在解决的问题写在下方，可以带上批次、时间和条件。','系统只查你有权读取、经团队核准的内容。','点开出处对照原文。如果条件不同，可以留下反馈。'],
 taxView:['同一个词有几种意思，或两个叫法可能指同一件事时，来这里核对。','系统列出可能的分类、别名和关系，附上提出建议的原话。','确认叫法、含义和适用范围都相符再采纳。看不准可以先放着。'],
 graphView:['已经找到一条结论，想知道它依赖什么、和哪些试验有关时来这里。','系统把已核准的联系画成箭头，并附上每条联系的出处。','输入关键词，展开箭头下的引文。看到联系不代表已经证明因果。'],
 revView:['发现一句话有错，或想查哪些旧答案可能过时时用这里。','系统先列出受影响的内容。预览不会改动任何记录。','核对后再确认暂停。重新核实依据后，可到更正记录逐项恢复。'],
 maintView:['团队有了新结论，想知道旧说法是否重复、过期或互相冲突。','系统对照新旧原话，标出失效来源，提出更新建议。','首次使用先登记现状。是否合并、替换或采用专题新版由你决定。'],
 labView:['用两组虚构数据试一遍查错。这里的修改与团队资料分开保存。','W 批展示一个错误会影响哪些结论。A 批让系统自己找疑点。','先看影响预览，再试暂停和恢复，观察哪些结论仍可用。']
};
const lessons={
 demo:'例如，一段讨论说“只有圆管充分发展层流才用这个换算”。核对时要看草稿有没有保留这个条件。漏了条件，就别核准。',
 team:'例如，搜“入口速度应该取哪个值”。先核对结果中的工况，再展开原文。找不到可靠依据时，可以改用批次号或原句。只想查资料时，不必连接模型。',
 reader:'例如，查“上次用的时间步长是多少”。如果查到的是另一批工况，请补充本批编号再查，不要直接套用。',
 taxView:'例如，“平均速度”和“峰值速度”都属于速度，但计算时不能互换。团队统一使用的词义、分类和关系合起来叫作“本体”。审核术语只改变整理方式，不能替代对数值本身的核对。',
 graphView:'例如，从“入口峰值”查到“截面均速”。展开证据后，先核对入口剖面的条件，再决定这个换算能否用于手上的工况。',
 revView:'例如，旧结论漏写了“仅适用于层流”。选择这条结论，写明原因，点「预览影响范围」。确认暂停后，后续问答将跳过它，历史记录仍保留。要查的是某一列数据算错了，请去「复算与纠错」。',
 maintView:'例如，团队以前说“默认步长是 0.01 秒”，后来又说“新设备改为 0.005 秒”。如果只对新设备有效，应该分别保留，并写清各自的条件。',
 labView:'例如，W 批导出的时间单位有误。频率依赖时间，直径却来自工况卡。试着暂停时间列，再看为什么直径仍能使用。'
};
function showHelp(view){
 const key=view==='homeView'?(!state.member?'reader':space):view;
 const text=guides[key];if(!text)return;
 $('helpPanel').hidden=false;
 $('guideSteps').replaceChildren(...['什么时候用','知藤会做什么','你要做什么'].map((s,i)=>group('',make('b',s),make('p',text[i]))));
 $('guideExample').textContent=lessons[key];
 $('walkthrough').open=false;
 const nav=$('guideLinks');nav.replaceChildren();
 if(key==='team'||key==='demo'||key==='reader'){
  nav.append(button('去提问',()=>$('question').focus()));
  if(key!=='reader'){
   nav.append(button(key==='demo'?'查看示例':'去填讨论原话',()=>$(key==='demo'?'cases':'topic').scrollIntoView({block:'center'})));
   nav.append(button('去看待核草稿',()=>$('queue').scrollIntoView({block:'center'})));
  }
 }
 if(state.member&&['revView','labView','team','demo'].includes(key)){
  const a=make('a','去核对计算结果','jump');a.href='/calculations';nav.append(a);
 }
}
function draw(){
 const {member,visible,pending}=state,demo=space==='demo';
 $('grantPanel').hidden=demo||!member||!state.sources.length;
 if($('grantPanel').hidden)$('grants').replaceChildren();
 $('calculationDesk').hidden=$('chatHome').hidden=$('libraryLink').hidden=!member;
 $('views').hidden=!member;$('labView').hidden=!demo;$('maintView').hidden=demo;
 $('graphView').hidden=demo;$('findOptions').hidden=demo;
 $('mode').onchange=()=>{$('useGraph').disabled=$('mode').value!=='hybrid'};$('mode').onchange();
 $('due').textContent=state.audit?.summary||'';
 $('desk').classList.toggle('reader',!member);
 $('editor').hidden=$('queue').hidden=!member;
 $('demoPanel').hidden=!demo;$('teamPanel').hidden=demo;
 $('useModel').hidden=demo||!state.connected;
 $('planOption').hidden=$('useModel').hidden||!$('select').checked;
 $('select').onchange=()=>{$('planOption').hidden=!$('select').checked;if(!$('select').checked)$('reason').checked=false};
 $('demo').setAttribute('aria-pressed',String(demo));$('team').setAttribute('aria-pressed',String(!demo));
 $('title').textContent=member?'查经验，整理新结论':'查询团队已核结论';
 showHelp('homeView');
 $('scope').textContent=(demo?'隔离演练':'团队工作区')+'　 /　 '+(member?'完整成员':'新成员 · 只读');
 $('availability').textContent='当前可查 '+visible.length+' 条　·　'+(demo?'示例与团队库分开保存':'默认不调用模型');
 $('count').textContent=visible.length+' 条';$('waiting').textContent=pending.length+' 条待核';
 $('published').replaceChildren(...visible.map(r=>fold(r.claim,...[entry(r,false)])));
 if(!visible.length)$('published').append(empty('还没有可用的结论。有权限的成员核准草稿后，就可以在这里查阅。'));
 if(!member)return;
 renderVotes();
 $('pending').replaceChildren(...pending.map(x=>entry(x,true)));
 if(!pending.length)$('pending').append(empty(demo?'先选一组示例，点击「从示例生成草稿」。已经处理过的草稿不会重复出现。':'还没有待核对的草稿。可以从知识库对话同步整理，也可以填入一段讨论原话。'));
 if(demo)example();else{
  $('connection').textContent=state.connected?'已启用模型 · 管理连接':'连接设置';
  $('config').open=!state.connected;
  $('grants').replaceChildren(...state.sources.map(({id:source,preview})=>group('row',group('',make('small',source),make('div',preview)),make('span','','push'),
    button('撤回',ev=>withdrawSource(source,ev.currentTarget)))));
  if(!state.sources.length)$('grants').append(make('small','暂无已授权的对话原话。'));
 }
}
async function withdrawSource(source,control){
 const reload=busy||!$('secondary').hidden;
 const prompt='撤回后，依赖这份原话的判断和草稿将停止显示，档案仍保留。';
 if(!confirm(prompt+(reload?'当前页面会重新载入，未保存的输入将清空。':'')))return;
 if(!reload)return run(async()=>{
  await request('withdraw',{source});$('result').hidden=true;await refresh();toast('已更新可用范围。')
 });
 // Never queue a withdrawal behind the model request it is intended to stop.
 control.disabled=true;
 try{
  await api('memory/withdraw',{space:'team',source});
  location.reload();
 }catch(e){msg(e.message);control.disabled=false}
}
async function refresh(){
 state=await request('state');
 if(state.member&&space==='team')await modelPanel();
 draw();
 if(projectId)$('scope').textContent=projectId+' / '+projectUser+'　·　'+(state.member?'完整成员':'新成员 · 只读');
}
async function lookup(){
 const q=$('question').value.trim();if(!q)return;
 $('result').hidden=false;$('result').textContent='正在核对适用条件和原话…';
 const select=space==='team'&&state.connected&&$('select').checked;$('select').checked=false;
 const reason=select&&$('reason').checked;$('reason').checked=false;$('planOption').hidden=true;
 const a=await request('ask',{question:q,mode:$('mode').value,graph:$('useGraph').checked,lessons:space==='team'&&$('lessons').checked,limit:Number($('limit').value),track:true,task:$('task').value,select,interpret:select,reason});
 const box=$('result'),reading=a.interpretation;
 const label=a.boundary?'仅供对照 · 当前条件尚未核实':reading?.state==='unverified'?'解读未通过核验 · 仅展示原有依据':({answered:'已核结论',clarify:'还需确认',no_evidence:'依据不足'})[a.status];
 box.replaceChildren(make('div',label,'answerLabel'));
 const appeal=a.appeal;
 if(appeal){
  const state={accepted:'两次独立核对均支持原答',rejected:'仍有依据未核实',invalid:'复议未完成'};
  const notes=[make('p','初核疑点　'+(appeal.initial?.missing||'原回答的证据链需复查'),'minor')];
  for(const v of appeal.reviews){
   const title=v.stage==='appeal'?'逐步核对':'独立反查';
   const outcome=v.supported?'原引文支持这份回答':(v.issue?.step?'第 '+v.issue.step+' 步　':'整句　')+(v.issue?.detail||'依据不足');
   notes.push(make('p',title+'　'+outcome,'minor'));
  }
  box.append(fold('原答复议　·　'+(state[appeal.state]||'未完成'),...notes));
 }
 const follow=a.followup;
 if(follow?.state && follow.state!=='skipped'){
  const msg={applied:'已用新增依据重新作答并核验',no_new:'没有找到新的可用依据',unresolved:'新增材料未补齐关键证据',unverified:'补查后的解读未通过核验',stopped:'缺少可继续查找的线索',invalid:'补查条件未通过检查',stale:'依据版本已变，请重新查询'};
  const reasons={missing_link:'关键依据缺失',identity:'对象身份不明',scope:'适用范围或时间不明',conflict:'依据冲突',mismatch:'关系或方向不符',unsupported:'引文支持不足'};
  const gaps=[...new Set((reading?.gaps||[]).map(x=>x.missing||reasons[x.reason]).filter(Boolean))];
  box.append(fold('补查记录　·　'+(msg[follow.state]||'保留首次结果'),
    make('p',follow.query?'查询词　'+follow.query:'未执行第二次检索','minor'),
    make('p','首轮 '+follow.retained+' 条，补查找到 '+follow.added+' 条新材料。'+(gaps.length?'仍需核对　'+gaps.join('、'):''),'minor')));
 }
 if(a.stale?.length)box.append(fold('时效提醒　'+a.stale.length+' 条',...a.stale.map(x=>make('p',x.claim+'　'+x.reason))));
 if(a.additional_sources?.length)box.append(fold('同一结论的其他依据',...a.additional_sources.flatMap(x=>x.refs.map(quote))));
 if(reading?.state==='shown'){
  box.append(make('small','AI 解读 · 可按编号核对原话'),make('p',reading.text,'memoryText aiReading'));
  for(const v of a.notices||[])box.append(make('p',v,'minor'));
  if(a.reasoning?.route?.length){
   const vias={quote:'核对原文',deduce:'按条件推导',compute:'计算',contrast:'对照',gap:'待补依据'};
   const rows=a.reasoning.route.map((s,i)=>make('div',(i+1)+' · '+vias[s.via]+'　'+a.reasoning.goals[s.goal-1]+' '+s.refs.map(n=>'['+n+']').join('')+(s.depends.length?'　沿用步骤 '+s.depends.join('、'):''),'quote'));
   box.append(fold('查看各分问的依据和核对步骤',...rows))
  }
  if(a.reasoning?.proofs?.length){
   const rows=a.reasoning.proofs.map(p=>make('div',p.formula+'　'+p.refs.map(n=>'['+n+']').join(''),'quote'));
   box.append(fold('已验算的代数关系',...rows))
  }
  if(a.reasoning?.results?.length){
   const value=x=>typeof x==='string'?x:((x.src==='q'?'题设':'['+x.src+']')+' '+x.text);
   const rows=a.reasoning.results.map(s=>make('div',s.id+'　'+s.op+' ('+s.args.map(value).join('，')+') → '+(s.value===true?'成立':s.value===false?'不成立':s.value+s.unit),'quote'));
   box.append(fold('查看原文、题设与逐步计算',...rows))
  }
  if(reading.comparisons?.length)box.append(ruleCheck(reading.comparisons));
  if(reading.details)box.append(fold('展开相关背景与其他分支',make('p',reading.details,'memoryText aiDetails')));
  box.append(fold('查看全部已核结论和适用条件',make('p',a.answer,'memoryText')));
 }else{
  if(reading&&reading.state!=='skipped')box.append(make('p','本次解读未通过核对，保留已核结论。','note'));
  box.append(make('p',a.answer,'memoryText'));
 }
 if(a.notice)box.append(make('p',a.notice,'minor'));
 if(a.permissions){
  const {read,advise,execute}=a.permissions;
  const lines=[['查阅',read],['提出建议',advise],['执行仿真',execute]].map(([label,x])=>make('p',label+'　·　'+x.reason,'minor'));
  box.append(fold('本次可用范围　·　'+(read.allowed?'可查阅':'依据不足')+'　/　'+(advise.allowed?'可在条件内建议':'未开放建议')+'　/　未执行',...lines));
 }
 if(a.model_status==='fallback')box.append(make('p','模型筛选未通过，以下为本机核对结果。','note'));
 if(a.status==='no_evidence' && (a.graph?.related?.length || a.lessons?.lessons?.length)){
  box.append(make('p','检索找到了相关记录，但还不能确认它们能共同支持这个答案。以下路径和原话仅供逐条核对。','note'))
 }
 if(a.graph){
  const g=a.graph,items=g.related.map(x=>fold((x.additional?'关联补入':'也有路径')+' · '+(x.used?'回答已采用':'仅供查看')+'　'+x.claim,
    make('p',x.question,'minor'),...x.paths.map(s=>make('p',s,'limit')),...x.refs.map(quote),
    ...x.limits.flatMap(t=>[make('b','适用限制　'+t.claim),...t.refs.map(quote)]),
    ...x.explanations.flatMap(t=>[make('p','说明　'+t.claim),...t.refs.map(quote)])));
  if(items.length){
   const links=fold('知识关联　·　沿关系补入 '+g.added+' 条',make('p','路径说明如何找到相关记录。采用前仍需核对工况和原话。','minor'),...items);
   links.open=g.added>0;box.append(links)
  }else box.append(make('p',g.edges?'本次没有额外的关联路径。':'当前可查范围还没有已审核的知识连线。','minor'))
 }
 if(a.lessons){
  const d=a.lessons;
  const pane=group('entry',make('h3','过往尝试与经验'),
    make('p',d.model_status==='applied'?'分栏由模型建议，逐条回看原话。同一栏中的不同试验不能混为一次。':
     (d.model_status==='fallback'?'分栏未通过核对，保留原始摘句。':'按判断展示原始摘句，未调用模型分栏。'),'minor'));
  for(const x of d.lessons){
   const tags=[['worked','有效'],['failed','未奏效'],['uncertain','结果未定']].filter(([k])=>x[k]?.length).map(([,label])=>label);
   const card=fold((tags.length?'建议分栏 · '+tags.join('、')+'　':'')+x.claim,make('small','判断版本 '+x.version));
   card.open=tags.length>0;
   if(d.model_status==='applied'){
    for(const [k,label] of Object.entries({conditions:'当时的条件',tried:'尝试',worked:'有效',failed:'未奏效',uncertain:'结果未定',boundaries:'复用限制'})){
     if(x[k]?.length)card.append(make('b',label),...x[k].map(quote))
    }
    if(!x.tried.length)card.append(make('p','未标出尝试。','minor'));
    if(!x.worked.length&&!x.failed.length&&!x.uncertain.length)card.append(make('p','未标出试验结果。','minor'));
    if(!x.conditions.length&&!x.boundaries.length)card.append(make('p','适用范围还需核对。','minor'))
   }
   card.append(fold('核对全部原话',...x.quotes.map(quote)));pane.append(card)
  }
  if(!d.lessons.length)pane.append(empty('本次没有可回看的判断。'));
  box.append(pane)
 }
 if(a.citations.length)box.append(fold('逐条核对出处　'+a.citations.length+' 处',...a.citations.map(quote)));
 if(a.matches.length)box.append(fold('查看召回和筛选　'+a.matches.length+' 条',...a.matches.map(x=>make('p',(x.used?'采用':'未采用')+'　·　'+x.match+'　'+x.claim))));
 const feedback=group('row actions',make('small','本次回答'));
 for(const [choice,label] of Object.entries(votes)){
  feedback.append(button(label,()=>run(async()=>{
   await request('feedback',{query_id:a.query_id,choice});
   feedback.replaceChildren(make('small','已记录“'+label+'”，原结论保持不变。'));
   if(state.member){state.feedback=(await request('state')).feedback;renderVotes()}
  })));
 }
 box.append(feedback)
}
async function form(data){
 const target=$('report');target.textContent=space==='demo'?'正在核对实测请求…':'正在分析并核对旧记忆，请稍候…';
 try{
  const x=await request('form',data);
  $('result').hidden=true;
  await refresh();
  target.textContent=(space==='demo'?'历史响应 ':'模型调用 ')+x.calls+' 次，形成 '+x.proposed+' 条判断、'+x.linked+' 条关系提案。'
   +(space==='demo'?'本次回放沿用存档时的候选范围。':'系统对照了 '+x.ontology_pairs+' 组术语，补查 '+x.extra_pairs+' 组，新增 '+x.extra_links+' 条可能的联系。')
   +(x.limited?'本轮补查已达上限，仍有结论待核对。':'')
   +(x.isolated?'暂未采用的分类建议 '+x.isolated+' 条。':'')+(x.missing?'存在待澄清项，核准前请检查。':'')
   +(x.held?'暂缓 '+x.held+' 条。':'')+(!state.pending.some(r=>r.batch_id===x.batch)?'该批次已处理。':'');
  if(space==='demo'&&x.preview?.length){
   const entries=x.preview.map(h=>{
    const why=[...h.共同关系.map(v=>v.join(' → ')),...h.共同概念].join('、');
    return group('',make('b',(h.补查?'本体补查':'已有对照')+' · '+h.编号.join(' 与 ')),
     make('p','共同线索　'+why,'minor'),...h.编号.map(k=>make('p',k+'　'+x.atoms[k])));
   });
   target.append(fold('查看系统另外找出的关联线索 · '+entries.length+' 对判断',
    make('p','本机重新筛选了值得核对的判断。补查项没有发给模型，不会改动上面的示例。'),...entries));
  }
  if(space==='team'){$('message').value='';$('send').checked=false}
  if($('queue').getBoundingClientRect().top<0)window.scrollTo(0,0);
 }catch(e){target.textContent='本轮未提交。';throw e}
}
function switchSpace(){
 run(async()=>{
  const hash=location.hash.slice(1);
  panel='homeView';
  space=projectId||['team','graph','review','drafts'].includes(hash)||hash.startsWith('claim=')?'team':'demo';
  $('demo').hidden=!!projectId;
  $('report').replaceChildren();$('question').value=$('secret').value='';$('select').checked=$('send').checked=false;
  $('result').replaceChildren();$('result').hidden=true;$('desk').hidden=true;
  await refresh();$('desk').hidden=false;
  $('home').hidden=false;$('secondary').replaceChildren();$('secondary').hidden=true;
  for(const el of $('views').querySelectorAll('button'))el.setAttribute('aria-pressed',String(el.id==='homeView'));
  if(state.member&&hash==='graph')await changeView('graphView');
  if(state.member&&hash==='review')await changeView('revView');
  if(state.member&&hash==='drafts')$('queue').scrollIntoView({block:'start'});
  if(hash.startsWith('claim=')){
   const id=decodeURIComponent(hash.slice(6)),i=state.visible.findIndex(r=>r.id===id);
   if(i<0)return msg('这条团队结论已暂停或不可用，请重新核对依据。');
   const item=$('published').children[i];item.open=true;item.scrollIntoView({block:'center'});
  }
 });
}
for(const id of ['demo','team'])$(id).onclick=()=>{if(!busy&&id!==space)location.hash=id};
$('replay').onclick=()=>run(()=>form({case:caseId}));
$('live').onsubmit=ev=>{ev.preventDefault();run(()=>form({question:$('topic').value,message:$('message').value,send:$('send').checked}))};
$('ask').onsubmit=ev=>{ev.preventDefault();run(lookup)};
for(const id of ['connect','disconnect'])$(id).onclick=()=>run(async()=>{
 const key=id==='connect'?$('secret').value.trim():'';$('secret').value='';
 await setModelConnection(id==='connect',key);await refresh()
});
window.addEventListener('hashchange',switchSpace);
$('updateMetrics').onclick=()=>run(modelPanel);
$('stats').ontoggle=()=>{if($('stats').open)run(modelPanel)};
window.addEventListener('DOMContentLoaded',switchSpace);
