'use strict';
// This is a projection of the authorized graph, never an inferred relation.
function knowledgeMap(g){
 let filteredEdges=g.edges;
 const root=group('knowledgeMap'),byId=new Map(g.nodes.map(n=>[n.id,n]));
 const menu=make('select'),diagram=group('mapDiagram'),proof=group('mapProof');
 const prompt=make('label','从这里开始　');
 menu.setAttribute('aria-label','选择概念或已核结论');prompt.append(menu);
 const nav=group('mapNav',prompt),intro=make('p','','minor');
 root.append(nav,intro,group('mapBody',diagram,proof));
 const vs=(x)=>button('查看修订历史',()=>run(async()=>{
  const {versions}=await request('history',{id:x.id});
  if(!versions.some(v=>v.current&&v.version===x.version)){
   proof.replaceChildren(make('p','这条结论的状态已变，请刷新图谱。'));return;
  }
  const timeline=group('mapHistory',make('b','历次核准的内容'));
  for(const v of versions.slice().sort((a,b)=>b.version-a.version)){
   timeline.append(group('mapVersion',make('b','版本 '+v.version+(v.current?' · 现行':' · 仅供追溯')),
    make('p',v.claim),...[...v.limits,...v.explanations].map(y=>make('p',y.claim)),make('small',v.decided_at)));
  }
  proof.querySelector('.mapHistory')?.remove();proof.append(timeline);timeline.scrollIntoView({block:'nearest'});
 }),'mapVersions');
 function inspect(title,desc,ids){
  proof.replaceChildren(make('h3',title));
  if(desc)proof.append(make('p',desc,'limit'));
  for(const id of ids){
   const x=g.statements[id];if(!x)continue;
   const card=group('mapCard',make('small','已核结论 · 版本 '+x.version),make('p',x.claim),
    ...x.refs.map(quote),...[...x.limits,...x.explanations].flatMap(p=>[make('p',p.claim),...p.refs.map(quote)]),vs(x));
   proof.append(card);
  }
  proof.scrollTop=0;
 }
 function concept(id){
  menu.value='n'+id;diagram.replaceChildren();
  const n=byId.get(id),edges=filteredEdges.filter(e=>e.source===id||e.target===id);
  const center=button(n.label,()=>inspect(n.label,n.description,n.ids),'mapCenter');
  const branches=group('mapBranches');
  diagram.append(center,branches);inspect(n.label,n.description,n.ids);
  for(const e of edges){
   const out=e.source===id,other=byId.get(out?e.target:e.source);
   const relation=(e.polarity==='否定'?'否定 · ':'')+e.relation;
   const arrow=button(out?relation+' →':'← '+relation,()=>{
    for(const b of branches.querySelectorAll('.mapLine'))b.setAttribute('aria-pressed',String(b===arrow));
    inspect(byId.get(e.source).label+' → '+relation+' → '+byId.get(e.target).label,e.limits,e.ids);
   },'mapLine');
   if(e.limits)arrow.append(make('small',e.limits.slice(0,50)+(e.limits.length>50?'…':'')));
   arrow.title=e.limits||'核对支持这条关系的原话';
   const label=e.instances?.[out?'target':'source']||other.label;
   const node=button(label,e.source===e.target?()=>arrow.click():()=>concept(other.id),'mapNode');
   node.title=other.label;branches.append(group('mapBranch',arrow,node));
  }
  if(!edges.length)branches.append(make('p','这个概念还没有核准的关系。','minor'));
 }
 function statement(id){
  const s=g.statements[id];diagram.replaceChildren();
  const center=button(s.claim,()=>inspect('结论与全部出处','',[id]),'mapCenter');
  const branches=group('mapBranches');
  for(const r of s.refs){
   const see=button(r.位置,()=>proof.replaceChildren(make('h3','核对原话'),quote(r),vs(s)),'mapNode');
   branches.append(group('mapBranch',make('span','出处 →','mapLine'),see));
  }
  diagram.append(center,branches);inspect('结论与全部出处','',[id]);
 }
 const select=()=>menu.value[0]==='n'?concept(menu.value.slice(1)):statement(menu.value.slice(1));
 menu.onchange=select;
 function paint(nodes,edges,matches){
  filteredEdges=edges;
  const options=new Set([...nodes.map(n=>n.id),...edges.flatMap(e=>[e.source,e.target])]);
  const statements=Object.values(g.statements).filter(x=>matches([x.claim,...x.refs.map(r=>r.摘句)].join(' ')));
  menu.replaceChildren();
  for(const n of g.nodes)if(options.has(n.id))menu.add(new Option('概念 · '+n.label,'n'+n.id));
  for(const x of statements)menu.add(new Option('结论 · '+x.claim.slice(0,65),'s'+x.id));
  const connected=edges.find(e=>e.source!==e.target)||edges[0];
  const start=nodes.find(n=>n.id===connected?.source||n.id===connected?.target)?.id||connected?.source||options.values().next().value;
  root.hidden=!start&&!statements.length;
  if(root.hidden){proof.replaceChildren();diagram.replaceChildren();return}
  menu.value=start?'n'+start:'s'+statements[0].id;
  intro.textContent=start?'点概念可以继续往下查，点箭头核对关系的适用条件和原话。下拉框可切换到已核结论。':'点击右侧的出处查看原话。核准概念和关系后，这里还会显示它们之间的联系。';
  select();
  if(connected&&!matches(''))diagram.querySelector('button.mapLine')?.click();
 }
 return {root,paint};
}
