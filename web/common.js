'use strict';
const $=id=>document.getElementById(id);
const apiKey=document.querySelector('[name="local-key"]').content;
const make=(tag,text='',cls='')=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e};
function group(cls,...parts){const e=make('div','',cls);e.append(...parts);return e}
function button(text,fn,cls=''){const b=make('button',text,cls);b.type='button';b.onclick=fn;return b}
function msg(str){$('warn').textContent=str;$('warn').hidden=!str}
let timer;
function toast(str){clearTimeout(timer);$('toast').textContent=str;$('toast').hidden=false;timer=setTimeout(()=>$('toast').hidden=true,3100)}
async function api(route,data){
 const r=await fetch('/api/'+route,{method:'POST',headers:{'Content-Type':'application/json','X-Local-Key':apiKey},body:JSON.stringify(data)});
 if(!r.ok)throw new Error((await r.json()).error);
 return r.json();
}
window.addEventListener('unhandledrejection',ev=>{msg(ev.reason.message||'无法连接知识库，请重新启动');ev.preventDefault()});
$('stop').onclick=async()=>{if(confirm('停止本机服务？已保存的条目会保留。')){await api('stop',{});document.body.replaceChildren(make('div','已停止。下次双击“启动知识库.cmd”即可打开。','blank'))}};
