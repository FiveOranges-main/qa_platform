import { S } from './lib/state.js?v=b3166f9a';
import { go as coreGo, openTokenModal, closeTokenModal, saveApiToken, esc } from './lib/core.js?v=b3166f9a';
import { renderRows, tog, togAnswer, renderTaskDetail, refreshTaskDetail, openTaskDetail, closeTaskDetail, renderManualReview, saveManualReview, toggleManualReview } from './views/detail.js?v=b3166f9a';
import { renderRecent, renderTaskCenter, taskActions, confirmTask, resumeTask, rerunTask, cancelTask, saveTaskCurl, saveTaskSettings, setCurlFixKind, openCurlParse, closeCurlParse, openReview, closeReview, submitReview, clearSelection, toggleSelectAll, toggleTaskSelection, setTaskFilter, batchAction } from './views/tasks.js?v=b3166f9a';
import { renderReports, setReportTab, publishTaskReport, revokePublishedReport } from './views/reports.js?v=b3166f9a';
import { renderProfileCards, openNewProf, openProf, editProf, closeProf, deleteProf, syncProfMode, saveProf } from './views/profiles.js?v=b3166f9a';
import { setWizardStep, setMode, uploadCasesFile, confirmCasesPreview, createTask } from './views/wizard.js?v=b3166f9a';
import { cancelOpenCases, confirmOpenCases, loadOpenAssets, onOpenAgentChange, onOpenPlanScopeChange, parseOpenCases, previewOpenPlan, publishOpenPlan, quickOpenSet, saveOpenPlan, saveOpenSet, selectOpenPlan, showOpenApiInfo } from './views/openapi.js?v=5eda8a2a';
import { renderAuth, renderSystem, refreshSystem, loginUser, logoutUser, createUser, setUserRole, resetUserPassword, deleteUser } from './views/system.js?v=b3166f9a';
import { api } from './lib/core.js?v=b3166f9a';
import { loadPagerPrefs, savePagerPrefs } from './lib/pager.js?v=b3166f9a';

function applyPagerPrefs(){
  const p=loadPagerPrefs();
  if([10,20,50].includes(Number(p.tasks)))S.PAGE.tasks.size=Number(p.tasks);
  if([5,10,20].includes(Number(p.reports)))S.PAGE.reports.size=Number(p.reports);
  if([10,20,50].includes(Number(p.audit)))S.PAGE.audit.size=Number(p.audit);
  S.PAGE.tasks.page=1;
  S.PAGE.generated.page=1;
  S.PAGE.reports.page=1;
  S.PAGE.audit.page=1;
}
applyPagerPrefs();

async function refreshLive(){
  if(S.REFRESHING||document.hidden)return;
  S.REFRESHING=true;
  try{
    const tasks=await api('/tasks');
    renderRecent(tasks);renderTaskCenter(tasks);
    try{S.REPORTS=await api('/api/reports');renderReports()}catch(e){}
    const drawerOpen=document.getElementById('taskDrawer')?.classList.contains('on');
    if(drawerOpen&&S.CURRENT_TASK_ID&&tasks.some(t=>t.task_id===S.CURRENT_TASK_ID)){
      const d=await api('/api/tasks/'+encodeURIComponent(S.CURRENT_TASK_ID));
      refreshTaskDetail(d);
    }
  }catch(e){}finally{S.REFRESHING=false}
}
function startLiveRefresh(){
  if(S.REFRESH_TIMER)clearInterval(S.REFRESH_TIMER);
  S.REFRESH_TIMER=setInterval(refreshLive,15000);
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshLive()});
function go(view){coreGo(view);if(view==='system')refreshSystem();if(view==='openapi')loadOpenAssets()}
function renderTaskCenterFiltered(){
  S.PAGE.tasks.page=1;
  S.SELECTED_TASKS.clear();
  renderTaskCenter(S.LAST_TASKS);
}
function setPagerPage(view,page){
  const st=S.PAGE[view];if(!st)return;
  st.page=Math.max(1,Number(page)||1);
  if(view==='tasks')S.SELECTED_TASKS.clear();
  if(view==='recent')renderRecent(S.LAST_TASKS);
  else if(view==='tasks')renderTaskCenter(S.LAST_TASKS);
  else if(view==='generated'||view==='reports')renderReports();
  else if(view==='audit')refreshSystem();
}
function setPagerSize(view,size){
  const st=S.PAGE[view];if(!st)return;
  st.size=Math.max(1,Number(size)||st.size);
  st.page=1;
  if(view==='tasks')S.SELECTED_TASKS.clear();
  if(view==='recent')renderRecent(S.LAST_TASKS);
  else if(view==='tasks')renderTaskCenter(S.LAST_TASKS);
  else if(view==='generated'||view==='reports')renderReports();
  else if(view==='audit')refreshSystem();
  savePagerPrefs({tasks:S.PAGE.tasks.size,reports:S.PAGE.reports.size,audit:S.PAGE.audit.size});
}
async function setAuditPageSize(size){
  const value=Number(size);
  if(![10,20,50].includes(value))return;
  S.PAGE.audit.size=value;
  S.PAGE.audit.page=1;
  savePagerPrefs({tasks:S.PAGE.tasks.size,reports:S.PAGE.reports.size,audit:S.PAGE.audit.size});
  await refreshSystem();
}
async function boot(){
  try{
    const session=await api('/api/session');
    S.AUTH=session;renderAuth(S.AUTH);
    if(session.auth_mode==='required'){
      openTokenModal();
      return;
    }
    const b=await api('/api/bootstrap');
    S.AUTH=b.auth||S.AUTH;renderAuth(S.AUTH);
    S.LAST_TASKS=b.tasks||[];
    S.REPORTS=b.reports||[];
    S.TASKS=Object.fromEntries(S.LAST_TASKS.map(t=>[t.task_id,t]));
    const model=b.model||{};
    const hint=document.getElementById('modelHint');
    if(hint)hint.textContent=model.configured?('模型 '+model.name+' 已就绪'):'模型未配置：自动判读会在采集后失败';
    renderRecent(S.LAST_TASKS);renderTaskCenter(S.LAST_TASKS);renderReports();
    renderProfileCards(b.profiles||[]);
    if((b.sample_view_data||[]).length)renderRows(b.sample_view_data);
    if(S.LAST_TASKS.length){
      const first=S.LAST_TASKS[0];
      if(!S.CURRENT_TASK_ID||!S.TASKS[S.CURRENT_TASK_ID])S.CURRENT_TASK_ID=first.task_id;
      const d=await api('/api/tasks/'+encodeURIComponent(S.CURRENT_TASK_ID));
      renderTaskDetail(d);
      if((d.view_data||[]).length)renderRows(d.view_data);
    }
    setMode(document.getElementById('seg-exp').classList.contains('on')?'exp':'run');
    if(location.hash.slice(1)==='system')refreshSystem();
    startLiveRefresh();
  }catch(e){
    console.warn('后端未连接',e);
  }
}

document.querySelectorAll('.nav a,.bottom-nav button').forEach(a=>a.onclick=()=>go(a.dataset.v));
window.addEventListener('DOMContentLoaded',boot);
window.addEventListener('hashchange',()=>routeFromHash());
function routeFromHash(){
  const view=location.hash.slice(1);
  if(['dash','tasks','report','profile','new','openapi','system'].includes(view))go(view);
}
routeFromHash();

Object.assign(window,{
  boot,go,setPagerPage,setPagerSize,setAuditPageSize,openTokenModal,closeTokenModal,saveApiToken,
  renderRows,tog,togAnswer,
  renderRecent,renderTaskCenter,renderTaskCenterFiltered,renderReports,setReportTab,publishTaskReport,revokePublishedReport,renderProfileCards,renderSystem,refreshSystem,
  taskActions,confirmTask,resumeTask,rerunTask,cancelTask,
  saveTaskCurl,saveTaskSettings,setCurlFixKind,openCurlParse,closeCurlParse,
  openReview,closeReview,submitReview,
  clearSelection,toggleSelectAll,toggleTaskSelection,setTaskFilter,batchAction,
  renderTaskDetail,openTaskDetail,closeTaskDetail,
  renderManualReview,saveManualReview,toggleManualReview,
  setWizardStep,setMode,uploadCasesFile,confirmCasesPreview,createTask,
  cancelOpenCases,confirmOpenCases,loadOpenAssets,onOpenAgentChange,onOpenPlanScopeChange,
  parseOpenCases,previewOpenPlan,publishOpenPlan,quickOpenSet,saveOpenPlan,saveOpenSet,
  selectOpenPlan,showOpenApiInfo,
  openNewProf,openProf,editProf,closeProf,deleteProf,syncProfMode,saveProf,esc,
  loginUser,logoutUser,createUser,setUserRole,resetUserPassword,deleteUser
});
