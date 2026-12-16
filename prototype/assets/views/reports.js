import { S } from '../lib/state.js?v=333eb3a1';
import { esc, api, toast, reportUrl } from '../lib/core.js?v=333eb3a1';
import { paginate, renderPager } from '../lib/pager.js?v=333eb3a1';

function currentUsername(){
  return String((S.AUTH||{}).user?.username||'local');
}
function publishedLink(item,download){
  const q=[];
  if(download)q.push('download=1');
  const token=(S.AUTH||{}).user?.token||'';
  if(token)q.push('token='+encodeURIComponent(token));
  return '/reports/'+encodeURIComponent(item.publication_id)+'/report'+(q.length?'?'+q.join('&'):'');
}
function passRate(t){
  if(t.pass_rate!==undefined&&t.pass_rate!==null&&t.pass_rate!=='')return t.pass_rate;
  const judged=Number(t.judged||0);
  return judged?Math.round(Number(t.passed||0)/judged*1000)/10:0;
}
function reportItem(title,sub,badges,actions){
  return `<div class="rpt"><div class="ic">▤</div><div class="info"><b>${esc(title)}</b><div>${sub}${badges}</div></div><div class="acts">${actions}</div></div>`;
}
function blankRows(count){
  return Array.from({length:Math.max(0,Number(count)||0)},()=>'<div class="rpt blank-row"></div>').join('');
}
function mineReports(){
  const pubs=(S.REPORTS||[]).filter(x=>!x.revoked_at);
  const byTask={};
  pubs.forEach(p=>{if(!byTask[p.task_id])byTask[p.task_id]=p});
  const username=currentUsername();
  return (S.LAST_TASKS||[])
    .filter(t=>t.state==='DONE'&&!t.deleted_at&&t.owner===username)
    .map(t=>Object.assign({},t,{publication:byTask[t.task_id]||null}))
    .sort((a,b)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
}
function squareReports(){
  return (S.REPORTS||[]).filter(x=>!x.revoked_at)
    .sort((a,b)=>String(b.published_at||'').localeCompare(String(a.published_at||'')));
}
function renderReports(){
  const el=document.getElementById('reportList');if(!el)return;
  const tab=S.REPORT_TAB==='square'?'square':'mine';
  const tabs=`<div class="filter-tabs" style="margin-bottom:12px">
    <button class="${tab==='mine'?'on':''}" onclick="setReportTab('mine')">我的报告</button>
    <button class="${tab==='square'?'on':''}" onclick="setReportTab('square')">报告广场</button>
  </div>`;
  let html=tabs;
  if(tab==='mine'){
    const list=mineReports();
    const page=paginate(list,S.PAGE.generated);
    html+=page.items.map(t=>{
      const pub=t.publication;
      const badges=pub?' <span class="badge b-info">已发布</span>':' <span class="badge b-wait">未发布</span>';
      const sub=`判卷标准：${esc(t.profile||'')} · 通过率 ${esc(passRate(t))}% · ${esc(t.case_count||0)} 题 · 生成时间 ${esc(t.created_at||'')}`;
      const actions=`<a class="btn" href="${reportUrl(t.task_id)}" target="_blank">查看报告</a>`
        +`<a class="btn ghost" href="${reportUrl(t.task_id,true)}" download>下载</a>`
        +(pub?`<button class="btn ghost" onclick="revokePublishedReport('${esc(pub.publication_id)}')">取消发布</button>`
             :`<button class="btn" onclick="publishTaskReport('${esc(t.task_id)}')">发布报告</button>`);
      return reportItem(t.title||t.task_id,sub,badges,actions);
    }).join('')||'<div class="muted">暂无生成的报告。先运行并完成一个任务。</div>';
    html+=blankRows(S.PAGE.generated.size-page.items.length);
    renderPager('reportPager',page,{view:'generated',sizes:[5,10,20]});
  }else{
    const list=squareReports();
    const page=paginate(list,S.PAGE.reports);
    html+=page.items.map(t=>{
      const sub=`判卷标准：${esc(t.profile||'')} · 通过率 ${esc(t.pass_rate||'')} · ${esc(t.case_count||0)} 题 · 发布人 ${esc(t.publisher||'')} · ${esc(t.published_at||'')}`;
      const actions=`<a class="btn" href="${publishedLink(t,false)}" target="_blank">打开报告</a>`
        +`<a class="btn ghost" href="${publishedLink(t,true)}" download>下载</a>`;
      return reportItem(t.title||t.task_id,sub,' <span class="badge b-info">报告广场</span>',actions);
    }).join('')||'<div class="muted">报告广场暂无已发布报告。</div>';
    html+=blankRows(S.PAGE.reports.size-page.items.length);
    renderPager('reportPager',page,{view:'reports',sizes:[5,10,20]});
  }
  el.innerHTML=html;
}
function setReportTab(tab){
  S.REPORT_TAB=tab==='square'?'square':'mine';
  S.PAGE.generated.page=1;S.PAGE.reports.page=1;
  renderReports();
}
async function publishTaskReport(taskId){
  if(!taskId)return;
  try{
    const r=await api('/api/reports/publish',{method:'POST',body:JSON.stringify({task_id:taskId,include_answers:true})});
    toast('报告已发布：'+(r.publication_id||''));
    if(window.boot)await window.boot();
  }catch(e){toast('发布失败：'+e.message,'err')}
}
async function revokePublishedReport(publicationId){
  if(!publicationId)return;
  if(!confirm('确定取消发布该报告吗？报告广场中的链接会立即失效。'))return;
  try{
    await api('/api/reports/revoke',{method:'POST',body:JSON.stringify({publication_id:publicationId})});
    toast('已取消发布');
    if(window.boot)await window.boot();
  }catch(e){toast('取消发布失败：'+e.message,'err')}
}
export {publishTaskReport, renderReports, revokePublishedReport, setReportTab};
