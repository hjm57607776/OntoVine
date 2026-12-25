'use strict';
let activeTask=null,busy=false,optionsRev=0;
const controls=['profile','timing','speed','periods','taskName'];
function statusText(note,warning=false){
 $('taskStatus').textContent=note;$('taskStatus').classList.toggle('alert',warning);
}
function resetWork(){
 activeTask=null;
 for(const k of controls)$(k).value=['profile','timing'].includes(k)?'known':'';
 $('finishTask').disabled=true;$('adviceList').replaceChildren();
 statusText('新核对。点击核对时自动保存进度，也可单独保存。拟用数值仅是草稿。');
}
$('batch').addEventListener('change',resetWork);
$('freshTask').onclick=()=>{resetWork();$('tasks').value=''};
for(const k of controls)$(k).addEventListener('input',()=>{
 $('adviceList').replaceChildren();statusText('本次更改尚未保存。');
});
function renderHints(items){
 if(!items.length)$('adviceList').append(make('p','本次没有可用的团队提示。仍可使用原件独立复算。','hint'));
 for(const r of items){
  const box=group('box',make('h3',r.title||'待复核提示'),make('p',r.note));
  if(r.id){
   const feedback=group('row',make('small','反馈仅用于评测'));
   for(const outcome of ['避免误用','没有帮助','条件不符'])feedback.append(button(outcome,async()=>{
     await api('team/feedback',{id:r.id,rev:r.rev,outcome});feedback.replaceChildren(make('small','已记录　'+outcome));
   }));
   box.append(feedback);
  }
  $('adviceList').append(box);
 }
}
async function refreshTasks(){
 const rev=++optionsRev,desired=activeTask?.id||$('tasks').value;
 const d=await api('team/tasks',{});
 if(rev!==optionsRev)return;
 $('tasks').replaceChildren(new Option('选择已保存的核对（'+d.tasks.length+'）',''));
 for(const t of d.tasks){
  const opt=new Option(t.batch+' · '+t.name+' · '+new Date(t.stamp).toLocaleString()+' · '+t.id.slice(-5),t.id);
  opt.dataset.rev=t.rev;$('tasks').add(opt);
 }
 if(d.tasks.some(t=>t.id===desired))$('tasks').value=desired;
}
function showState(task,resumed){
 if(task.batch!==$('batch').value){
  $('batch').value=task.batch;
  if(!$('batch').value)throw new Error('批次当前不可用，请刷新。');
  $('batch').dispatchEvent(new Event('change'));
 }
 activeTask=task;
 for(const k of controls)$(k).value=task[k==='taskName'?'name':k];
 const changed=task.reset.map(x=>x==='profile'?'入口条件':'时间依据');
 const hint=changed.length?'原件已变化或无法核实，'+changed.join('、')+'已重置为待核。':'';
 statusText((resumed?'已恢复':'已保存')+'「'+task.name+'」 · 第 '+task.rev+' 次保存。'+hint+
  (resumed?'请点击“核对我的判断”，按当前权限和方法版本重新核对。':''),changed.length>0);
}
async function operate(fn){
 if(busy)return;
 busy=true;$('adviceList').replaceChildren();
 const ids=['batch','tasks','continueTask','freshTask','saveTask','finishTask','checkMethod',...controls];
 for(const k of ids)$(k).disabled=true;
 try{await fn()}catch(ex){statusText(ex.message,true)}
 finally{
  try{await refreshTasks()}catch(ex){statusText(ex.message,true)}
  for(const k of ids)$(k).disabled=false;
  $('finishTask').disabled=!activeTask;busy=false;
 }
}
const save=evaluate=>operate(async()=>{
 const params=Object.fromEntries(['batch','profile','timing','speed','periods'].map(k=>[k,$(k).value]));
 if(params.batch==='P1'||!params.batch)throw new Error('请先选定一个有工况和时序的批次。');
 if(activeTask)Object.assign(params,{id:activeTask.id,expected:activeTask.rev,sourceKey:activeTask.sourceKey});
 const result=await api('team/saveTask',{...params,name:$('taskName').value.trim(),evaluate});
 showState(result.task,false);
 if(evaluate)renderHints(result.items);
});
$('checkMethod').onclick=()=>save(true);
$('saveTask').onclick=()=>save(false);
$('continueTask').onclick=()=>operate(async()=>{
 const selected=$('tasks').selectedOptions[0];
 if(!selected?.value)throw new Error('请先选择已保存的核对。');
 const task=await api('team/resume',{id:selected.value,expected:Number(selected.dataset.rev)});
 showState(task,true);
});
$('finishTask').onclick=()=>{
 if(activeTask&&confirm('清除「'+activeTask.name+'」的进度？这不会删除团队案例、方法或项目原件。'))operate(async()=>{
  await api('team/forgetTask',{id:activeTask.id,expected:activeTask.rev});resetWork();
 });
};
async function setupAdvice(){
 const d=await api('sources',{});
 if(d.role==='visitor')return;
 resetWork();await refreshTasks();
 $('advice').hidden=false;
 if(location.hash==='#check')$('advice').open=true;
}
setupAdvice();
