'use strict';
let area='main',ticket=0,detail=0,editing=null;
const names={main:'知识库',pending:'待复核',off:'已停用'};
const panel=state=>state==='已停用'?'off':state==='待复核'?'pending':'main';
const fields={kind:'type',title:'name',topic:'subject',tags:'tags',rule:'rule',scope:'scope',limits:'limits',source:'source'};
const card=h=>{
 const b=button('',()=>openDoc(h.code),'card');b.dataset.code=h.code;
 b.append(group('row',make('span',h.kind,'tag'),make('small',h.topic),make('span','','push'),make('small',h.code+' · v'+h.version)),
 make('strong',h.title),...(h.match?[make('small',h.match,'retrievalTag')]:[]),make('div',h.rule,'summary'));return b;
};
function explainResults(q,topic,records){
 const box=$('questionScope');box.replaceChildren();box.hidden=true;
 if(!q||area!=='main'||records.every(r=>r.match==='编号'))return;
 const subjects=[...new Set(records.map(r=>r.topic).filter(Boolean))];
 box.hidden=false;
 box.append(make('strong','相关资料 · 尚未核实能否回答'),make('span','请核对所问对象、条件和原文依据。仅提到同一个词，不能据此给出数值或结论。'));
 const choose=(s)=>{const sel=$('topic');if(s&&![...sel.options].some(o=>o.value===s))sel.add(new Option(s,s));sel.value=s;search()};
 if(!topic&&subjects.length>1){
  const options=group('row',make('span','涉及多个课题，可以缩小范围'));
  for(const subject of subjects)options.append(button(subject,()=>choose(subject)));
  box.append(options);
 }else if(topic)box.append(button('恢复全部课题',()=>choose('')));
}
async function search(code=''){
 const id=++ticket;detail++;msg('');
 const q=$('q').value.trim(),topic0=$('topic').value,kind=$('kind').value,mode=$('strategy').value;
 $('questionScope').hidden=true;
 $('strategy').disabled=area!=='main';
 $('coverage').textContent=q?'正在核对可见范围…':'';
 $('memoryMatch').hidden=true;
 const [cards,pages,methods,memory]=await Promise.allSettled([api('search',{area,q,kind,topic:topic0,mode}),
   area==='main'&&q&&!kind?api('pages',{q,topic:topic0,mode}):null,
   refreshMatches(area,q,kind,topic0,mode),
   area==='main'&&q&&!kind&&!topic0?api('memory/ask',{question:q,mode,space:'team'}):null]);
 if(id!==ticket)return;
 const failures=[cards,pages,methods,memory].flatMap((r,i)=>r.status==='rejected'?[['知识卡','专题','方法','已核记忆'][i]+'未完成　'+r.reason.message]:[]);
 const data=cards.value||{catalog:[],hits:[]};
 showPages(pages.value);
 if(memory.value?.used_ids.length){
  const link=make('a','查看逐条依据与反馈 →','jump');
  link.href='/memory#team='+encodeURIComponent(q);
  $('memoryMatch').replaceChildren(group('row',make('b','团队已核记忆'),make('span','','push'),link),make('div',memory.value.answer,'memoryText'));
  $('memoryMatch').hidden=false;
 }
 const status=[data.notice,pages.value?.notice,methods.value?.notice,...failures].filter(Boolean);
 if(status.length)msg([...new Set(status)].join('　'));
 $('coverage').textContent=area!=='main'?'管理视图 · 仅关键词':q?[memory.value?'已核记忆 '+memory.value.used_ids.length:'',pages.value?'专题 '+pages.value.hits.length:'',cards.value?'条目 '+data.hits.length:'',methods.value?'方法 '+methods.value.hits.length:''].filter(Boolean).join('　'):'输入问题可同时查专题和单条记忆';
 if(id!==ticket)return;
 const {catalog,hits}=data;

 for(const btn of document.querySelectorAll('[data-area]')){
  const key=btn.dataset.area;btn.setAttribute('aria-pressed',String(key===area));
  btn.textContent=names[key]+'　'+catalog.filter(r=>panel(r.state)===key).length;
 }
 const topic=$('topic').value;
 $('topic').replaceChildren(new Option('全部课题',''));
 const records=[...hits,...(pages.value?.hits||[]),...(methods.value?.hits||[])];
 for(const s of new Set([...catalog.map(r=>r.topic),...records.map(r=>r.topic),topic].filter(Boolean))) $('topic').add(new Option(s,s));
 explainResults(q,topic,records);
 $('topic').value=topic;
 $('count').textContent=hits.length+' 条'+($('q').value?'结果':'记录');
 $('mode').textContent=$('q').value?'按相关性排列':names[area];
 $('items').replaceChildren(...hits.map(card));
 if(!hits.length){
  if(failures.length){$('items').append(make('div','部分查找未完成，暂不能断定没有资料。','blank'));$('right').replaceChildren();return}
  if(memory.value?.used_ids.length&&!pages.value?.hits.length&&$('matches').hidden){$('items').append(make('div','已在上方列出团队已核记忆。','blank'));$('right').replaceChildren();return}
  if(pages.value?.hits.length&&$('matches').hidden){$('items').append(make('div','命中了上方专题，未直接命中单条记录。','blank'));$('right').replaceChildren();return}
  if(id!==ticket)return;
  if(!$('matches').hidden){
   $('items').append(make('div','本次查询匹配到上方的团队经验。','blank'));
   $('right').replaceChildren(make('div','已展开第一条经验，可核对适用条件、改判理由和依据。','blank'));
   const first=$('matches').querySelector('details');if(first)first.open=true;
   return;
  }
  const txt=area==='main'?'现有范围内没有找到可用依据。可以补充对象、工况或课题再查。':'这个范围内没有匹配的记录。';
  $('items').append(make('div',txt,'blank'));
  $('right').replaceChildren(make('div','没有可显示的条目。','blank'));return;
 }
 await openDoc(hits.some(h=>h.code===code)?code:hits[0].code);
}
function block(title,text,cls=''){return group('block '+cls,make('h3',title),make('p',text))}
async function openDoc(code,version=null){
 const id=++detail;
 for(const b of document.querySelectorAll('.card'))b.setAttribute('aria-pressed',String(b.dataset.code===code));
 const r=await api('read',{code,version});if(id!==detail)return;
 const history=r.latest!==r.version;
 const versions=make('select');versions.setAttribute('aria-label','条目版本');
 for(let i=r.latest;i>0;i--)versions.add(new Option('v'+i+(i===r.latest?' · 最新':' · 历史'),i));
 versions.value=r.version;versions.onchange=()=>openDoc(r.code,Number(versions.value));
 const ref=r.code+' · v'+r.version+'　'+r.title+'　｜　'+r.source;
 const copy=button('复制出处',async()=>{try{await navigator.clipboard.writeText(ref);toast('已复制出处和版本')}catch{prompt('复制出处',ref)}});
 const head=group('row',make('span',r.code+'　/　'+r.topic,'kicker'),make('span','','push'),versions,copy);
 const info=group('row meta',make('span',history?'历史版本　·　当时为'+r.state:r.state,'badge'),make('span',r.kind),make('span',new Date(r.saved).toLocaleDateString()+' 保存'));
 const body=group('reader',block(r.kind==='知识'?'核心知识':'经验做法',r.rule,'mainrule'),group('two',block('何时适用',r.scope),block('例外和限制',r.limits)),block('出处与位置',r.source,'source'),make('div','检索词　'+r.tags,'keywords'));
 const pointers=[['文献卡 P1','P1'],['文献卡 P2','P2'],['A 工况卡','A'],['研究记录 T1','T1']];
 const refs=new Set();
 for(const [name,id] of pointers)if(r.source.includes(name))refs.add(id);
 for(const [,code,ver,lines] of r.source.matchAll(/【([A-Za-z0-9-]+) v([0-9]+)(?: 第([0-9]+(?:-[0-9]+)?)行)?】/g)){
  refs.add(code+':'+ver+(lines?':'+lines:''));
 }
 for(const ref of refs){
  const [key,ver,lines]=ref.split(':');
  const link=make('a','查看 '+key+' 原件'+(lines?' · 第 '+lines+' 行':''),'jump');
  link.href='/evidence#'+ref;body.querySelector('.source').append(link);
 }
 const actions=group('row actions');
 if(!history){
  actions.append(button('修订条目',()=>edit(r)));
  if(r.state!=='已停用')actions.append(button('停用',()=>review(r,'停用')));
  if(r.state==='待复核')actions.append(make('span','','push'),button('确认收录',()=>review(r,'确认'),'primary'));
 }else actions.append(button('回到最新版',()=>openDoc(code)));
 $('right').replaceChildren(group('dochead',head,make('h2',r.title),info),body,actions);
}
function reset(){$('q').value='';$('topic').value='';$('kind').value=''}
async function review(r,action){
 if(!confirm(action==='确认'?'已核对出处与适用条件，确认将这一版收录到本机知识库？':'停用后将移出默认检索，历史版本仍会保留。继续吗？'))return;
 const res=await api('review',{code:r.code,expected:r.version,action});
 area=panel(res.state);reset();await search(res.code);toast('状态已更新');
}
function edit(r){
 editing=r;$('save').reset();$('error').textContent='';$('type').disabled=Boolean(r);
 $('heading').textContent=r?'修订 '+r.code:'记录知识或经验';
 if(r)for(const k in fields)$(fields[k]).value=r[k];
 $('pointer').replaceChildren(new Option('选取原件（可选）',''));
 $('editor').showModal();
 api('sources',{}).then(d=>{
  if(!$('editor').open)return;
  $('pointer').replaceChildren(new Option('选取原件（可选）',''));
  for(const s of d.hits){
   const name=s.path.split('/').pop();
   $('pointer').add(new Option(s.code+' · '+name,s.code+' v'+s.version));
  }
 }).catch(()=>{$('error').textContent='暂时无法列出原件，可手填出处。'});
}
$('insert').onclick=()=>{
 const ref=$('pointer').value,lines=$('range').value.trim().replace(/[–—至]/g,'-');
 if(!ref||lines&&!/^[1-9]\d*(?:-[1-9]\d*)?$/.test(lines)){
  $('error').textContent='请先选择原件。行号可留空，或填写 8、8-10 这样的行号。';return;
 }
 const val=[$('source').value.trim(),'【'+ref+(lines?' 第'+lines+'行':'')+'】'].filter(Boolean).join(' ');
 if(val.length>300){$('error').textContent='出处与位置最长 300 字。';return}
 $('source').value=val;$('range').value='';$('error').textContent='';
};
$('save').onsubmit=async e=>{
 e.preventDefault();const b=e.submitter;b.disabled=true;
 try{
  const data={};for(const k in fields)data[k]=$(fields[k]).value.trim();
  const res=await api('save',{data,code:editing?.code||'',expected:editing?.version||0});
  $('editor').close();area=panel(res.state);reset();await search(res.code);
  toast(res.duplicate?'内容已存在，未重复保存':'已保存至待复核');
 }catch(err){$('error').textContent=err.message}finally{b.disabled=false}
};
$('find').onsubmit=e=>{e.preventDefault();search()};
for(const k of ['topic','kind','strategy'])$(k).onchange=()=>search();
$('clear').onclick=()=>{reset();search()};
for(const b of document.querySelectorAll('[data-area]'))b.onclick=()=>{area=b.dataset.area;search()};
$('help').onclick=()=>$('info').showModal();
for(const b of document.querySelectorAll('.close'))b.onclick=()=>b.closest('dialog').close();
$('add').onclick=()=>edit(null);
search();
