'use strict';
const $=id=>document.getElementById(id);
const enabled=name=>document.querySelector('meta[name="'+name+'"]').content==='1';
const showError=text=>{$('error').textContent=text;$('error').hidden=!text};
$('ssoLogin').hidden=!enabled('sso');
$('login').hidden=!enabled('local');
$('or').hidden=$('ssoLogin').hidden||$('login').hidden;
const error=new URLSearchParams(location.search).get('error');
if(error==='sso')showError('组织登录未完成。请重新登录，或请管理员核对组织身份与项目授权。');
if(error==='expired')showError('当前会话已失效，请重新登录。');
$('login').onsubmit=async e=>{
 e.preventDefault();
 if($('submit').disabled)return;
 $('submit').disabled=true;showError('');
 try{
  const response=await fetch('/api/login',{method:'POST',redirect:'error',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({user:$('username').value.trim(),password:$('password').value})});
  if(!response.ok){showError(response.status===429?'尝试过于频繁，请稍后重试。':'账号、口令或项目授权无效。');return}
  const identity=await response.json();
  if(identity.project!==document.querySelector('meta[name="project"]').content)throw Error();
  location.replace(identity.role==='visitor'?'/evidence':identity.role==='newcomer'?'/memory':'/');
 }catch{showError('无法登录当前项目，请确认服务是否可用。')}
 finally{$('password').value='';$('submit').disabled=false}
};
