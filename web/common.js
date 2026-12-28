'use strict';
const $=id=>document.getElementById(id);
const sharedMode=document.querySelector('[name="shared"]')?.content==='1';
const projectId=document.querySelector('[name="project"]')?.content||'';
const projectUser=document.querySelector('[name="user"]')?.content||'local';
if(projectId){
 const identity=document.querySelector('header .live');
 if(identity)identity.textContent=projectId+' / '+projectUser;
 if($('sessionHelp'))$('sessionHelp').textContent=sharedMode
  ?'多人可同时使用本项目。刷新页面查看同事的最新修改。点击「退出登录」只会退出你的会话，不会停止服务。'
  :'本次服务只供指定账号使用。点击「退出」会停止服务，项目资料会保留。';
 if($('sample'))$('sample').hidden=true;
}
const apiKey=document.querySelector('[name="local-key"]').content;
const make=(tag,text='',cls='')=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e};
function group(cls,...parts){const e=make('div','',cls);e.append(...parts);return e}
function button(text,fn,cls=''){const b=make('button',text,cls);b.type='button';b.onclick=fn;return b}
function msg(str){$('warn').textContent=str;$('warn').hidden=!str}
let timer;
function toast(str){clearTimeout(timer);$('toast').textContent=str;$('toast').hidden=false;timer=setTimeout(()=>$('toast').hidden=true,3100)}
function endSession(expired){
 document.body.replaceChildren();
 location.replace(expired?'/login?error=expired':'/login');
}
async function recheckSession(){
 if(!sharedMode||document.hidden)return;
 try{
  const response=await fetch('/api/identity',{cache:'no-store',redirect:'error'});
  if(response.status===401||response.status===403)return endSession(true);
  if(!response.ok)return;
  const identity=await response.json();
  if(identity.token!==apiKey||identity.user!==projectUser||identity.project!==projectId)endSession(true);
 }catch{/* transient network errors leave pending input on this page */}
}
if(sharedMode){
 $('stop').textContent='退出登录';
 $('stop').title='仅退出当前会话';
 window.addEventListener('pageshow',recheckSession);
 document.addEventListener('visibilitychange',recheckSession);
 window.setInterval(recheckSession,60000);
}
async function api(route,data){
 const r=await fetch('/api/'+route,{method:'POST',headers:{'Content-Type':'application/json','X-Local-Key':apiKey},body:JSON.stringify(data)});
 if(!r.ok){
  if(sharedMode&&r.status===401)endSession(true);
  if(sharedMode&&r.status===403)await recheckSession();
  const error=await r.json().catch(()=>({}));
  throw new Error(error.error||'操作未完成，请刷新并核对权限。');
 }
 return r.json();
}
let configuredModel;
async function modelPanel(){
 const info=await api('memory/model_status',{space:'team'});
 const provider={local:'本机模型',compatible:'兼容服务',deepseek:'DeepSeek',injected:'测试接口'};
 $('modelTarget').textContent=[provider[info.provider],info.model,info.host].filter(Boolean).join(' · ');
 const field=$('secret')||$('apiSecret');
 field.hidden=!info.requires_key;field.disabled=!info.requires_key;
 if(!info.requires_key)field.value='';
 if(sharedMode)field.placeholder='仅本次登录使用的 API 密钥';
 ($('connect')||$('connectNow')).textContent=info.provider==='local'?'启用本机模型':(sharedMode?'仅本次登录启用':'仅本次运行启用');
 configuredModel=info;
 if(!$('metrics'))return;
 const {total,stages,errors}=info.metrics;
 const summary=x=>x.calls+' 次 · '+x.elapsed_ms+' ms · 失败 '+x.failures+' 次 · 重试 '+x.retries+' 次';
 const cost=total.estimated_cost==null?'费用未估算':'按已配置单价估算 '+total.estimated_cost;
 const panel=$('metrics');
 panel.replaceChildren(make('p',summary(total)),make('p','输入 '+total.prompt_tokens+' / 输出 '+total.completion_tokens+' tokens'),
   make('p',cost),make('small','仅统计本进程当前项目。收到用量记录 '+total.usage_count+' 次，有未知用量时不估算费用。'));
 for(const [name,stage] of Object.entries(stages))panel.append(make('p',name+' · '+summary(stage),'quote'));
 for(const [name,count] of Object.entries(errors))panel.append(make('p',name+' · '+count+' 次','quote'));
}
async function setModelConnection(enable,key){
 if(enable&&!configuredModel)throw Error('请先重新核对模型服务。');
 if(enable&&configuredModel.requires_key&&!key)throw Error('请先填写 API 密钥。');
 return api('connection',enable&&configuredModel.provider==='local'?{key:'',enable_local:true}:{key:enable?key:''});
}
window.addEventListener('unhandledrejection',ev=>{msg(ev.reason.message||'无法连接知识库，请重新启动');ev.preventDefault()});
$('stop').onclick=async()=>{
 if(sharedMode){
  if(confirm('退出当前账号？其他成员的工作不会中断。')){
   await api('logout',{});endSession(false);
  }
  return;
 }
 if(confirm('停止本机服务？已保存的条目会保留。')){
  await api('stop',{});document.body.replaceChildren(make('div','已停止。下次双击“启动知识库.cmd”即可打开。','blank'));
 }
};
