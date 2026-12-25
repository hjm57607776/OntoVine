'use strict';
const $=id=>document.getElementById(id),val=id=>$(id).value.trim();
const elem=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;n.className=cls;return n};
let dirty=false,records=[],term,ticket,docs,mode,first=null,final=null;
const show=id=>{for(const name of ['menu','terms','evaluation'])$(name).hidden=name!==id;$('home').hidden=id==='menu'};
async function call(path,params={}){
 const response=await fetch('/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Local-Key':document.querySelector('meta[name=local-key]').content},body:JSON.stringify(params)});
 const data=await response.json();if(!response.ok)throw Error(data.error);return data;
}
const run=async b=>{
 if(b.disabled)return;
 $('alert').hidden=true;b.disabled=true;
 try{await b.task()}catch(e){$('alert').textContent=e.message;$('alert').hidden=false;$('alert').scrollIntoView()}finally{b.disabled=false}
};
function csv(name,lines){
 const quote=x=>{let s=String(x??'');if(/^\s*[=+\-@]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'};
 const link=elem('a');link.href=URL.createObjectURL(new Blob(['\ufeff',lines.map(r=>r.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));link.download=name+'.csv';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}
function leave(){return !dirty||confirm('尚有未导出的记录。确定离开吗？')}
$('home').onclick=()=>{if(leave())location.replace(location.pathname)};
$('close').onclick=async()=>{if(!leave())return;try{await call('close')}finally{document.body.replaceChildren(elem('div','本次核验已结束。','blank'))}};
$('enterB').onclick=()=>show('terms');
$('example').onclick=()=>{
 $('scene').selectedIndex=0;$('ref').value='练习 · 请替换为真实材料';$('left').value='入口峰值速度';$('right').value='入口平均速度';$('context').value='同一入口的中心峰值，与沿通道高度求出的截面平均值。';
};
const setTermLock=locked=>{
 for(const input of $('termForm').querySelectorAll('input,select,textarea'))input.disabled=locked;
 $('verdict').hidden=!locked;$('example').disabled=locked;$('probe').hidden=locked;
};
$('termForm').onsubmit=e=>{e.preventDefault();run($('probe'))};
$('probe').task=async()=>{
 const input=['scene','ref','left','right','context','truth','why'].map(val);
 if(input.some(x=>!x))throw Error('请填写完整的判断和理由。');
 const result=await call('compare',{left:input[2],right:input[3]});term=[...input,result.hit];
 setTermLock(true);$('candidate').textContent='程序结果　'+result.hit+'。请结合两处原意复核。';$('decision').focus();dirty=true;
};
$('verdict').onsubmit=e=>{
 e.preventDefault();
 if(!val('comment'))return;
 records.push([...term,val('decision'),val('comment')]);dirty=true;
 const item=elem('div','','record');item.append(elem('b',records.length+'　'+term[2]+'　/　'+term[3]),elem('p',term[5]+'　·　'+term.at(-1)+'　·　'+val('decision')));$('log').prepend(item);
 setTermLock(false);$('termForm').reset();$('verdict').reset();$('exportB').disabled=false;term=null;$('ref').focus();
};
$('exportB').onclick=()=>{
 csv('B06-术语核对',[['场景','出处','对照名称','新叫法','语境','人工判断','理由','程序结果','复核结论','复核理由'],...records]);dirty=!!term;
};
function display(key){
 for(const el of $('tabs').children)el.setAttribute('aria-pressed',String(el.dataset.key===key));
 $('doc').replaceChildren(...docs[key].map((s,i)=>{const line=elem('div','','line');line.append(elem('span',i+1),elem('p',s));return line}));$('doc').scrollTop=0;
}
async function begin(group){
 const result=await call('start',{mode:group});mode=group;ticket=result.token;docs=result.docs;
 for(const [k,title] of [['P1','P1 基准说明'],['B','B 工况卡'],['B-CL','B 升力时序']]){
  const b=elem('button',title);b.dataset.key=k;b.onclick=()=>display(k);$('tabs').append(b);
 }
 display('B');show('evaluation');
}
for(const group of ['control','assisted']){
 const b=$(group);b.task=async()=>{for(const id of ['control','assisted'])$(id).disabled=true;try{await begin(group)}finally{for(const id of ['control','assisted'])$(id).disabled=false}};
 b.onclick=()=>run(b);
}
const keys=['speed','periods','freq','st','reason'];
const ty=['参考速度（m/s）','完整周期数','频率（Hz）','St'];
$('reply').onsubmit=e=>{e.preventDefault();run($('commit'))};
$('commit').task=async()=>{
 if(!val('reason')||!val('person')||(first&&!val('effect')))throw Error('请填写匿名编号和本轮判断依据。');
 const answer=keys.map(val);
 if(!first){
  const d=await call('lock',{token:ticket,speed:answer[0],periods:answer[1]});first=[...answer,d.seconds];dirty=true;
  $('person').disabled=true;$('extra').hidden=false;$('effect').required=true;
  $('phase').textContent='第二步　复查';$('prompt').textContent='初答已锁定，按你的判断修正或保留';
  $('notes').append(elem('p','请自行复查材料，并在下方记录理由。','tip'));
  for(const text of d.notes)$('notes').append(elem('p',text,'callout'));
  $('commit').textContent='提交终答，查看参考值';$('notes').scrollIntoView({block:'center'});return;
 }
 const d=await call('finish',{token:ticket});final=[...answer,d.seconds];
 const ref=d.reference;const expected=[ref.speed,ref.periods,ref.frequency.toFixed(4),ref.st.toFixed(4)];
 $('phase').textContent='第三步　已提交';$('prompt').textContent='两次判断对照';$('reply').hidden=true;$('end').hidden=false;
 const table=elem('table');
 const all=[['项目','初答','终答','教学参考'],...ty.map((name,i)=>[name,first[i]||'未确定',final[i]||'未确定',expected[i]])];
 for(const [n,row] of all.entries()){const tr=elem('tr');for(const cell of row)tr.append(elem(n?'td':'th',cell));table.append(tr)}
 $('summary').append(table,elem('p','初答用时 '+first[5]+' 秒，复查 '+final[5]+' 秒。请结合依据核对，数值一致不足以证明经验有效。','tip'));
 $('exportD').onclick=()=>{
  const notes=Array.from($('notes').querySelectorAll('.callout'),e=>e.textContent).join(' / ');
  csv('D08-'+mode+'-'+Date.now(),[['匿名编号','组别','轮次',...ty,'理由和出处','秒','展示的提示','自述变化'],[val('person'),mode,'初答',...first],[val('person'),mode,'终答',...final,notes,val('effect')],['','','教学参考',...expected]]);dirty=false;
 };
 $('summary').scrollIntoView({block:'center'});
};
if(location.hash==='#b06')show('terms');
else if(['#assisted','#control'].includes(location.hash))$(location.hash.slice(1)).click();
