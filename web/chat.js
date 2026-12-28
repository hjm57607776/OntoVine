'use strict';
// All chat data is inserted as text. Only these local path strings define icons.
const paths={
 panel:'M4 4h16v16H4z M10 4v16',
 plus:'M12 5v14M5 12h14',close:'M6 6l12 12M6 18 18 6',
 search:'M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0M16 16l6 6',
 star:'M12 2l3 6.3 7 1-5 5 1.2 7-6.2-3.4-6.2 3.4 1.2-7-5-5 7-1z',
 graph:'M12 8a3 3 0 1 1 0-6 3 3 0 1 1 0 6M5 21a3 3 0 1 1 0-6 3 3 0 1 1 0 6M19 21a3 3 0 1 1 0-6 3 3 0 1 1 0 6M10 8l-4 7m8-7 4 7M9 18h6',
 book:'M12 6Q8 3 2 5v14q5-2 10 1 5-3 10-1V5q-6-2-10 1v14',
 cards:'M3 7h14v14H3zM7 3h14v14 M7 12h6M7 16h4',
 files:'M5 2h9l5 5v15H5zM14 2v6h5M9 12h6M9 16h5',
 folder:'M2 5h7l2 3h11v12H2zM2 11h20',
 calc:'M5 2h14v20H5zM8 6h8v3H8zM9 13h.3m5.7 0h.3M9 17h.3m5.7 0h.3',
 inbox:'M2 13l4-9h12l4 9v7H2zM2 13h6l2 3h4l2-3h6',
 edit:'M16 4l4 4m-12 12-5 1 1-5L17 3q1-1 2 0l2 2q1 1 0 2z',
 bell:'M4 17c4-3 0-12 8-13 8 1 4 10 8 13zM10 20q2 3 4 0M12 2v2',
 settings:'M4 7h7m5 0h4M4 17h4m5 0h7M16 7a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0M13 17a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0',
 clip:'M20 11 11 20a6 6 0 0 1-8-8l9-9c4-4 10 2 6 6l-9 9c-2 2-5-1-3-3l8-8',
 spark:'M10 3q1 8 9 9-8 1-9 9-1-8-9-9 8-1 9-9zM19 2v6M16 5h6',
 send:'M12 20V4M5 11l7-7 7 7',more:'M5 12h.5m6 0h.5m6 0h.5'
};
function icon(name){
 const ns='http://www.w3.org/2000/svg',s=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path');
 for(const [k,v] of Object.entries({class:'symbol '+name,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':name==='more'?3:1.7,'stroke-linejoin':'round','stroke-linecap':'round','aria-hidden':true}))s.setAttribute(k,v);
 p.setAttribute('d',paths[name]);s.append(p);return s;
}
for(const el of document.querySelectorAll('[data-icon]')){
 if(!el.title)el.title=el.getAttribute('aria-label')||el.textContent.trim();
 el.prepend(icon(el.dataset.icon));
}
const chat=(name,data={})=>api('chat/'+name,data);
const fmt=t=>new Date(t).toLocaleString('zh-CN',{hour12:false,month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
const link=(text,href)=>{const a=make('a',text);a.href=href;return a};
const counter=(id,n)=>{$(id).hidden=!n;$(id).textContent=n>99?'99+':String(n)};
const pressed=(id,yes)=>$(id).setAttribute('aria-pressed',String(yes));
const notice=t=>make('p',t,'notice');
const drawer=$('drawer'),panel=$('panel'),q=$('question'),config=$('config');
const mobile=matchMedia('(max-width:780px)');
let session='',active=null,filter=false,sending=false,uploading=false,mode=false,searchTimer,seq=0,view=0,drawerId=0,offset=0;
let picks=[],alerts=[],selected=[],polling=false;
function error(e){
 const text=e.message||'操作未完成，请重试。';
 if(drawer.open)$('panelError').textContent=text;
 else if(config.open)$('configError').textContent=text;
 else msg(text);
}
function act(fn){
 return async(...args)=>{try{msg('');$('panelError').textContent=$('configError').textContent='';await fn(...args)}catch(e){error(e)}};
}
function action(label,fn,cls=''){return button(label,act(fn),cls)}
function rail(open){
 document.body.classList.toggle('open',open&&mobile.matches);
 document.body.classList.toggle('compact',!open&&!mobile.matches);
 $('shade').hidden=!(open&&mobile.matches);
}
mobile.addEventListener('change',()=>rail(!mobile.matches));
$('hideRail').onclick=$('shade').onclick=()=>rail(false);
$('showRail').onclick=()=>rail(true);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&mobile.matches)rail(false)});
function show(title){
 if(mobile.matches)rail(false);
 $('drawerTitle').textContent=title;$('panelError').textContent='';
 panel.replaceChildren();if(!drawer.open)drawer.showModal();drawer.scrollTop=0;
 return ++drawerId;
}
$('closeDrawer').onclick=()=>drawer.close();
drawer.onclose=()=>{drawerId++;panel.replaceChildren()};
$('closeConfig').onclick=()=>config.close();
config.onclose=()=>{$('secret').value=''};
$('userName').textContent=projectId?projectUser:'本机成员';
$('spaceName').textContent=projectId?'项目 · '+projectId:'独立演练';
$('avatar').textContent=projectId?projectUser[0].toUpperCase():'本';
if(projectId){
 $('example').querySelector('small').textContent='查询团队核准过的试验条件';
 $('intro').textContent='在 '+projectId+' 中查经验、读文件，或记下刚验证的做法。';
}
function markCurrent(row){
 active=row;session=row?.session||'';
 $('current').textContent=row?.title||'新对话';
 $('rename').hidden=$('star').hidden=!session;
 pressed('star',!!row?.starred);
 $('star').title=row?.starred?'取消收藏':'收藏当前对话';
 $('star').setAttribute('aria-label',$('star').title);
 $('conversation').classList.toggle('welcome',!row);
 document.title=(row?.title||'对话')+' · 知藤';
 for(const e of $('sessions').children)e.classList.toggle('chosen',!!session&&e.dataset.id===session);
}
async function setStar(row){
 const updated=await chat('star',{session:row.session,starred:!row.starred});
 if(session===row.session)markCurrent({...active,starred:updated.starred});
 await refreshList();if(drawer.open)drawer.close();
}
function editTitle(row){
 show('管理对话');
 const title=make('input');title.value=row.title;title.maxLength=80;title.required=true;title.id='newTitle';
 const label=make('label','对话名称');label.append(title);
 const form=make('form'),save=make('button','保存名称','primary');
 form.append(label,group('tools',save,action(row.starred?'取消收藏':'收藏对话',()=>setStar(row))));
 form.onsubmit=act(async e=>{
  e.preventDefault();const updated=await chat('rename',{session:row.session,title:title.value.trim()});
  if(session===row.session)markCurrent({...active,title:updated.title});
  drawer.close();await refreshList();
 });
 panel.append(form);title.select();
}
$('rename').onclick=()=>editTitle(active);
$('star').onclick=act(()=>setStar(active));
async function refreshList(){
 const id=++seq;
 const result=await chat('list',{q:$('search').value.trim(),starred:filter,offset,limit:40});
 if(id!==seq)return;
 const list=$('sessions');list.replaceChildren();
 for(const row of result.items){
  const open=action('',()=>openSession(row.session));
  open.append(make('span',row.title));open.title=row.title;
  if(row.starred)open.prepend(icon('star'));
  const more=action('',()=>editTitle(row),'icon options');
  more.append(icon('more'));more.title='管理对话';more.setAttribute('aria-label','管理对话 '+row.title);
  const entry=group('session'+(row.session===session?' chosen':''),open,more);
  entry.dataset.id=row.session;list.append(entry);
 }
 if(!result.items.length)list.append(make('small',$('search').value||filter?'没有匹配的对话':'发送第一条消息后，对话会保存在这里。','empty'));
 if(offset)list.prepend(action('上一页',async()=>{offset=Math.max(0,offset-40);await refreshList()}));
 if(offset+result.items.length<result.total)list.append(action('下一页',async()=>{offset+=40;await refreshList()}));
 counter('unread',result.unread);
}
$('starFilter').onclick=act(async()=>{filter=!filter;offset=0;pressed('starFilter',filter);await refreshList()});
$('search').oninput=()=>{seq++;offset=0;clearTimeout(searchTimer);searchTimer=setTimeout(act(refreshList),200)};
function updateMode(value){
 mode=value;pressed('mode',mode);
 $('tip').textContent=mode?'仅本轮向 '+(configuredModel?.host||configuredModel?.model||'所选模型')+' 发送问题和相关摘录，生成及复核可能多次计费。':selected.length?'本轮只查选中的文件，不会发给模型。':'默认在本地查找依据。按 Enter 发送，Shift + Enter 换行。';
}
function cleanInput(){
 selected=[];q.value='';q.dispatchEvent(new Event('input'));renderFiles();updateMode(false);
}
function newChat(){
 if(sending||uploading)return toast('请等当前操作完成。');
 ++view;markCurrent(null);cleanInput();msg('');$('thread').replaceChildren();
 history.replaceState(null,'',location.pathname);
 if(mobile.matches)rail(false);q.focus();
}
$('newChat').onclick=newChat;
async function openSession(id,focus){
 if(sending||uploading)return toast('请等当前操作完成。');
 const token=++view,d=await chat('detail',{session:id});
 if(token!==view)return;
 if(id!==session)cleanInput();
 markCurrent(d);renderTurns(d);
 if(drawer.open)drawer.close();
 if(mobile.matches)rail(false);
 history.replaceState(null,'','#chat='+encodeURIComponent(id));
 const el=focus&&[...$('thread').children].find(e=>e.dataset.id===focus);
 if(el){el.classList.add('highlight');el.scrollIntoView({block:'center'})}
 else $('feed').scrollTop=$('feed').scrollHeight;
}
function calcLink(calc){
 return link('核对聊天中的计算依据','/calculations#history='+encodeURIComponent(calc.id));
}
const typeNames={memory:'团队记忆',calculation:'已核复算',attachment:'我的文件',teaching:'教学知识卡'};
const labels={paused:'依据已暂停',stale:'原始依据已失效',review:'引用需要确认',restored:'依据已恢复'};
function renderTurns(d){
 const list=$('thread');list.replaceChildren();
 for(const t of d.turns){
  const row=group('turn',make('p',t.user,'questionText'));row.dataset.id=t.turn_id;
  const origin=t.model_status==='applied'?'模型解读 · '+t.model:t.citations.length?'查到 '+t.citations.length+' 条依据':'';
  row.append(group('byline',make('span','知藤'),make('small',[origin,fmt(t.created_at)].filter(Boolean).join('  ·  '))));
  if(!t.assistant)row.append(make('p',(labels[t.status]||'依据需复核')+'。原回答已收起，不再用于后续提问。','notice blocked'));
  else{
   const pick=picks.find(x=>x.turn_id===t.turn_id&&x.session===d.session);
   const processed=t.submission==='submitted'?'你已把这句原话提交团队审核。':t.submission==='dismissed'?'这句话已保存在本次对话，分享建议已忽略。':'';
   if(!(pick||processed)||t.answer_status!=='insufficient')row.append(answerBlock(t,d.session));
   if(processed)row.append(notice(processed));
   if(t.note)row.append(make('p',t.note,'note'));
   const sources=group('sources');
   for(const c of t.citations){
    const ref=action('['+c.number+'] '+c.title,()=>sourceView(d.session,t.turn_id,c.number));
    ref.title=typeNames[c.kind]+' · '+c.location;sources.append(ref);
   }
   if(t.citations.length)row.append(sources);
   if(pick){
    const note=notice('发现一条'+pick.kind+'，已放入你的待办。'+(projectId?'只有你能看到，分享前请先核对。':'本机演练共用一个账号，分享前请先核对。'));
    note.append(group('tools',action('查看建议',()=>reviewPick(pick),'pill')));
    row.append(note);
   }
   const tools=group('tools');
   if(!(pick||processed)||t.answer_status!=='insufficient')tools.append(action('复制回答',async()=>{
    const fresh=await findTurn(d.session,t.turn_id);if(!fresh.assistant)throw Error('依据已变化，无法复制。');
    await navigator.clipboard.writeText(fresh.assistant);toast('已复制回答');
   }));
   if(t.answer_status==='insufficient'&&!pick&&!processed)tools.append(action('补充文件',()=>chooseFile()));
   row.append(tools);
  }
  if(t.calculation)row.append(calcLink(t.calculation));
  list.append(row);
 }
}
function answerBlock(turn,sid){
 const div=make('div','','answerText');
 const cite=n=>sourceView(sid,turn.turn_id,n);
 for(const [i,line] of turn.assistant.split('\n').entries()){
  if(i)div.append(document.createElement('br'));
  const visible=turn.citations.some(c=>c.kind==='calculation')?line.replace(/（记录 [RD][a-f0-9]{24}）(?=。 \[)/g,''):line;
  const refs=[...visible.matchAll(/\[(\d+)\]/g)].map(m=>Number(m[1])).filter(n=>turn.citations.some(c=>c.number===n));
  if(!refs.length){div.append(line);continue}
  for(const part of visible.split(/(\[\d+\]|[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/)){
   const n=/^\[(\d+)\]$/.exec(part);
   if(n&&refs.includes(+n[1]))div.append(action(part,()=>cite(+n[1]),'cite'));
   else if(!n&&/\d/.test(part)){
    const matches=refs.filter(num=>{
     const c=turn.citations.find(x=>x.number===num);
     return ((c.statement||'')+' '+c.quote).match(/[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g)?.includes(part);
    });
    if(matches.length===1){
     const b=action(part,()=>cite(matches[0]),'value');b.title='查看这个数的出处';div.append(b);
    }else div.append(part);
   }else div.append(part);
  }
 }
 return div;
}
async function findTurn(sid,tid){
 const d=await chat('detail',{session:sid}),t=d.turns.find(x=>x.turn_id===tid);
 if(!t)throw Error('这轮对话已不可用。');
 if(sid===session&&!t.assistant){markCurrent(d);renderTurns(d)}
 return t;
}
async function sourceView(sid,tid,n){
 const token=show('回答依据 · ['+n+']');
 const t=await findTurn(sid,tid);
 if(token!==drawerId)return;
 const c=t.citations.find(a=>a.number===n);
 if(!c)throw Error('依据已变化，暂时无法查阅。');
 panel.append(make('small',typeNames[c.kind]),make('h3',c.title));
 if(c.kind==='memory'){
  if(c.statement!==c.quote)panel.append(make('p',c.statement));
 }else panel.append(make('p',c.location),make('div',c.quote,'quotation'));
 if(c.formula)panel.append(notice('计算公式　'+c.formula));
 if(c.scope)panel.append(notice('适用条件　'+c.scope));
 for(const limit of c.limits||[])panel.append(notice('限制　'+limit));
 for(const ref of c.refs||[]){
  if(ref.quote)panel.append(make('p',[ref.code,'版本 '+ref.version,ref.location].join(' · ')),make('div',ref.quote,'quotation'));
  else if(ref.code){
   const range=ref.first?':'+ref.first+'-'+(ref.last||ref.first):'';
   panel.append(group('tools',link('核对原件 '+ref.code+' · 版本 '+ref.version+(ref.column?' · '+ref.column:''),'/evidence#'+encodeURIComponent(ref.code)+':'+ref.version+range)));
  }
 }
 if(c.kind==='calculation')panel.append(link('打开计算步骤和公式','/calculations#record='+encodeURIComponent(c.record)));
 if(c.kind==='memory')panel.append(link('在团队记忆中核对','/memory#claim='+encodeURIComponent(c.id)));
 if(c.kind==='attachment')panel.append(group('tools',action('查看文件片段',()=>previewFile(c.id,0,c.ref))));
}

function renderFiles(){
 $('attached').replaceChildren();
 for(const file of selected){
  const close=action('×',()=>{if(!sending&&!uploading){selected=selected.filter(f=>f.id!==file.id);renderFiles()}});
  close.title='本轮不引用 '+file.name;
  $('attached').append(group('fileChip',action(file.name,()=>previewFile(file.id)),close));
 }
 updateMode(mode);
}
function chooseFile(){if(!sending&&!uploading)$('file').click()}
function addFile(f){
 if(selected.some(a=>a.id===f.id))return;
 if(selected.length>=5)throw Error('一次最多选 5 份文件。');
 selected.push(f);renderFiles();
}
function busy(){
 for(const id of ['send','question','mode','attach','myFiles','file','settings','newChat','example','exampleNote','exampleFile'])$(id).disabled=sending||uploading;
 $('composer').setAttribute('aria-busy',String(sending||uploading));
 if(uploading)$('tip').textContent='正在本地提取文字…';
 else if(sending)$('tip').textContent=mode?'正在查找证据并核对模型回答…':'正在核对原始依据…';
 else updateMode(mode);
}
async function upload(files){
 if(!files.length||sending||uploading)return;
 if(files.length+selected.length>5)throw Error('一次最多选 5 份文件。');
 uploading=true;busy();
 try{
  for(const f of files){
   if(f.size>8*1024*1024)throw Error('单份文件不能超过 8 MiB。');
   const content=await new Promise((ok,fail)=>{
    const r=new FileReader();r.onload=()=>ok(r.result.split(',')[1]);
    r.onerror=()=>fail(Error('文件读取失败。'));r.readAsDataURL(f);
   });
   addFile((await chat('files/upload',{name:f.name,content})).file);
  }
 }finally{uploading=false;busy();q.focus()}
}
$('file').onchange=act(async e=>{const files=Array.from(e.target.files);e.target.value='';await upload(files)});
$('attach').onclick=$('exampleFile').onclick=chooseFile;
document.ondragover=e=>{if(e.dataTransfer.types.includes('Files'))e.preventDefault()};
document.ondrop=act(async e=>{
 if(!e.dataTransfer.types.includes('Files'))return;
 e.preventDefault();if(!drawer.open&&!config.open)await upload(Array.from(e.dataTransfer.files));
});
async function previewFile(id,offset=0,ref){
 const token=show('文件原文');
 const d=await chat('files/preview',{id,offset,ref});
 if(token!==drawerId)return;
 panel.append(make('h3',d.file.name),make('small','共 '+d.total+' 个片段'));
 for(const x of d.excerpts)panel.append(make('p',x.location),make('div',x.text,'filePart'));
 const nav=group('tools'),next=d.offset+d.excerpts.length;
 if(d.offset)nav.append(action('上一页',()=>previewFile(id,Math.max(0,d.offset-6))));
 if(next<d.total)nav.append(action('下一页',()=>previewFile(id,next)));
 nav.append(action('我的文件',filesPanel));panel.append(nav);
}
async function filesPanel(){
 const token=show('我的文件');
 const {files}=await chat('files/list');
 if(token!==drawerId)return;
 panel.append(notice('文件保存在当前账号下。每次提问都要重新选择，回答只引用选中的文件。支持文字版 PDF、DOCX、XLSX、CSV、TXT 和 Markdown，每份最多 8 MiB。'),
  action('添加文件',()=>{drawer.close();chooseFile()},'primary'));
 for(const f of files){
  const choose=action('用于本轮',()=>{addFile(f);drawer.close();q.focus()});
  const remove=action('移除',async()=>{
   if(!confirm('移除「'+f.name+'」？相关的历史回答将收起，无法再引用这些片段。'))return;
   await chat('files/remove',{id:f.id});selected=selected.filter(x=>x.id!==f.id);
   renderFiles();panel.replaceChildren();await sync();await filesPanel();
  },'danger');
  panel.append(group('panelRow',make('h3',f.name),make('small',f.count+' 个片段 · '+Math.ceil(f.size/1024)+' KiB'),
   group('tools',choose,action('预览',()=>previewFile(f.id)),remove)));
 }
}
$('myFiles').onclick=act(filesPanel);
async function refreshPicks(){
 picks=(await chat('suggestions')).items;counter('pending',picks.length);
}
function reviewPick(pick){
 show('核对准备分享的原话');
 const field=make('input');field.value=pick.topic;field.maxLength=500;field.id='topic';
 const label=make('label','它可以回答什么问题？');label.append(field);
 const consent=make('input');consent.type='checkbox';consent.id='consent';
 const check=make('label','','check');check.append(consent,'我确认这段原话可以交给团队查看和审核。');
 const submit=action('提交审核',async()=>{
  submit.disabled=true;
  try{
   await chat('share',{id:pick.id,topic:field.value.trim(),confirmed:consent.checked});
   show('已交给团队审核');
   panel.append(notice('审核通过后，其他人提问时才能引用这段经验。'),link('去查看待审核的草稿','/memory#drafts'));
   await refreshPicks();if(active){const t=active.turns.find(x=>x.turn_id===pick.turn_id);if(t)t.submission='submitted';renderTurns(active)}
  }finally{submit.disabled=!consent.checked}
 },'primary');
 submit.disabled=true;consent.onchange=()=>{submit.disabled=!consent.checked};
 panel.append(notice('仅提交下面这句话和主题。聊天中的其他内容、文件和模型回答都不会一并分享。'),
  make('div',pick.text,'quotation'),label,check,group('tools',submit,
   action('忽略建议',async()=>{await chat('dismiss',{id:pick.id});await todoPanel();if(active){const t=active.turns.find(x=>x.turn_id===pick.turn_id);if(t)t.submission='dismissed';renderTurns(active)}})));
}
async function todoPanel(){
 const token=show('待我处理');await refreshPicks();
 if(token!==drawerId)return;
 panel.append(notice('对话中明确的实测经验、方法或更正会先整理在这里。你可以忽略，也可以核对后提交审核。'),
  link('查看团队待审核的草稿','/memory#drafts'));
 if(!picks.length)panel.append(make('p','暂时没有需要确认的个人建议。'));
 for(const p of picks)panel.append(group('panelRow',make('small',p.kind+' · '+fmt(p.created_at)),make('p',p.text),
  group('tools',action('查看建议',()=>reviewPick(p),'primary'),action('回到原话',()=>openSession(p.session,p.turn_id)))));
}
$('todo').onclick=act(todoPanel);
function setAlerts(result){
 alerts=result.items;counter('unread',result.unread);
}
async function alertsPanel(){
 const token=show('纠错提醒');const result=await chat('alerts');
 if(token!==drawerId)return;
 setAlerts(result);
 panel.append(notice('引用的资料或计算状态变化时，知藤会收起受影响的回答。回到原对话，可以核对原话，或用最新依据再问一次。'));
 if(!alerts.length)panel.append(make('p','目前没有需要回看的回答。'));
 if(result.unread)panel.append(action('全部标为已读',async()=>{await chat('read',{all:true});await alertsPanel()}));
 for(const a of alerts){
  const tools=group('tools',action('查看原对话',async()=>{
   await openSession(a.session,a.turn_id);
   if(session===a.session)setAlerts(await chat('read',{id:a.id}));
  }));
  if(a.calculation)tools.append(calcLink(a.calculation));
  panel.append(group('panelRow',make('h3',(a.read?'':'● ')+(labels[a.status]||a.status)),make('p',a.title),make('small',fmt(a.created_at)),tools));
 }
}
$('alerts').onclick=act(alertsPanel);
async function sync(){
 if(polling||sending||uploading||document.hidden)return;
 polling=true;
 try{
  const changes=await chat('alerts');
  if(changes.items.some(x=>!x.read&&!alerts.some(a=>a.id===x.id)))toast('有新的纠错提醒，请点右上角的铃铛查看。');
  setAlerts(changes);
  const token=view;
  if(session){
   const d=await chat('detail',{session});
   if(token===view&&!sending&&JSON.stringify(d)!==JSON.stringify(active)){
    if(drawer.open&&panel.querySelector('.quotation,.filePart'))drawer.close();
    await refreshPicks();if(token!==view||sending)return;
    markCurrent(d);renderTurns(d);await refreshList();
   }
  }
 }finally{polling=false}
}
document.addEventListener('visibilitychange',act(sync));
setInterval(()=>sync().catch(()=>{}),30000);
async function settings(){
 $('configError').textContent='';config.showModal();
 $('connect').disabled=$('disconnect').disabled=true;
 await modelPanel();$('connect').disabled=configuredModel.connected;$('disconnect').disabled=!configuredModel.connected;
 $('modelTarget').textContent+=configuredModel.connected?' · 已连接':' · 未连接';
}
$('settings').onclick=act(settings);
$('connect').onclick=act(async()=>{
 await setModelConnection(true,$('secret').value.trim());config.close();
 toast('已连接。需要时，点亮「模型解读」后发送。');
});
$('disconnect').onclick=act(async()=>{await setModelConnection(false,'');updateMode(false);config.close();toast('已断开连接')});
$('mode').onclick=act(async()=>{
 if(mode)return updateMode(false);
 await modelPanel();
 if(!configuredModel.connected)return settings();
 if(!sending&&!uploading)updateMode(true);
});
$('example').onclick=()=>{q.value=projectId?'团队已核准的试验条件是什么？':'入口均速和峰值怎么换算？';q.dispatchEvent(new Event('input'));q.focus()};
$('exampleNote').onclick=()=>{q.value='实测发现，';q.dispatchEvent(new Event('input'));q.focus();$('tip').textContent='写清实测条件和结果。整理出的建议只给你看，分享前需要你确认。'};
q.oninput=()=>{q.style.height='auto';q.style.height=Math.min(196,q.scrollHeight)+'px';$('len').textContent=q.value.length>1100?q.value.length+'/1400':''};
q.onkeydown=e=>{
 if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){
  e.preventDefault();$('composer').requestSubmit();
 }
};
$('composer').onsubmit=act(async e=>{
 e.preventDefault();const message=q.value.trim();if(!message||sending||uploading)return;
 sending=true;++view;busy();
 const wait=group('pendingTurn',make('p',message,'questionText'),make('p',$('tip').textContent,'progress'));
 $('conversation').classList.remove('welcome');$('thread').append(wait);
 $('feed').scrollTop=$('feed').scrollHeight;
 let result;
 try{result=await chat('ask',{session,message,attachments:selected.map(f=>f.id),use_model:mode})}
 finally{wait.remove();$('conversation').classList.toggle('welcome',!active);sending=false;updateMode(false);busy();q.focus()}
 cleanInput();
 history.replaceState(null,'','#chat='+encodeURIComponent(result.session));
 await refreshPicks().catch(()=>{});
 await openSession(result.session);await refreshList();await sync();
 if(result.note?.startsWith('回答已保存'))toast(result.note);
});
async function init(){
 markCurrent(null);
 const sid=new URLSearchParams(location.hash.slice(1)).get('chat');
 await Promise.all([refreshList(),refreshPicks(),sync()]);
 if(sid&&!view)await openSession(sid);
}
act(init)();
