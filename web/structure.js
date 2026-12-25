'use strict';
const call=(name,body={})=>api('team/'+name,body);
let data,tab='concepts',ticket=0;
const policyNames={batch:'要求唯一批次',simulation:'另要求正运动黏度',compare:'明确为跨批对比活动',symmetric:'对称关系',transitive:'传递关系'};
function lineageRules(group,key){
 const r=data[group][key];
 return [policyNames[r.policy],...(r.parent?lineageRules(group,r.parent):[])].filter(Boolean);
}
const titles={concepts:'概念',relations:'关系',nodes:'记录',edges:'实际连接'};
const actions={add:'新增',alias:'补别名',edit:'改名称或说明',disable:'停用',enable:'重新启用'};
const allowed=()=>data.versions[0].v===data.v;
const caption=k=>data.concepts[k]?.label||'';
const edgeText=i=>caption(i.left)+' → '+caption(i.right);
function available(k){
 while(k){const r=data.concepts[k];if(!r?.active)return false;k=r.parent}
 return true;
}
function enabled(group,key){
 const r=data[group][key];return group==='concepts'?available(key):r.active&&available(r.left)&&available(r.right);
}
function options(choices,id){
 const sel=make('select');sel.id=id;
 for(const [k,t] of choices)sel.add(new Option(t,k));
 return sel;
}
function defs(group){
 return Object.entries(data[group]).filter(([k])=>enabled(group,k)).map(([k,r])=>[k,r.label+(r.left?'　'+edgeText(r):'')]);
}
function entry(label,node){const e=make('label',label);e.append(node);$('inputs').append(e);return node}
function input(id,label,text='',required=false,limit=160){
 const e=make('input');e.id=id;e.maxLength=limit;e.required=required;e.value=text;return entry(label,e)
}
async function reload(v=null){
 const n=++ticket;const next=await call('vocab',{v});
 if(ticket!==n)return;
 data=next;msg('');
 $('ver').replaceChildren(...data.versions.map(r=>new Option('v'+r.v+'　'+r.reason,r.v)));
 $('ver').value=data.v;
 paint();
}
function paint(){
 const def=['concepts','relations'].includes(tab);
 const source=data[tab],query=$('filter').value.trim().normalize('NFKC').toLowerCase();
 $('tabs').replaceChildren(...Object.entries(titles).map(([k,t])=>{
  const b=button(t+'　'+Object.keys(data[k]).length,()=>{tab=k;$('filter').value='';paint()});
  b.setAttribute('aria-pressed',String(tab===k));return b;
 }));
 $('queue').hidden=!allowed();$('new').hidden=!allowed();$('new').textContent='新增'+titles[tab];
 const table=make('table'),head=make('tr'),tbody=make('tbody');
 let columns,rows=[],note;
 const row=(...cells)=>{
  if(query&&!cells.map(x=>x.textContent||x).join(' ').normalize('NFKC').toLowerCase().includes(query))return;
  const tr=make('tr');
  for(const v of cells){const td=make('td');td.append(v);tr.append(td)}
  rows.push(tr);
 };
 if(def){
  columns=[titles[tab]+'与别名',tab==='concepts'?'上级分类':'左端 → 右端','含义与适用范围','维护'];
  const count=Object.values(source).filter(r=>r.active).length;
  note=Object.keys(data.clusters[tab]).length+' 组　·　'+count+' 个启用　·　'+(count>=data.reminders[tab]?'建议复查重复定义，仍可新增':'数量只用于提醒整理');
  for(const keys of Object.values(data.clusters[tab]))for(const key of keys){
   const it=source[key],name=group('',make('strong',it.label));
   for(const text of lineageRules(tab,key))name.append(make('small',text));
   if(it.aliases?.length)name.append(make('small',it.aliases.join('、')));
   if(!enabled(tab,key))name.append(make('span',it.active?'依赖项停用':'已停用','badge'));
   const buttons=group('');
   if(allowed())for(const a of (it.active?['alias','edit','disable']:['enable']))buttons.append(button(actions[a],()=>edit(a,key)));
   else buttons.append('历史定义');
   row(name,tab==='concepts'?caption(it.parent)||'顶层概念':edgeText(it),it.description||'—',buttons);
  }
 }else{
  const node=id=>data.nodes.find(n=>n.id===id)?.label||'';
  columns=tab==='nodes'?['记录','当时分类','本体版本','出处']:['左端','当时关系','右端','本体版本'];
  note='记录保留登记当时的术语与版本。定义版本筛选不等同于时间快照。';
  for(const r of source)if(tab==='nodes')row(r.label,r.term,'v'+r.v,r.source||'来自案例或复核');
  else row(node(r.a),r.term,node(r.b),'v'+r.v);
 }
 for(const k of columns)head.append(make('th',k));
 const thead=make('thead');thead.append(head);tbody.append(...rows);table.append(thead,tbody);
 $('board').replaceChildren(group('bar',make('span',note)),table);
 if(!rows.length)$('board').append(make('div','没有匹配的记录。','blank'));
 $('foot').textContent='更名保留旧称。含义、上下级或连接方向改变时另建定义。导出采用 RDF / OWL 2 的 JSON-LD 表达，含当前选定版本内的记录与出处指针，请按权限保管。';
}
let preview=null,seq=0;
function clearPreview(){
 seq++;preview=null;$('impact').hidden=true;$('impact').replaceChildren();$('error').textContent='';
 $('accept').textContent=tab==='nodes'?'保存记录':'预览影响';
}
function review(lines,tick){
 const check=make('input');check.id='approve';check.type='checkbox';check.required=true;
 const label=make('label');label.append(check,tick);
 $('impact').replaceChildren(...lines.map(t=>make('p',t)),label);$('impact').hidden=false;
 $('accept').textContent=tab==='edges'?'确认连接':'发布新版本';
}
async function edit(action,key='',proposal=null){
 const group=tab,def=group in data.clusters;
 $('inputs').replaceChildren();$('near').textContent='';clearPreview();
 const it=key?data[group][key]:{};
 $('heading').textContent=actions[action]+titles[group]+(key?' · '+it.label:'');
 let payload;
 if(def){
  if(['add','edit','alias'].includes(action)){
   const name=input('defName',action==='alias'?'另一个叫法':'名称',action==='edit'?it.label:'',true,45);
   name.oninput=async()=>{
    const n=++seq;$('near').textContent='';
    if(!name.value.trim())return;
    const d=await call('similar',{group,label:name.value.trim()});if(n!==seq)return;
    const list=d.hits.filter(x=>x.key!==key);
    $('near').textContent=list.length?'可先核对　'+list.map(h=>h.label+(h.usable?'':'（不可用）')+(h.weak?'（'+h.source+'，仅供查重'+(h.ambiguous?'，可能多义':'')+'）':'')).join('、'):'没有发现明显近名，仍需人工核对含义。';
   };
   if(action!=='alias')input('desc','含义和使用边界',it.description||'',action==='add',200);
   if(action==='add'&&group==='concepts')entry('归类',options([['','独立的顶层概念'],...defs('concepts')],'parent'));
   if(action==='add'&&group==='relations'){
    entry('左端必须属于',options(defs('concepts'),'left'));
    entry('右端必须属于',options(defs('concepts'),'right'));
   }
  }
  if(action==='add'){
   const policies=group==='concepts'?['batch','simulation','compare']:['symmetric','transitive'];
   const selection=entry('附加本体规则',options([['','沿用上级或端点规则'],...policies.map(k=>[k,policyNames[k]])],'policy'));
   const context=make('small','');$('inputs').append(context);
   function refreshRules(){
    const parent=$('parent')?.value;
    const family=[];let k=parent;
    while(k){family.push(k);k=data.concepts[k].parent}
    const inherited=parent?lineageRules(group,parent):[];
    const same=$('left')?.value===$('right')?.value;
    const available={batch:family.includes('Material'),simulation:inherited.includes(policyNames.batch),compare:family.includes('Activity'),symmetric:same,transitive:same};
    for(const o of Array.from(selection.options).slice(1))o.disabled=!available[o.value]||inherited.includes(o.text);
    if(selection.selectedOptions[0]?.disabled)selection.value='';
    context.textContent=group==='concepts'?'材料子类可要求批次，下一级可另要求运动黏度。活动子类可用于跨批对比。'+(inherited.length?' 已继承　'+inherited.join('、'):''):'两端为同一分类时可选对称或传递。请确认含义在所有实例上都成立。';
   }
   for(const key of ['parent','left','right'])$(key)?.addEventListener('change',refreshRules);
   refreshRules();
  }
  input('reason','变更理由', '',true);
  if(proposal){$('defName').value=proposal.label;$('defName').readOnly=true;$('reason').value=proposal.reason.slice(0,160);$('defName').oninput()}
  payload=()=>({group,action,key,policy:$('policy')?.value||'',proposal:proposal?.id||'',expected:data.v,label:$('defName')?.value||'',description:$('desc')?.value||'',left:$('left')?.value||'',right:$('right')?.value||'',parent:$('parent')?.value||'',reason:$('reason').value});
 }else if(tab==='nodes'){
  const docs=await api('sources',{});
  entry('归入已有概念',options(defs('concepts'),'type'));
  input('instance','用一句话描述这条记录，不粘贴原始数据','',true,200);
  entry('原件依据',options(docs.hits.map(r=>[r.code,r.code+' · '+r.path.split('/').pop()]),'src'));
  payload=()=>({expected:data.v,kind:$('type').value,label:$('instance').value,source:$('src').value});
 }else{
  const entries=data.nodes.filter(n=>n.source&&available(n.kind)).map(n=>[n.id,caption(n.kind)+'　/　'+n.label+'　·　'+n.source]);
  if(entries.length<2){msg('请在“记录”中先添加两条有出处的记录，再将它们连接。');return}
  entry('左端记录',options(entries,'from'));entry('关系和方向',options(defs('relations'),'predicate'));entry('右端记录',options(entries,'to'));
  $('to').selectedIndex=1;
  payload=()=>({expected:data.v,kind:$('predicate').value,a:$('from').value,b:$('to').value});
 }
 $('inputs').oninput=clearPreview;
 $('change').onsubmit=async ev=>{
  ev.preventDefault();$('error').textContent='';const b=$('accept');b.disabled=true;
  try{
   const body=payload();const n=++seq;
   if(def){
    const r=await call('change',{...body,publish:preview||false});if(n!==seq)return;
    if(!preview){
     preview=r.signature;
     review([body.policy?'本次新增规则　'+policyNames[body.policy]:'',r.near.length?'相近定义　'+r.near.map(h=>h.label).join('、'):'未发现其他明显近名。',
       '关联 '+r.nodes+' 条记录、'+r.edges+' 条连接。已有记录继续保留当时的定义。',
       r.dependent.length?'相关定义　'+r.dependent.join('、'):'',
       r.examples.length?'相关记录　'+r.examples.join('、'):'',
       r.remind?'建议整理已有定义与别名。此提醒不阻止新增。':''].filter(Boolean),
       '我已核对是否重复、归类和影响范围，确认发布');return;
    }
   }else{
    const result=await call('attach',{...body,confirmed:Boolean(preview)});if(n!==seq)return;
    if(result.checks){preview=true;review([...result.checks,'结构校验已通过。单批活动引用有批次的材料时，会核对批次。请确认实际使用情况。'],'我已核对原件，确认这条关系真实成立');return}
   }
   $('editDef').close();$('filter').value='';await reload();toast(def?'已发布新版本':'已保存');
  }catch(ex){$('error').textContent=ex.message}finally{b.disabled=false}
 };
 $('editDef').showModal();
}
$('cancel').onclick=()=>$('editDef').close();
$('new').onclick=()=>edit('add');
$('ver').onchange=()=>reload(Number($('ver').value));
$('filter').oninput=paint;
$('export').onclick=async()=>{
 const v=data.v,d=await call('graph',{v});
 const a=make('a');a.download='团队知识库-本体-v'+v+'.jsonld';
 a.href=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/ld+json'}));a.click();
 setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
reload();
function choices(){
 const need=['alias','reuse'].includes($('choice').value);$('which').hidden=!need;
 $('target').replaceChildren(new Option('请选择，不确定时可留待核对',''),...defs($('suggestGroup').value).map(([k,t])=>new Option(t,k)));
 $('target').required=need;
}
async function pending(){
 const {items}=await call('proposals');
 $('proposals').replaceChildren(make('p','待审 '+items.length+' 项'));
 for(const item of items){
  const g=item.groupname;
  const box=group('box',make('h3',item.label+'　·　'+titles[g]+'　·　'+$('choice').querySelector('[value='+item.choice+']').textContent),
  make('p',item.reason),make('small',item.source+'　·　提交时本体 v'+item.v),
  make('p','当前近名　'+(item.near.map(c=>c.label).join('、')||'无明显匹配')));
  const sel=options([['','不选已有定义'],...defs(g)],'sel'+item.id);sel.value=item.target;
  const btn=(title,fn)=>button(title,async()=>{try{$('status').textContent='';await fn()}catch(e){$('status').textContent=e.message}});
  const use=async a=>{
   if(a==='alias'&&!sel.value)throw new Error('请先选择要补别名的定义。');
   tab=g;paint();$('queueView').close();await edit(a,a==='alias'?sel.value:'',item);
  };
  const close=async useExisting=>{
   if(useExisting&&!sel.value)throw new Error('请先选择要采用的定义。');
   if(!confirm(useExisting?'已核对语义，登记为可用已有定义？':'不采纳本条提案？'))return;
   await call('resolve',{id:item.id,expected:data.v,target:useExisting?sel.value:''});await pending();
  };
  box.append(group('row',sel,btn('采用已有',()=>close(true)),btn('补别名',()=>use('alias')),btn('新增定义',()=>use('add')),btn('不采纳',()=>close(false))));
  $('proposals').append(box);
 }
}
$('queue').onclick=async()=>{
 const {hits}=await api('sources',{});
 $('propose').reset();$('status').textContent='';
 $('suggestGroup').value=tab==='relations'?'relations':'concepts';
 $('origin').replaceChildren(...hits.map(r=>new Option(r.code+' · '+r.path.split('/').pop(),r.code)));
 choices();await pending();$('queueView').showModal();
};
$('hideQueue').onclick=()=>$('queueView').close();
$('choice').onchange=choices;$('suggestGroup').onchange=choices;
$('propose').onsubmit=async e=>{
 e.preventDefault();
 try{
  const result=await call('propose',{label:$('term').value,group:$('suggestGroup').value,source:$('origin').value,
    reason:$('why').value,choice:$('choice').value,target:$('target').value});
  $('status').textContent=result.duplicate?'已有相同提案，未重复登记。':'已提交。正式本体没有变化。';
  $('term').value='';$('why').value='';await pending();
 }catch(err){$('status').textContent=err.message}
};

$('hideRules').onclick=()=>$('ruleView').close();
$('infer').onclick=async()=>{
 const view=$('facts');view.replaceChildren(make('p','正在核对已登记的记录……'));
 $('ruleView').showModal();
 try{
  const r=await call('reason',{v:data.v});
  view.replaceChildren(make('p','本体 v'+r.version+'　·　'+r.nodes+' 条记录　·　'+r.edges+' 条连接通过结构检查　·　'+r.facts.length+' 条推断','tint'));
  if(!r.facts.length){view.append(make('p','当前没有可展示的新推断。登记带有适用条件的方法后，可追查它来自哪次复核。'));return}
  const table=make('table'),tr=make('tr');
  for(const t of ['起点','推断关系','终点'])tr.append(make('th',t));
  table.append(tr);
  for(const cells of r.facts){const row=make('tr');for(const text of cells)row.append(make('td',text));table.append(row)}
  view.append(table);
 }catch(e){view.replaceChildren(make('p',e.message,'tint'))}
};
