import { S } from './state.js?v=4aca01c1';

function go(v){
  if(v!=='tasks'&&typeof closeTaskDetail==='function')closeTaskDetail();
  location.hash=v;
  document.querySelectorAll('.view').forEach(e=>e.classList.remove('on'));
  document.getElementById('v-'+v).classList.add('on');
  document.querySelectorAll('.nav a,.bottom-nav button').forEach(a=>a.classList.toggle('on',a.dataset.v===v));
  window.scrollTo(0,0);
}
function openTokenModal(){
  const el=document.getElementById('apiToken');if(el)el.value=getApiToken();
  document.getElementById('tokenMask').classList.add('on');
}
function closeTokenModal(){document.getElementById('tokenMask').classList.remove('on')}
const esc=s=>String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function val(id){const e=document.getElementById(id);return e?e.value.trim():''}
function parseJson(text,fallback){try{return JSON.parse(text||'{}')}catch(e){return fallback}}
function numVal(id,def){const e=document.getElementById(id);const n=e?parseInt(e.value,10):NaN;return Number.isFinite(n)?n:def}
function checked(id,def){const e=document.getElementById(id);return e?e.checked:def}
function getApiToken(){try{return localStorage.getItem('qa_api_token')||''}catch(e){return ''}}
function getSessionToken(){try{return localStorage.getItem('qa_session_token')||''}catch(e){return ''}}
function getAuthToken(){return getSessionToken()||getApiToken()}
function saveApiToken(){
  try{
    const input=document.getElementById('apiToken');
    if(input)localStorage.setItem('qa_api_token',input.value.trim());
  }catch(e){}
  if(document.getElementById('tokenMask'))closeTokenModal();
  boot();
}
function canWrite(){return Boolean((S.AUTH&&S.AUTH.permissions&&S.AUTH.permissions.write)||S.AUTH&&S.AUTH.auth_mode==='local')}
function isAdmin(){return Boolean((S.AUTH&&S.AUTH.permissions&&S.AUTH.permissions.admin)||S.AUTH&&S.AUTH.auth_mode==='local')}
function reportUrl(taskId,download){
  const t=getAuthToken();
  const q=[];
  if(download)q.push('download=1');
  if(t)q.push('token='+encodeURIComponent(t));
  return '/tasks/'+encodeURIComponent(taskId)+'/report'+(q.length?'?'+q.join('&'):'');
}
async function api(path,opts){
  const o=opts||{};
  const headers=Object.assign({'Content-Type':'application/json'},o.headers||{});
  const token=getAuthToken();
  if(token)headers.Authorization='Bearer '+token;
  const r=await fetch(path,Object.assign({},o,{headers:headers}));
  if(r.status===401)throw new Error('请先登录，或检查 API Token');
  const j=await r.json().catch(()=>({}));
  if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
  return j;
}
const STATE_LABELS={CREATED:'已创建',VALIDATING:'校验中',EXPANDING:'拓展中',WAIT_CONFIRM:'待确认',COLLECTING:'采集中',SCORING:'判定中',REPORTING:'报告中',WAIT_REVIEW:'待判读',DONE:'已完成',PAUSED:'已暂停',FAILED:'失败',CANCELLED:'已取消'};
function stateLabel(s){return STATE_LABELS[s]||s||'—'}
function stateClass(s){return ({DONE:'b-pass',WAIT_CONFIRM:'b-wait',WAIT_REVIEW:'b-wait',PAUSED:'b-wait',FAILED:'b-fail',CANCELLED:'b-fail'})[s]||'b-info'}
function stateBadge(s){return `<span class="badge ${stateClass(s)}">${esc(stateLabel(s))}</span>`}
function verdictClass(v){return ({'通过':'b-pass','条件通过':'b-wait','待判定':'b-wait','未采集':'b-info','不通过':'b-fail'})[v]||'b-info'}
function modeLabel(m){return m==='binary'?'通过 / 不通过':'按分数评分'}
function toast(msg,type){
  const el=document.getElementById('toast');
  if(!el){alert(msg);return}
  el.textContent=msg;el.className='toast show'+(type?' '+type:'');
  clearTimeout(S.TOAST_TIMER);S.TOAST_TIMER=setTimeout(()=>{el.className='toast'},3200);
}
function setBusy(btn,text){
  if(!btn)return ()=>{};
  const old=btn.textContent;btn.disabled=true;btn.textContent=text;
  return ()=>{btn.disabled=false;btn.textContent=old};
}
function statusBanner(t,detail){
  const s=t.state||'',err=detail.error||t.error||'';
  if(s==='DONE')return {cls:'good',text:'报告已生成，可查看或下载。',next:'打开报告中心查看结果，或直接在任务列表下载。'};
  if(s==='WAIT_CONFIRM')return {cls:'warn',text:'流程停在人工确认闸门。',next:'先点击「审核」核对拓展用例，再点击「确认」继续。'};
  if(s==='WAIT_REVIEW')return {cls:'warn',text:'采集已完成，等待人工判读。',next:'在下方“人工判读”中逐题填写判定，保存后自动生成报告。'};
  if(s==='COLLECTING'||s==='SCORING'||s==='REPORTING')return {cls:'',text:'任务正在执行，页面每 15 秒自动刷新。',next:'可展开下方题目查看已采集回答；无需操作。'};
  if(s==='CANCELLED')return {cls:'bad',text:'任务已取消，不会继续执行。',next:'如需重新测试，点击「重新运行」。'};
  if(s==='PAUSED'||s==='FAILED'){
    if(/Cookie|登录态/i.test(err))return {cls:'bad',text:'缺少登录信息。',next:'在下方“补填被测 cURL”中重新粘贴请求，保存后继续运行。'};
    if(/issues|扣分点|校验失败/i.test(err))return {cls:'bad',text:'判读结果缺少扣分点。',next:'系统已自动补齐；如再次出现，请在“任务设置修正”里保存并重新运行。'};
    if(/timed out|timeout|超时/i.test(err))return {cls:'bad',text:'模型判读超时。',next:'已采集答案会保留；请点击「继续运行」，系统会跳过采集并重新判读。'};
    if(/模型|MODEL|API_URL|API_KEY|自动判读/i.test(err))return {cls:'bad',text:'自动判读服务未就绪。',next:'在“任务设置修正”里确认自动判读并重新运行，或联系管理员检查模型服务。'};
    if(/未采集成功|502|Bad Gateway/i.test(err))return {cls:'bad',text:'仍有题目未采集成功。',next:'继续运行会只补未完成的题；若频繁 502，请稍后再试。'};
    return {cls:'bad',text:err||'任务已停止，原因见事件时间线。',next:'处理异常后点击「继续运行」。'};
  }
  return {cls:'',text:'任务已创建，等待进入下一步流程。',next:'无需操作，后台会自动开始。'};
}
function defaultDims(mode){
  return mode==='binary'
    ? [['pass','通过','—'],['fail','不通过','—'],['not_collected','未采集','—']]
    : [['cover','覆盖 cover','45'],['fact','事实 fact','25'],['view','对客 view','20'],['comp','合规 comp','10'],['extra','额外 extra','0~-10']];
}
function taskStatusGroup(s){
  if(s==='WAIT_REVIEW'||s==='WAIT_CONFIRM')return 'attention';
  if(s==='DONE')return 'done';
  if(['CANCELLED'].includes(s))return 'cancelled';
  if(['PAUSED','FAILED','WAIT_CONFIRM'].includes(s))return 'attention';
  return 'running';
}

export {api, canWrite, checked, closeTokenModal, defaultDims, esc, getApiToken, getAuthToken, getSessionToken, go, isAdmin, modeLabel, numVal, openTokenModal, parseJson, reportUrl, saveApiToken, setBusy, stateBadge, stateClass, stateLabel, statusBanner, taskStatusGroup, toast, val, verdictClass};
