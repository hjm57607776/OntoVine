'use strict';
let seq=0, query=0, selected='', pinned='';
const title=r=>r.path.split('/').pop();
const identity=r=>r.code+' · v'+r.version;
const reference=r=>identity(r)+'　'+r.path+'　SHA-256 '+r.sha256;
const names={member:'完整成员',newcomer:'新成员及以上',visitor:'公开依据'};
function clearStatus(){
 seq++;msg('');selected='';pinned='';
 for(const node of document.querySelectorAll('.card'))node.setAttribute('aria-pressed','false');
 $('panel').replaceChildren(make('div','正在核对原件…','blank'));
 return seq;
}
function fail(err){
 if($('preview').open)$('preview').close();
 $('view').replaceChildren();
 $('panel').replaceChildren(group('stop',make('h3','当前材料不足，已停止'),make('p',err.message)));
}
async function copyChecked(check){
 const id=seq;
 try{
  const text=await check();
  if(id!==seq)return;
  try{await navigator.clipboard.writeText(text);toast('已复制，可粘贴到复核记录中')}
  catch{prompt('复制记录',text)}
 }catch(err){if(id===seq)fail(err)}
}
async function list(){
 const ticket=++query;
 const d=await api('sources',{q:$('q').value.trim()});
 if(ticket!==query)return;
 $('role').textContent=(projectId?projectId+' / '+projectUser:'本机演练')+'　·　'+d.label;
 $('calculationDesk').hidden=d.role!=='member';
 if(projectId)$('sampleCompute').hidden=true;
 $('chatHome').hidden=$('back').hidden=$('archive').hidden=d.role!=='member';
 $('openMemory').hidden=d.role==='visitor';
 if(!$('batch').options.length){
  for(const batch of d.batches)$('batch').add(new Option(batch+' 批工况和时序',batch));
  $('batch').add(new Option('只给文献 P1','P1'));
 }
 $('count').textContent=d.hits.length+' 份';
 $('sources').replaceChildren(...d.hits.map(r=>{
  const b=button('',()=>openOriginal(r),'card');b.dataset.source=r.code;
  b.setAttribute('aria-pressed',String(r.code===selected));
  b.append(group('row',make('span',identity(r),'tag'),make('span','','push'),make('small',names[r.permission])),make('strong',title(r)));
  return b;
 }));
 if(!d.hits.length)$('sources').append(make('div','未找到可查原件。','blank'));
 return d.hits;
}
function show(doc, target, marks=[]){
 const r=doc.source;
 const clip=button('复制出处',()=>copyChecked(async()=>{
  const fresh=await api('original',{code:r.code,version:r.version});
  return reference(fresh.source)+(marks.length?'　第 '+(marks.length>1?marks[0]+'–'+marks.at(-1):marks[0])+' 行':'');
 }));
 const head=group('row bar',make('span',identity(r),'tag'),make('h2',title(r)),make('span','','push'),clip);
 const text=make('div','','text'+(/\.csv$/i.test(r.path)?' series':''));
 const marked=new Set(marks);
 let anchor;
 for(const [i,content] of doc.lines.entries()){
  const mark=marked.has(i+1);
  const row=group('line'+(mark?' mark':''),make('span',String(i+1)),make('p',content));
  if(mark&&!anchor)anchor=row;
  text.append(row);
 }
 target.replaceChildren(head,group('data',make('p',r.path,'detail'),make('div','SHA-256　'+r.sha256,'hash'),text));
 if(anchor)requestAnimationFrame(()=>{text.scrollTop=anchor.offsetTop-text.firstElementChild.offsetTop-text.clientHeight/3});
}
async function openOriginal(r,lines=[]){
 const id=clearStatus();selected=r.code;
 for(const el of document.querySelectorAll('.card'))el.setAttribute('aria-pressed',String(el.dataset.source===r.code));
 try{
  const doc=await api('original',{code:r.code,version:r.version});
  if(lines.at(-1)>doc.lines.length)throw new Error('引用行号超出原件范围，请核对出处。');
  if(id===seq)show(doc,$('panel'),lines);
 }catch(err){if(id===seq)fail(err)}
}
function cite(source,lines,label,cls=''){
 return button(label,async()=>{
  const id=++seq;
  try{
   const doc=await api('original',{code:source.code,version:source.version});
   if(seq!==id)return;
   $('preview').showModal();show(doc,$('view'),lines);
  }catch(err){if(seq===id)fail(err)}
 },cls);
}
function steps(d){
 return [
  ['01　从入口峰值换成平均速度','工况给出二维抛物线入口。U平均 = 2 × '+d.umax+' / 3 = '+d.speed+' m/s。仅适用于这里的入口剖面。'],
  ['02　用直径和运动黏度算 Re','D = '+d.diameter+' m，ν = '+d.nu+' m²/s。Re = U平均 × D / ν = '+d.speed+' × '+d.diameter+' / '+d.nu+' = '+d.re+'。'],
  ['03　数完整周期，求频率','窗口 '+d.start+'–'+d.end+' s 内有 '+d.peaks.length+' 个峰，相邻峰之间才算一个周期。f = '+d.periods+' / '+d.duration+' = '+d.frequency.toFixed(6)+' Hz。'],
  ['04　用本批频率计算 St','St = f × D / U平均 = ('+d.periods+' / '+d.duration+') × '+d.diameter+' / '+d.speed+' ≈ '+d.st.toFixed(4)+'。Re 和 St 都没有单位。']
 ];
}
const interval=d=>'按时间列每 '+d.step+' s 取一个样本。求解积分步长 '+d.integration+' s 只用于核对设置。';
const caveat='只适用于约定的稳定单周期教学信号。窗口两端也要和相邻点比较。结果不能证明数值收敛或真实流场机理。';
function receipt(d){
 const lines=d.peaks.map(x=>x.line);
 return [d.batch+' 批教学复算记录 · 合成数据',...steps(d).map(s=>s.join('　')),interval(d),
  '各峰时间（s）与 CSV 行号　'+d.peaks.map(x=>x.time+' → '+x.line).join('，'),
  caveat, ...d.sources.map((r,i)=>reference(r)+'　第 '+['8–10','3–7','1、'+lines[0]+'–'+lines.at(-1)+'（首尾另核前后相邻行）'][i]+' 行')].join('\n');
}
function render(d){
 const [p,c,s]=d.sources;
 const copy=button('复制复算记录',()=>copyChecked(async()=>receipt(await api('compute',{batch:d.batch}))));
 const head=group('row bar',make('h2',d.batch+' 批复算结果'),make('span','合成记录','badge'),make('span','','push'),copy);
 const stats=group('stats',...[['入口平均速度',d.speed+' m/s'],['雷诺数 Re',d.re],['频率 f',d.frequency.toFixed(4)+' Hz'],['斯特劳哈尔数 St',d.st.toFixed(4)]].map(([k,v])=>group('',make('small',k),make('strong',String(v)))));
 const refs=[
  [cite(p,[8,9],identity(p)+' · 第 8–9 行'),cite(c,[4],identity(c)+' · 第 4 行')],
  [cite(p,[10],identity(p)+' · 第 10 行'),cite(c,[3],identity(c)+' · 第 3 行')],
  [cite(c,[5,6],identity(c)+' · 第 5–6 行'),cite(s,[1],identity(s)+' · 表头')],
  [cite(p,[10],identity(p)+' · 第 10 行'),cite(c,[7],identity(c)+' · 第 7 行')]
 ];
 const parts=steps(d).map(([k,v],i)=>{
  const part=group('step',make('h3',k),make('p',v),group('refs',...refs[i]));
  if(i===2)part.append(make('div',interval(d)+' 点击峰值时间查看相邻行。','note'),
   group('refs',...d.peaks.map(x=>cite(s,[x.line],x.time+' s · '+x.line+' 行','peak'))));
  return part;
 });
 $('panel').replaceChildren(head,group('results',stats,...parts,make('p',caveat,'note')));
}
$('run').onclick=async()=>{
 const id=clearStatus();pinned=$('batch').value;
 try{
  const d=await api('compute',{batch:pinned});
  if(id===seq)render(d);
 }catch(err){if(id===seq)fail(err)}
};
$('batch').onchange=()=>{
 if(pinned){
  clearStatus();$('panel').replaceChildren(make('div','材料已切换，点击“开始复算”查看本次结果。','blank'));
 }
};
$('lookup').onsubmit=async e=>{
 e.preventDefault();const items=await list();
 if(items?.length===1)openOriginal(items[0]);
};
$('q').oninput=()=>list();
$('dismiss').onclick=()=>$('preview').close();
$('preview').onclose=()=>$('view').replaceChildren();
$('archive').onclick=()=>{$('upload').reset();$('error').textContent='';$('saving').showModal()};
$('cancel').onclick=()=>$('saving').close();
$('upload').onsubmit=async e=>{
 e.preventDefault();const b=e.submitter;const file=$('file').files[0];b.disabled=true;
 try{
  if(!file?.size||file.size>262144)throw new Error('请选择 256 KB 以内的非空文件。');
  const bytes=new Uint8Array(await file.arrayBuffer());
  let binary='';
  for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
  const result=await api('archive',{name:file.name,payload:btoa(binary)});
  $('saving').close();$('q').value='';await list();await openOriginal(result.source);
  toast(result.duplicate?'已存在相同内容，直接打开原件':'已保存至项目原件目录');
 }catch(err){$('error').textContent=err.message}finally{b.disabled=false}
};
async function init(){
 const items=await list();if(!items)return;
 const [wanted,version,range]=location.hash.slice(1).split(':');
 const doc=wanted&&wanted!=='check'?items.find(r=>r.code===wanted&&(!version||r.version===Number(version))):items[0];
 const lines=[];
 if(range&&/^[1-9]\d{0,5}(?:-[1-9]\d{0,5})?$/.test(range)){
  const [first,end]=range.split('-').map(Number);
  if(first>(end||first))return fail(new Error('请核对引用行号。'));
  for(let n=first;n<=(end||first);n++)lines.push(n);
 }
 if(doc)await openOriginal(doc,lines);
 else if(!wanted&&!items.length)$('panel').replaceChildren(make('p','本项目尚无原件。完整成员可先保存基准定义、工况卡和时序文件。','blank'));
 else fail(new Error('未找到可访问的原件。'));
}
init();
