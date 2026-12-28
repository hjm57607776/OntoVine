'use strict';
let panel='homeView';
const panelBox=()=>$('secondary');
const info=t=>make('p',t,'minor');
function heading(n,title,desc){const h=make('h2',title);h.prepend(make('em',n));const s=make('section');s.append(h,info(desc));return s}
function checkedAction(text,action,fn){
 const input=make('input');input.type='checkbox';
 const label=make('label',text);label.prepend(input);
 const btn=button(action,()=>{if(input.checked)run(fn)},'primary');btn.disabled=true;
 input.onchange=()=>btn.disabled=!input.checked;
 return group('row actions',label,btn)
}
async function changeView(next){
 panel=next;showHelp(next);
 $('home').hidden=next!=='homeView';panelBox().hidden=next==='homeView';
 for(const el of $('views').querySelectorAll('button'))el.setAttribute('aria-pressed',String(el.id===next));
 $('title').textContent=({homeView:'查经验，整理新结论',taxView:'统一术语和分类',graphView:'顺着一条结论找证据',revView:'找出错误，暂停受影响的结论',labView:'跟着示例练习纠错',maintView:'检查旧结论是否还适用'})[next];
 panelBox().replaceChildren();
 if(next==='homeView'){await refresh();return}
 if(next==='maintView')return maintenancePanel();
 if(next==='taxView')return catalogView();
 if(next==='graphView')return graphPanel();
 await revisionView(next==='labView');
}
for(const el of $('views').querySelectorAll('button'))el.onclick=()=>run(()=>changeView(el.id));
async function graphPanel(){
 const g=await request('graph');
 const names=new Map(g.nodes.map(n=>[n.id,n.label]));
 const cites=ids=>ids.map(id=>{
  const x=g.statements[id];
  return fold('查看依据　'+x.claim,...x.refs.map(quote),
   ...x.limits.flatMap(a=>[make('p','限制　'+a.claim,'limit'),...a.refs.map(quote)]),
   ...x.explanations.flatMap(a=>[make('p','说明　'+a.claim),...a.refs.map(quote)]))
 });
 const h=heading('03','从关键词找回试验和出处','输入一个设备、参数或方法的名称。箭头表示两者的关系，展开引文可以核对原话。');
 h.append(make('span',g.nodes.length+' 个概念　 /　 '+g.edges.length+' 条有依据的连线','badge'));
 const search=make('input'),list=make('section');
 search.type='search';search.placeholder='查概念、别名、关系、工况或结论';search.setAttribute('aria-label',search.placeholder);
 const map=knowledgeMap(g);
 h.append(search);panelBox().append(h,map.root,list);
 function paint(){
  list.replaceChildren();
  const term=search.value.trim().toLowerCase();
  const matches=t=>t.toLowerCase().includes(term);
  const nodes=g.nodes.filter(n=>matches([n.label,...n.aliases,n.description].join(' ')));
  const show=new Set(nodes.map(n=>n.id));
  const edges=g.edges.filter(e=>show.has(e.source)||show.has(e.target)||matches([e.relation,e.limits].join(' ')));
  map.paint(nodes,edges,matches);
  if(!edges.length&&!nodes.length){
   if(map.root.hidden){
    const hint=g.pending?'正在核对分类变更，稍后请刷新。':term?'换一个词再试。':'还没有已核结论。在对话里写下实测经验，提交并核准第一条草稿后，就能在这里看到原话和版本。';
    list.append(empty(hint));
    if(!term&&!g.pending)list.append(button('去对话首页',()=>location.assign('/')),button('核对草稿',()=>location.hash='drafts'));
   }
   return;
  }
  if(edges.length)list.append(make('h2','可追溯的连线　'+edges.length));
  for(const e of edges){
   const text=names.get(e.source)+'　→　'+e.relation+'　→　'+names.get(e.target);
   const row=group('entry',make('h3',(e.polarity==='否定'?'【否定】 ':'')+text),
     make('p',e.limits||'未列出额外限定，请核对原话。','limit'),...cites(e.ids));
   list.append(row)
  }
  if(nodes.length)list.append(make('h2','概念与定义　'+nodes.length));
  for(const n of nodes)list.append(fold(n.label+(n.parent?'　属于　'+names.get(n.parent):''),
    make('p',n.description),make('p',n.aliases.length?'别名　'+n.aliases.join('、'):'','minor'),...cites(n.ids)));
 }
 search.oninput=paint;paint()
}
async function hierarchyPanel(catalog,report){
 const list=await request('hierarchy');
 const byId=new Map(catalog.classes.map(c=>[c.编号,c]));
 function definitions(x){
  const box=group('quote'),parent=byId.get(x.parent),child=byId.get(x.child);
  if(!parent||!child){box.append(info('定义已变化，请重新打开「审核术语和分类」。'));return box}
  box.append(make('b','子类　'+child.名称),make('p',child.含义),make('b','父类　'+parent.名称),make('p',parent.含义));
  const rules=[],seen=new Set();
  for(let c=parent;c&&!seen.has(c.编号);c=byId.get(c.上位)){
   seen.add(c.编号);
   for(const kind of ['属性','关系','约束']){
    for(const [name,value] of Object.entries(c[kind]||{}))rules.push(info(c.名称+' · '+kind+'　'+name+'　'+value))
   }
  }
  box.append(rules.length?fold('会继承的字段和约束　'+rules.length,...rules):info('父类没有声明额外字段。具体实例的取值不会传给其他对象。'));
  return box
 }
 const section=heading('05','哪些类别可以归到一起？','例如，圆管是管道的一种。系统跨批次查找类似的分类关系，再用原文和反例复查。你确认后，子类才能沿用上一级的定义。');
 const where=x=>x.child_label+'　是　'+x.parent_label+'　的一种';
 const notes=make('div');
 if(state.connected){
  section.append(checkedAction('同意发送当前授权范围的已审定义、关系、实例及相关原文到所选模型，可能多次调用','查找分类建议',async()=>{
   notes.replaceChildren(info('正在比对全库类别，并核对候选关系的原始依据…'));
   try{
    const result=await request('hierarchy_run',{send:true});
    section.replaceWith(await hierarchyPanel(await request('taxonomy'),result));
   }finally{
    if(section.isConnected){
     notes.replaceChildren();
     const consent=section.querySelector('input');consent.checked=false;consent.onchange()
    }
   }
  }));
 }else section.append(info('连接模型后可运行新一轮归纳。已保存的建议仍可在本机审核。'));
 section.append(notes);
 if(report){
  const {labels,induction,dream}=report;
  const names=new Map(induction.candidates.map(c=>[c.id,[labels[c.left],labels[c.right]].join(' 与 ')]));
  const verdict={subclass:'建议继承',role:'角色',same:'同义',overlap:'范围交叠',homonym:'同名',uncertain:'待核',unrelated:'无从属关系',
   propose:'建议提交',retain:'保留',reject:'不建议',revise:'建议复查',hold:'待补证'};
  const describe=x=>x.child&&x.parent?labels[x.child]+' → '+labels[x.parent]:names.get(x.id);
  const result=x=>group('entry',make('b',describe(x)+'　·　'+(verdict[x.decision]||x.decision)),make('p',x.reason),
   ...(x.considered?[info('本次取样 '+x.considered.length+' 条关系，另有 '+x.omitted+' 条未交给模型。')]:[]),
   ...(x.issues||[]).map(t=>make('p',t,'note')));
  notes.append(make('p','比较 '+induction.candidates.length+' 对类别，提出 '+induction.proposals.length+' 条继承建议。复盘检查 '+dream.reviews.length+' 项，新增待审 '+report.count+' 条。','note'));
  if(induction.decisions.length)notes.append(fold('查看本轮归纳理由',...induction.decisions.map(result)));
  if(dream.reviews.length)notes.append(fold('查看本轮独立复盘意见',...dream.reviews.map(result)));
  if(dream.findings?.length)notes.append(fold('其他需核查的线索',...dream.findings.map(x=>info([names.get(x.id),x.reason||x.message].filter(Boolean).join('　')))));
  if(induction.partitioned)notes.append(info('定义已分页对照。跨页仍按共同实例和定义用词查找，不能保证覆盖所有类别对。'));
  if(induction.state==='unreviewed'||dream.state==='unreviewed')notes.append(info('部分模型结果未能核实，请检查原文再复盘。'));
 }
 for(const [key,title] of [['pending','待核层级'],['active','已核层级'],['paused','依据变化']]){
  if(!list[key].length)continue;
  section.append(make('h3',title+'　'+list[key].length));
  for(const x of list[key]){
   const box=group('entry',definitions(x),make('p',x.reason),make('p',x.dream_reason));
   for(const e of x.evidence)box.append(fold(e.claim,...e.refs.map(quote)));
   for(const why of x.blockers)box.append(make('p',why,'note'));
   const decide=async decision=>{
    await request('hierarchy_decide',{id:x.id,decision,checked:true});
    await changeView('taxView');toast('层级审核结果已保存。')
   };
   if(key==='pending'&&x.can_accept&&byId.has(x.child)&&byId.has(x.parent))box.append(checkedAction('已核对父类规则对所有子类实例均适用，且原文无冲突','核准继承',()=>decide('accept')));
   box.append(button(key==='pending'?'驳回':'停用此层级',()=>{if(confirm('确认后将重新检查相关定义。继续吗？'))run(()=>decide(key==='pending'?'reject':'retire'))}));
   section.append(fold(where(x),box))
  }
 }
 return section
}
async function catalogView(){
 const data=await request('taxonomy');
 const h=heading('05','审核概念、关系和说法','先到「提问与整理」核准结论。这里会列出相关的术语建议。采用后，系统整理新材料时会参考这些定义。');
 h.append(make('span','可用类别 '+data.classes.length+'　 /　 可用关系 '+data.relations.length+'　 /　 待审 '+data.pending.length+'　 /　 暂停 '+data.paused.length,'badge'));
 for(const s of data.warnings)h.append(make('p',s,'note'));
 const search=make('input'), found=group('entry');
 search.type='search';search.placeholder='查简称或别名，核对它在哪些场景可用';
 search.setAttribute('aria-label','按简称查找限定别名');
 found.setAttribute('aria-live','polite');
 let seq=0,timer;
 search.oninput=()=>{
  const n=++seq,term=search.value.trim();
  clearTimeout(timer);found.replaceChildren();
  if(!term)return;
  timer=setTimeout(async()=>{
   if(!found.isConnected||n!==seq)return;
   try{
    const {scoped_matches:rows}=await request('taxonomy',{term});
    if(!found.isConnected||n!==seq)return;
    if(!rows.length){found.append(info('当前可见的限定别名中没有匹配项。'));return}
    if(rows.some(r=>r.ambiguous))found.append(make('p','同一简称有多个适用范围，请根据出处核对含义。','note'));
    for(const r of rows)found.append(make('p',r.term+'　·　'+r.label+'　｜　'+r.scope),info(r.source));
   }catch{if(n===seq&&found.isConnected)found.replaceChildren(info('未能查询限定别名，请刷新后再试。'))}
  },180);
 };
 h.append(search,found);
 if(space==='team'&&state.connected){
  const fresh=await request('state');
  if(fresh.visible.length){
   const pick=make('select');pick.setAttribute('aria-label','选择补建本体的已核判断');pick.style.maxWidth='100%';
   for(const row of fresh.visible){const opt=make('option',row.claim);opt.value=row.id;pick.append(opt)}
   const consent=checkedAction('允许将所选判断、附注、摘句和相关定义发给 所选模型','生成待核提案',async()=>{
    const out=await request('remodel',{id:pick.value,send:true});
    await changeView('taxView');toast(out.created?'已增加 '+out.created+' 项待核提案。':out.reason||'没有新增提案。')
   });
   pick.onchange=()=>{const check=consent.querySelector('input');check.checked=false;check.onchange()};
   h.append(fold('从旧结论中补充术语和关系',info('选一条已核准的结论，让模型提出分类建议。原结论不会改变。'),pick,consent))
  }
 }
 function item(x,pending){
  const c=x.candidate, title=c.名称||c.原词||[c.主语,c.关系,c.宾语].join(' ');
  const body=group('entry');
  for(const [k,v] of Object.entries(c))if(k!=='依据'&&v)body.append(make('p',k+'　'+(typeof v==='object'?JSON.stringify(v):v)));
  for(const a of x.evidence)body.append(...a.原话依据.map(quote));
  for(const s of [...x.blockers,...x.warnings])body.append(make('p',s,'note'));
  async function decide(decision){
   await request('taxonomy_decide',{id:x.id,decision,checked:decision==='accept'});
   await changeView('taxView');toast('审核结果已保存，关联依赖已重新核对。')
  }
  if(pending&&x.can_accept)body.append(checkedAction('已核对定义、原话和依赖','核准提案',()=>decide('accept')));
  body.append(button(pending?'驳回提案':'停用此项',()=>{if(confirm(pending?'确认驳回这项提案？':'停用后依赖项将重新核对。继续吗？'))run(()=>decide(pending?'reject':'retire'))}));
  return fold(x.kind+'　·　'+title+(pending&&!x.can_accept?'　｜　暂缓':''),body)
 }
 if(space==='team')panelBox().append(await hierarchyPanel(data));
 panelBox().append(h);
 for(const [key,tag] of [['pending','待核提案'],['active','已审核'],['paused','依赖已变']]){
  if(!data[key].length)continue;
  const box=make('section');box.append(make('h2',tag+'　'+data[key].length));
  for(const x of data[key])box.append(item(x,key==='pending'));panelBox().append(box)
 }
 if(!data.pending.length&&!data.active.length&&!data.paused.length)h.append(empty('这里暂时没有建议。先在「提问与整理」核准一条有出处的结论。'))
}
function runSummary(d){
 const box=make('div');
 if(!d?.workflow)return box;
 const w=d.workflow;
 box.append(make('h3','待检查 '+w.inputs_expected+' 份　·　已检查 '+w.inputs_processed+' 份'),
            info('系统整理'+(w.organized?'完成一次整理':'未完成')+'，目录 '+w.index_entries+' 项。'));
 if(w.failures?.length)box.append(make('p','有 '+w.failures.length+' 项分析未通过，保留上一次完整目录。','note'));
 const pages=Object.entries(d.pages||{}).filter(([k,v])=>!v.startsWith('MOVED TO')).map(([k,v])=>{
   const lines=v.split('\n').filter(s=>!s.startsWith('<!-- dream-item ')&&!s.startsWith('metadata:'));
   const title=(lines.find(x=>x.startsWith('description:'))||k).replace(/^description:\s*/,'');
   return fold(title,make('div',lines.slice(lines.lastIndexOf('---')+1).join('\n'),'memoryText'))
 });
 if(pages.length)box.append(fold('只读查看本轮目录与原话',...pages));
 return box
}
function unifiedReview(label){
 const section=heading('4.2','让模型交叉查错','系统会一起核对结论、出处、术语分类和过往回答，找出可能矛盾的地方。你决定要不要更正。');
 if(!state.connected){
  section.append(info('要用模型交叉检查，先在「提问与整理」连接模型。只想检查本库的记录时，可以直接使用下面的「检查一批结论」。'));
  return section
 }
 const full=make('input');full.type='checkbox';
 const choice=make('label','完整复盘所有可用判断及可追溯历史解读。默认只排日常批次。');choice.prepend(full);
 const out=make('div');
 const action=checkedAction('同意本轮向所选模型分批发送授权的判断、原文、关系、类别和历史解读。完整复盘可能产生较多调用。','开始统一复核',async()=>{
   const all=full.checked;
   const consent=action.querySelector('input');consent.checked=false;consent.onchange();
   out.replaceChildren(info('正在核对材料和引用，请保持当前页面打开…'));
   try{
    const r=await request('review_run',{send:true,full:all});
    const names={review:'判断与关联',ontology:'本体',history:'历史解读',atom:'原子记忆',link:'知识关联',composite:'复合记忆'};
    const calls=Object.values(r.calls).reduce((a,b)=>a+b,0);
    out.replaceChildren(make('h3',(all?'完整':'日常')+'复盘　·　'+calls+' 次模型请求'));
    for(const [k,c] of Object.entries(r.plan.coverage))out.append(info(names[k]+'　已排 '+c.scheduled+' / '+c.total+'　'+(r.plan.skipped[k]||'')));
    if(r.plan.model_status==='rejected')out.append(info('主控计划未通过检查，已使用程序校验过的顺序。'));
    out.append(fold('实际执行顺序',info(r.executed.map(t=>names[t.kind]).join(' → '))));
    const g=r.projection;
    out.append(info('有具体对象连线的判断 '+g.with_instances+' / '+g.selected+'。通用规则可以不带实例。'));
    if(g.missing.length)out.append(fold('已审说法未连入图　'+g.missing.length+' 条',
     ...g.missing.map(x=>group('quote',make('b',label(x.target)),info(x.reason),...x.refs.map(quote)))));
    out.append(make('h3','判断与关联疑点 '+r.suggestions.length+' 条'));
    r.suggestions.forEach((v,i)=>{
     const impact=r.impacts[i], job=impact.task, deps=impact.dependencies;
     const box=group('quote',make('b',names[v.layer]+'　'+label(v.target)),make('p',v.reason),info(v.proposal||''));
     box.append(info('交给 '+job.assignee+'　'+job.action),info('需回查的关联 '+deps.edges.length+' 条，历史解读 '+deps.history.length+' 次。尚未更改任何判断。'));
     if(v.refs?.length)box.append(fold('核对依据',...v.refs.map(quote)));
     out.append(box)
    });
    if(r.hierarchy){
     const reviews=r.hierarchy.dream.reviews;
     out.append(make('h3','本体复盘 '+reviews.length+' 项　·　送审 '+r.queued+' 项'));
     for(const x of reviews)out.append(fold(r.hierarchy.labels[x.child]+' → '+r.hierarchy.labels[x.parent],info(x.reason),...(x.issues||[]).map(info)));
     out.append(button('去审核术语和分类',()=>run(()=>changeView('taxView'))))
    }
    const flagged=r.answers.flatMap(x=>x.report.suggestions);
    out.append(make('h3','历史解读 '+r.answers.length+' 次　·　疑点 '+flagged.length+' 处'));
    for(const s of flagged)out.append(fold(s.reason,info(s.proposal),...s.refs.map(quote)));
   }catch(e){out.replaceChildren(info('本轮未完成，不能据此认定没有问题。'));throw e}
 });
 full.onchange=()=>{const c=action.querySelector('input');c.checked=false;c.onchange()};
 section.append(choice,action,out);return section
}
async function revisionView(lab){
 const d=await request('cycle',{lab}),s=d.state,names=new Map(d.nodes.map(x=>[x.id,x.label]));
 const label=id=>names.get(id)||id;
 const left=heading('4.1',lab?'已知问题 · W 批的时间单位错了':'有人指出了问题',lab?'更正只针对 W 批导出工具。预览时可核对影响链，确认前不改变状态。':'选择有问题的结论或出处，写下原因。确认暂停后，系统会保留记录，但不再把它用于问答和整理。');
 const right=heading('4.2',lab?'找未知问题 · 检查 A 批草稿':'检查一批结论',lab?'复查工况、公开依据、升力时序及初稿。没有提供复核意见。':'首次打开或内容发生变化时，系统会在库内检查最多 5 条结论。你也可以随时点下面的按钮再查一批。');
 const actions=make('div'),preview=make('div'),scan=make('div'),history=make('section');
 async function update(){
  $('result').hidden=true;$('result').replaceChildren();await refresh();await changeView(lab?'labView':'revView')
 }
 async function plan(args){
  preview.replaceChildren();
  const r=await request('preview',{lab,...args}),card=heading('→','核对影响范围',r.reason);
  card.append(make('h3','本次将暂停 '+r.affected.length+' 项'));
  for(const key of r.affected){
   const path=r.paths[key]||[key];
   card.append(make('p',path.map(label).join(' → '),'note'))
  }
  card.append(fold('仍可用 '+r.retained.length+' 项',...r.retained.map(k=>make('p',label(k)))));
  if(r.affected.length)card.append(checkedAction('已核对原因和影响范围','确认暂停',async()=>{
   await request('apply',{lab,...args,token:r.token,checked:true});await update();toast('已暂停，可在更正记录里恢复。')
  }));
  preview.append(card);preview.scrollIntoView({block:'nearest'})
 }
 if(lab){
  left.append(group('quote',make('small',d.sample.source),make('div',d.sample.correction)));
  left.append(button('预览 W 批影响范围',()=>run(()=>plan({target:'W.time'})),'primary'))
 }else if(d.nodes.length){
  const sel=make('select');sel.setAttribute('aria-label','待核对的判断或依据');
  for(const node of d.nodes)if(!s.paused.includes(node.id))sel.add(new Option((node.kind==='source'?'依据　':'判断　')+node.label,node.id));
  const why=make('textarea');why.placeholder='哪份原话或哪项条件有误？';why.rows=3;why.maxLength=600;
  if(sel.length)actions.append(sel,why,button('预览影响范围',()=>run(()=>plan({target:sel.value,reason:why.value.trim()})),'primary'));
  else actions.append(info('当前没有可暂停的记录。'));
  actions.className='revForm';left.append(actions)
 }else left.append(empty('还没有核准的结论。先去「提问与整理」核对一条草稿，再回来查错。'));
 const online=make('input');online.type='checkbox';
 if(!lab&&space==='team'&&state.connected){
  const ck=make('label','同时将本批判断、引文与相关历史解读发送给所选模型复核');ck.prepend(online);right.append(ck)
 }
 const suggestion=(v,caption)=>{
  const b=group('quote',make('b',caption+label(v.target)),make('p',v.reason),info(v.proposal||''));
  if(v.refs?.length)b.append(fold('核对依据',...v.refs.map(quote)));
  if(names.has(v.target)&&!s.paused.includes(v.target))b.append(button('预览这项建议的影响',()=>run(()=>plan({target:v.target,dream:true}))));
  return b
 };
 for(const item of d.alerts||[])scan.append(suggestion(item,'上次复查　'));
 if(d.directory?.workflow)scan.append(runSummary(d.directory));
 const scanButton=button(lab?'独立复查 A 批':'检查一批结论',()=>run(async()=>{
  scan.replaceChildren(info('正在复查…'));
  const send=online.checked;online.checked=false;
  const report=await request('scan',{lab,send});
  scan.replaceChildren();
  scan.append(runSummary(report));
  if(report.summary)$('due').textContent=report.summary;
  if(report.model_status==='fallback')scan.append(make('p','部分模型结果未通过核对。对应材料仅展示本机检查结果。','note'));
  const items=report.suggestions||[];
  scan.append(make('h3','复核建议 '+items.length+' 条　·　未改写任何判断'));
  for(const v of items)scan.append(suggestion(v,v.origin==='model'?'模型建议　':''));
  if(report.retried)scan.append(info('第一次输出格式有误，已重试一次。'));
  if(report.remaining>0)scan.append(info('本批未覆盖其他 '+report.remaining+' 条判断。可继续复查下一批。'));
  for(const c of report.checks||[]){
   const box=fold((({review:'需复核',keep:'保留',unknown:'待补证',checked:'已查'})[c.status]||c.status)+'　'+c.label,info(c.reason||''),...(c.refs||[]).map(quote));
   scan.append(box)
  }
  for(const m of report.model_suggestions||[])if(!items.some(x=>x.target===m.target))scan.append(fold('模型另提建议 · 仅供核查',make('p',m.reason||m.proposal||label(m.target)),...(m.refs||[]).map(quote)));
 }),'primary');
 right.append(group('row actions',scanButton),scan);
 if(!lab&&space==='team')right.append(button('去审核分类建议',()=>run(()=>changeView('taxView'))));
 history.append(make('h2','更正与恢复记录'));
 for(const event of [...s.events].reverse()){
  const box=group('entry',make('b',(event.active?'暂停中　':'已恢复　')+label(event.target)),make('p',event.reason));
  if(event.active)box.append(checkedAction('已确认应撤销本次暂停','解除这次暂停',async()=>{
   const r=await request('restore',{lab,event:event.id,checked:true});await update();toast('本次恢复 '+r.restored.length+' 项。其他失效原因保持不变。')
  }));history.append(box)
 }
 if(!s.events.length)history.append(info('暂无更正记录。'));
 const status=heading('✓','当前范围',lab?'仅供模拟。A / W 的更正记录与团队工作区和三场景演练独立保存。':'显示当前授权范围内的判断及原件。');
 status.append(make('p','可用 '+s.available.length+' 项　·　暂停 '+s.paused.length+' 项','badge'));
 for(const n of d.nodes)status.append(make('p',(s.paused.includes(n.id)?'暂停　':'可用　')+n.label,s.paused.includes(n.id)?'note':'minor'));
 if(!lab&&space==='team')panelBox().append(unifiedReview(label));
 panelBox().append(group('revGrid',left,right),preview,history,status)
}
