import { S } from './lib/state.js';
import { go, openTokenModal, closeTokenModal, saveApiToken, esc } from './lib/core.js';
import { renderRows, tog, togAnswer, renderTaskDetail, openTaskDetail, closeTaskDetail, renderManualReview, saveManualReview } from './views/detail.js';
import { renderRecent, renderTaskCenter, taskActions, confirmTask, resumeTask, rerunTask, cancelTask, saveTaskCurl, saveTaskSettings, openCurlParse, closeCurlParse, openReview, closeReview, submitReview, clearSelection, toggleSelectAll, toggleTaskSelection, setTaskFilter, batchAction } from './views/tasks.js';
import { renderReports } from './views/reports.js';
import { renderProfileCards, openNewProf, openProf, editProf, closeProf, deleteProf, syncProfMode, saveProf } from './views/profiles.js';
import { setWizardStep, setMode, uploadCasesFile, createTask } from './views/wizard.js';
import { api } from './lib/core.js';

async function refreshLive(){
  if(S.REFRESHING||document.hidden)return;
  S.REFRESHING=true;
  try{
    const tasks=await api('/tasks');
    renderRecent(tasks);renderTaskCenter(tasks);renderReports(tasks);
    if(S.CURRENT_TASK_ID&&tasks.some(t=>t.task_id===S.CURRENT_TASK_ID)){
      const d=await api('/api/tasks/'+encodeURIComponent(S.CURRENT_TASK_ID));
      renderTaskDetail(d);
      if((d.view_data||[]).length)renderRows(d.view_data);
    }
  }catch(e){}finally{S.REFRESHING=false}
}
function startLiveRefresh(){if(S.REFRESH_TIMER)clearInterval(S.REFRESH_TIMER);S.REFRESH_TIMER=setInterval(refreshLive,15000)}
async function boot(){
  try{
    const b=await api('/api/bootstrap');
    S.LAST_TASKS=b.tasks||[];
    S.TASKS=Object.fromEntries(S.LAST_TASKS.map(t=>[t.task_id,t]));
    const model=b.model||{};
    const hint=document.getElementById('modelHint');
    if(hint)hint.textContent=model.configured?('模型 '+model.name+' 已就绪'):'模型未配置：自动判读会在采集后失败';
    renderRecent(S.LAST_TASKS);renderTaskCenter(S.LAST_TASKS);renderReports(S.LAST_TASKS);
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
    startLiveRefresh();
  }catch(e){console.warn('后端未连接',e)}
}

document.querySelectorAll('.nav a,.bottom-nav button').forEach(a=>a.onclick=()=>go(a.dataset.v));
window.addEventListener('DOMContentLoaded',boot);
if(['dash','tasks','report','profile','new'].includes(location.hash.slice(1)))go(location.hash.slice(1));

Object.assign(window,{
  boot,go,openTokenModal,closeTokenModal,saveApiToken,
  renderRows,tog,togAnswer,
  renderRecent,renderTaskCenter,renderReports,renderProfileCards,
  taskActions,confirmTask,resumeTask,rerunTask,cancelTask,
  saveTaskCurl,saveTaskSettings,openCurlParse,closeCurlParse,
  openReview,closeReview,submitReview,
  clearSelection,toggleSelectAll,toggleTaskSelection,setTaskFilter,batchAction,
  renderTaskDetail,openTaskDetail,closeTaskDetail,
  renderManualReview,saveManualReview,
  setWizardStep,setMode,uploadCasesFile,createTask,
  openNewProf,openProf,editProf,closeProf,deleteProf,syncProfMode,saveProf,esc
});
