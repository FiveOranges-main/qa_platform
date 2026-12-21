import { S } from '../lib/state.js?v=b3166f9a';
import { esc, val, numVal, checked, api, stateBadge, stateLabel, setBusy, toast, statusBanner, taskStatusGroup, reportUrl, defaultDims } from '../lib/core.js?v=b3166f9a';
import { paginate, renderPager } from '../lib/pager.js?v=b3166f9a';

function taskActions(t){
  const id=esc(t.task_id);
  const archived=Boolean(t.archived_at),deleted=Boolean(t.deleted_at);
  const running=!deleted&&!archived&&taskStatusGroup(t.state)==='running';
  const canArchive=!deleted&&!archived&&!running;
  const archiveTitle=deleted?'回收站任务不可归档':(archived?'任务已归档，请到“已归档”筛选中取消归档':(running?'运行中任务不可归档':'从默认列表移入已归档'));
  const archiveBtn=`<button class="btn ghost" ${canArchive?'':'disabled'} title="${archiveTitle}" onclick="event.stopPropagation();batchAction('archive',['${id}'])">归档</button>`;
  return `<button class="btn" onclick="event.stopPropagation();openTaskDetail('${id}')">查看详细</button>${archiveBtn}`
       + `<button class="btn ghost" ${deleted?'disabled title="回收站任务请用批量工具栏恢复或彻底删除"':''} onclick="event.stopPropagation();batchAction('delete',['${id}'])">删除</button>`;
}
function taskDrawerActions(t){
  const id=esc(t.task_id),btns=[];
  const detail=`<button class="btn ghost" onclick="openTaskDetail('${id}')">详情</button>`;
  if(t.state==='WAIT_CONFIRM'&&t.confirm_stage==='review'){
    btns.push(`<button class="btn" onclick="openReview('${id}')">审核并提交拓展用例</button>`);
  }else if(t.state==='WAIT_CONFIRM'){
    btns.push(`<button class="btn" onclick="confirmTask('${id}',this)">确认过滤字段并开始拓展</button>`);
  }else if(t.state==='WAIT_REVIEW'){
    btns.push(`<button class="btn" onclick="openTaskDetail('${id}')">人工判读</button>`);
  }else if(t.state==='DONE'){
    btns.push(`<a class="btn" href="${reportUrl(t.task_id)}" target="_blank">查看报告</a>`);
    btns.push(`<a class="btn ghost" href="${reportUrl(t.task_id,true)}" download>下载</a>`);
    btns.push(`<button class="btn ghost" onclick="rerunTask('${id}',this)">重跑</button>`);
  }else if(['PAUSED','FAILED'].includes(t.state)){
    btns.push(detail);
    btns.push(`<button class="btn" onclick="resumeTask('${id}',this)">继续运行</button>`);
    btns.push(`<button class="btn ghost" onclick="rerunTask('${id}',this)">重跑</button>`);
  }else if(t.state==='CANCELLED'){
    btns.push(`<button class="btn" onclick="rerunTask('${id}',this)">重跑</button>`);
  }else{
    btns.push(detail);
    btns.push(`<button class="btn ghost" onclick="cancelTask('${id}',this)">暂停</button>`);
    btns.push(`<button class="btn ghost" onclick="rerunTask('${id}',this)">重跑</button>`);
  }
  return btns.join('');
}
function sortByCreated(list){
  return [...(list||[])].sort((a,b)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
}
function blankTableRows(count,colspan){
  const n=Math.max(0,Number(count)||0);
  return Array.from({length:n},()=>`<tr class="blank-row"><td colspan="${colspan}"></td></tr>`).join('');
}
function blankCards(count){
  const n=Math.max(0,Number(count)||0);
  return Array.from({length:n},()=>'<div class="card task-list-card blank-card"></div>').join('');
}
function renderRecent(tasks){
  const el=document.getElementById('recentRows');if(!el)return;
  S.TASKS=Object.fromEntries(tasks.map(t=>[t.task_id,t]));
  const visible=(tasks||[]).filter(t=>!t.deleted_at);
  const recentPage=paginate(sortByCreated(visible.filter(t=>!t.archived_at)),S.PAGE.recent);
  const list=recentPage.items;
  const pagerEl=document.getElementById('recentPager');
  if(pagerEl){
    if(recentPage.totalPages>1)renderPager('recentPager',recentPage,{view:'recent',compact:true});
    else pagerEl.innerHTML='';
  }
  const empty='<div class="muted">暂无任务。<button class="btn" style="margin-left:8px" onclick="go(\'new\')">创建第一个任务</button></div>';
  el.innerHTML=list.map(t=>`<tr>
    <td><div class="task-title">${esc(t.title)}</div>${taskMetaHtml(t)}</td>
    <td class="nowrap">${stateBadge(t.state)}</td>
    <td>${taskProgressHtml(t)}</td>
    <td class="nowrap">${taskResultHtml(t)}</td>
    <td><div class="action-cell" onclick="event.stopPropagation()">${taskActions(t)}</div></td></tr>`).join('')||`<tr><td colspan="5">${empty}</td></tr>`;
  el.innerHTML+=blankTableRows(S.PAGE.recent.size-list.length,5);
  const cards=document.getElementById('dashCards');
  if(cards)cards.innerHTML=list.map(t=>`<div class="card task-list-card">
    <div class="task-title">${esc(t.title||t.task_id)}</div>${taskMetaHtml(t)}
    <div style="margin-top:8px">${stateBadge(t.state)}</div>${taskProgressHtml(t)}
    <div class="action-cell" style="justify-content:flex-start;margin-top:8px" onclick="event.stopPropagation()">${taskActions(t)}</div></div>`).join('')||'';
  if(cards)cards.innerHTML+=blankCards(S.PAGE.recent.size-list.length);
  const cutoff=Date.now()-7*86400000;
  const recentDone=visible.filter(t=>t.state==='DONE'&&Number(t.judged||0)>0&&new Date(String(t.created_at||'').replace(' ','T')).getTime()>=cutoff);
  const totalJudged=recentDone.reduce((n,t)=>n+Number(t.judged||0),0);
  const totalPassed=recentDone.reduce((n,t)=>n+Number(t.passed||0),0);
  const passRate=totalJudged?Math.round(totalPassed/totalJudged*1000)/10:null;
  const elapsedList=recentDone.filter(t=>Number(t.elapsed||0)>0).map(t=>Number(t.elapsed));
  const avgElapsed=elapsedList.length?Math.round(elapsedList.reduce((a,b)=>a+b,0)/elapsedList.length):null;
  const ns=document.querySelectorAll('#dashKpis .kpi b');
  if(ns.length>=4){
    ns[0].textContent=visible.length;
    ns[1].textContent=visible.filter(t=>taskStatusGroup(t.state)==='running'&&!t.archived_at).length;
    ns[2].textContent=passRate===null?'—':(passRate+'%');
    ns[3].textContent=avgElapsed===null?'—':(avgElapsed+'s');
  }
  const subs=document.querySelectorAll('#dashKpis .kpi small');
  if(subs.length>=4){
    subs[2].textContent='近 7 天 · '+recentDone.length+' 个已完成任务';
    subs[3].textContent='近 7 天 · '+elapsedList.length+' 个已完成任务';
  }
}
async function confirmTask(id,btn){
  const done=setBusy(btn,'提交中…');toast('正在确认 '+id+' …');
  try{const r=await api('/api/tasks/'+encodeURIComponent(id)+'/confirm',{method:'POST',body:'{"filter_field_confirmed":true}'});toast('已确认 · '+stateLabel(r.state));await boot()}catch(e){toast('确认失败：'+e.message,'err')}finally{done()}
}
async function resumeTask(id,btn){
  const done=setBusy(btn,'提交中…');toast('正在续跑 '+id+' …');
  try{const r=await api('/api/tasks/'+encodeURIComponent(id)+'/resume',{method:'POST',body:'{}'});toast('已续跑 · '+stateLabel(r.state));await boot()}catch(e){toast('续跑失败：'+e.message,'err')}finally{done()}
}
async function rerunTask(id,btn){
  if(!confirm('重跑会清空当前采集结果、判读结果和报告，然后按当前用例从头执行。\n确定重跑吗？'))return;
  const done=setBusy(btn,'提交中…');toast('正在重跑 '+id+' …');
  try{
    const r=await api('/api/tasks/'+encodeURIComponent(id)+'/rerun',{method:'POST',body:'{}'});
    toast('已重跑 · '+stateLabel(r.state));
    if(S.CURRENT_TASK_ID===id)closeTaskDetail();
    await boot();
  }catch(e){toast('重跑失败：'+e.message,'err')}finally{done()}
}
async function cancelTask(id,btn){
  if(!confirm('确定取消任务 '+id+' 吗？'))return;
  const done=setBusy(btn,'提交中…');toast('正在取消 '+id+' …');
  try{const r=await api('/api/tasks/'+encodeURIComponent(id)+'/cancel',{method:'POST',body:'{}'});toast('已取消 · 终止进程 '+(r.stopped_pids||[]).length+' 个');await boot()}catch(e){toast('取消失败：'+e.message,'err')}finally{done()}
}
function setCurlFixKind(kind){
  const source=kind==='source';
  const a=document.getElementById('fix-kind-target'),b=document.getElementById('fix-kind-source');
  if(a)a.classList.toggle('on',!source);
  if(b)b.classList.toggle('on',source);
  S.CURL_FIX_KIND=source?'source':'target';
  const box=document.getElementById('fixCurlText');
  if(box)box.placeholder=source?'粘贴 K3 取数请求（ExecuteBillQuery / Call）':'粘贴被测发消息请求（POST .../messages）';
}
async function saveTaskCurl(){
  const id=S.CURRENT_TASK_ID,text=val('fixCurlText'),msg=document.getElementById('fixCurlMsg');
  if(!id){toast('请先选择一个任务','err');return}
  if(!text){if(msg)msg.textContent='请先粘贴 cURL';toast('请先粘贴 cURL','err');return}
  const kind=S.CURL_FIX_KIND==='source'?'source':'target';
  const cookieEnv=kind==='source'?'K3_COOKIE':'QA_COOKIE';
  const done=setBusy(document.getElementById('fixCurlBtn'),'保存中…');
  try{
    const r=await api('/api/tasks/'+encodeURIComponent(id)+'/curl',{method:'POST',body:JSON.stringify({curl_text:text,cookie_env:cookieEnv,kind})});
    if(msg)msg.textContent='已保存'+(kind==='source'?'取数':'被测')+'登录信息 '+((r.credential||{}).cookie_count||0)+' 项';
    toast('cURL 已补填，正在重跑');
    await rerunTask(id);
  }catch(e){if(msg)msg.textContent='保存失败：'+e.message;toast('补填失败：'+e.message,'err')}finally{done()}
}
async function saveTaskSettings(){
  const id=S.CURRENT_TASK_ID,msg=document.getElementById('tsMsg');
  if(!id){toast('请先选择一个任务','err');return}
  const settings={auto_judge:checked('tsAuto',true),gap_seconds:numVal('tsGap',15),fail_limit:numVal('tsFail',3),probe_interval:numVal('tsProbe',60)};
  const done=setBusy(document.getElementById('tsSaveBtn'),'保存中…');
  try{
    const r=await api('/api/tasks/'+encodeURIComponent(id)+'/settings',{method:'POST',body:JSON.stringify(settings)});
    if(msg)msg.textContent='已保存 · 自动判读'+(r.execution.auto_judge?'开启':'关闭');
    toast('设置已保存，正在当前任务上重新运行');
    await resumeTask(id);
  }catch(e){if(msg)msg.textContent='保存失败：'+e.message;toast('保存失败：'+e.message,'err')}finally{done()}
}
async function openCurlParse(inputId){
  const el=document.getElementById(inputId);
  const text=el?String(el.value||'').trim():'';
  if(!text){toast('请先粘贴 cURL','err');return}
  const body=document.getElementById('curlParseBody');
  const out=document.getElementById('curlParseText');
  if(body)body.innerHTML='<div class="hint">解析中…</div>';
  if(out)out.textContent='';
  document.getElementById('curlMask').classList.add('on');
  try{
    const r=await api('/api/curl/parse',{method:'POST',body:JSON.stringify({curl_text:text})});
    const isSource=inputId==='ntSourceCurl';
    const role=r.assistant_ref||'未识别';
    const warns=[];
    if(isSource){
      if(!r.base_url)warns.push('未识别到网站地址，请确认 cURL 中包含完整 URL。');
      if(!r.cookie_count)warns.push('未识别到 Cookie，请确认取数请求里包含登录状态。');
      if(!r.csrf_found)warns.push('未识别到 CSRF，请确认 K3 请求里包含 CSRF-Token。');
    }else{
      if(!r.assistant_ref)warns.push('未识别到 assistantRef，请确认这段请求是否来自目标角色助手。');
      if(!r.has_message)warns.push('未识别到发消息请求，请确认复制了 POST .../messages。');
      if(!r.cookie_count)warns.push('未识别到 Cookie，请确认请求里包含登录状态。');
    }
    body.innerHTML=(warns.length?'<div class="status-banner bad">'+warns.map(esc).join('<br>')+'</div>':'')
      +'<div class="kv">'
      +'<div><b>'+(isSource?'用途':'角色助手')+'</b><span>'+esc(isSource?'取数接口':role)+'</span></div>'
      +'<div><b>请求方法</b><span>'+esc((isSource?r.request_method:r.message_method)||'—')+'</span></div>'
      +'<div><b>网站地址</b><span>'+esc(r.base_url||'—')+'</span></div>'
      +'<div><b>请求块数</b><span>'+esc(r.block_count||0)+'</span></div>'
      +'<div><b>Cookie</b><span>'+esc(r.cookie_count||0)+' 项：'+esc((r.cookie_names||[]).join('、')||'无')+'</span></div>'
      +'<div><b>CSRF</b><span>'+(r.csrf_found?'已识别':'未发现')+'</span></div>'
      +'</div>';
    if(out)out.textContent=r.sanitized_curl||'';
  }catch(e){
    body.innerHTML='<div class="status-banner bad">解析失败：'+esc(e.message)+'</div>';
  }
}
function closeCurlParse(){document.getElementById('curlMask').classList.remove('on')}
async function openReview(id){
  S.CURRENT_TASK_ID=id;S.REVIEW_ITEMS=[];
  document.getElementById('reviewSub').textContent='任务编号：'+String(id||'').split('_').slice(-1)[0];
  document.getElementById('reviewItems').innerHTML='<div class="hint">加载中…</div>';
  document.getElementById('reviewMsg').textContent='加载待审核用例…';
  document.getElementById('reviewMask').classList.add('on');
  try{
    const q=await api('/api/tasks/'+encodeURIComponent(id)+'/review-queue');
    S.REVIEW_ITEMS=(q.items||q||[]);
    if(!S.REVIEW_ITEMS.length){
      document.getElementById('reviewItems').innerHTML='<div class="hint">当前没有需要单独审核的用例，直接提交即可。</div>';
      document.getElementById('reviewMsg').textContent='没有待审核用例';
    }else{
      document.getElementById('reviewItems').innerHTML=S.REVIEW_ITEMS.map((it,i)=>{
        const label=it.qid||it.title||it.name||it.prompt||('第 '+(i+1)+' 项');
        return `<label class="review-item"><input type="checkbox" data-review-i="${i}" ${it.approved?'checked':''}><span>${esc(label)}</span></label>`;
      }).join('');
      document.getElementById('reviewMsg').textContent='勾选要放行的用例，然后提交';
    }
    document.getElementById('reviewText').value=JSON.stringify(S.REVIEW_ITEMS,null,2);
  }catch(e){
    document.getElementById('reviewItems').innerHTML='<div class="hint">暂无审核队列：'+esc(e.message)+'</div>';
    document.getElementById('reviewMsg').textContent='暂无审核队列';
  }
}
function closeReview(){document.getElementById('reviewMask').classList.remove('on')}
async function submitReview(){
  let items=S.REVIEW_ITEMS.map((it,i)=>{
    const box=document.querySelector('[data-review-i="'+i+'"]');
    return Object.assign({},it,{approved:box?box.checked:!!it.approved});
  });
  if(!items.length){
    try{items=JSON.parse(document.getElementById('reviewText').value)}catch(e){document.getElementById('reviewMsg').textContent='审核数据格式有误';return}
  }
  try{
    const r=await api('/api/tasks/'+encodeURIComponent(S.CURRENT_TASK_ID)+'/confirm',
      {method:'POST',body:JSON.stringify({filter_field_confirmed:true,reviewed_items:items})});
    document.getElementById('reviewMsg').textContent='审核已提交 · 当前'+stateLabel(r.state);
    closeReview();await boot();
  }catch(e){document.getElementById('reviewMsg').textContent='提交失败：'+e.message}
}
function toggleTaskSelection(id,checked){
  if(checked)S.SELECTED_TASKS.add(id);else S.SELECTED_TASKS.delete(id);
  updateBatchBar();
}
function currentTaskPageItems(){
  return paginate(sortByCreated(filteredTaskList()),S.PAGE.tasks).items;
}
function toggleSelectAll(checked){
  currentTaskPageItems().forEach(t=>{if(checked)S.SELECTED_TASKS.add(t.task_id);else S.SELECTED_TASKS.delete(t.task_id)});
  renderTaskCenter(S.LAST_TASKS);
}
function clearSelection(){S.SELECTED_TASKS.clear();renderTaskCenter(S.LAST_TASKS)}
function updateBatchBar(){
  const bar=document.getElementById('batchBar');if(!bar)return;
  const count=S.SELECTED_TASKS.size;
  bar.classList.toggle('on',count>0);
  const label=document.getElementById('batchCount');if(label)label.textContent='已选择 '+count+' 个任务';
  const selected=S.LAST_TASKS.filter(t=>S.SELECTED_TASKS.has(t.task_id));
  const can={
    cancel:selected.some(t=>taskStatusGroup(t.state)==='running'&&!t.deleted_at),
    resume:selected.some(t=>['PAUSED','FAILED','CANCELLED'].includes(t.state)&&!t.deleted_at),
    rerun:selected.some(t=>!t.deleted_at&&!t.archived_at),
    archive:selected.some(t=>!t.deleted_at&&!t.archived_at&&taskStatusGroup(t.state)!=='running'),
    delete:selected.some(t=>!t.deleted_at),
    restore:selected.some(t=>t.deleted_at),
    purge:selected.some(t=>t.deleted_at)
  };
  bar.querySelectorAll('button[data-action]').forEach(b=>{b.disabled=!can[b.dataset.action]});
  const all=document.getElementById('taskSelectAll');
  if(all){const list=currentTaskPageItems();all.checked=list.length>0&&list.every(t=>S.SELECTED_TASKS.has(t.task_id))}
}
function taskDeleteAction(t){
  const id=esc(t.task_id);
  if(t.deleted_at)return `<button class="btn ghost" onclick="event.stopPropagation();batchAction('restore',['${id}'])">恢复</button><button class="btn ghost" onclick="event.stopPropagation();batchAction('purge',['${id}'])">彻底删除</button>`;
  if(t.archived_at)return `<button class="btn ghost" onclick="event.stopPropagation();batchAction('unarchive',['${id}'])">取消归档</button><button class="btn ghost" onclick="event.stopPropagation();batchAction('delete',['${id}'])">删除</button>`;
  return `<button class="btn ghost" onclick="event.stopPropagation();batchAction('delete',['${id}'])">删除</button>`;
}
async function batchAction(action,ids){
  const target=(ids&&ids.length?ids:[...S.SELECTED_TASKS]).filter(Boolean);
  if(!target.length){toast('请先选择任务','err');return}
  const labels={cancel:'取消',resume:'继续运行',rerun:'重跑',archive:'归档',unarchive:'取消归档',delete:'删除',restore:'恢复',purge:'彻底删除'};
  const selected=S.LAST_TASKS.filter(t=>target.includes(t.task_id));
  const active=selected.filter(t=>taskStatusGroup(t.state)==='running').length;
  let msg='确定要'+labels[action]+' '+target.length+' 个任务吗？';
  if(action==='delete'&&active)msg+='\n其中 '+active+' 个运行中任务会被跳过，需先取消。';
  if(action==='rerun')msg='重跑会清空当前采集结果、判读结果和报告，然后按当前用例从头执行。\n确定重跑 '+target.length+' 个任务吗？';
  if(action==='purge')msg='此操作不可恢复，包括报告和采集结果。\n确定彻底删除 '+target.length+' 个任务吗？';
  if(['cancel','rerun','archive','delete','purge'].includes(action)&&!confirm(msg))return;
  try{
    const r=await api('/api/tasks/batch',{method:'POST',body:JSON.stringify({ids:target,action:action})});
    toast(labels[action]+'完成：成功 '+r.succeeded+' 个，跳过 '+r.failed+' 个');
    if(!ids)clearSelection();
    if(['delete','purge','rerun'].includes(action)&&target.includes(S.CURRENT_TASK_ID)){closeTaskDetail();S.CURRENT_TASK_ID=''}
    await boot();
  }catch(e){toast(labels[action]+'失败：'+e.message,'err')}
}
function setTaskFilter(f){
  S.TASK_FILTER=f;
  S.PAGE.tasks.page=1;
  S.SELECTED_TASKS.clear();
  document.querySelectorAll('#taskFilterTabs button').forEach(b=>b.classList.toggle('on',b.dataset.filter===f));
  renderTaskCenter(S.LAST_TASKS);
}
function filteredTaskList(){
  let list=S.LAST_TASKS||[];
  if(S.TASK_FILTER==='archived')list=list.filter(t=>t.archived_at);
  else if(S.TASK_FILTER==='deleted')list=list.filter(t=>t.deleted_at);
  else list=list.filter(t=>!t.archived_at&&!t.deleted_at);
  if(S.TASK_FILTER==='manual')list=list.filter(t=>t.state==='WAIT_REVIEW');
  else if(!['all','archived','deleted'].includes(S.TASK_FILTER))list=list.filter(t=>taskStatusGroup(t.state)===S.TASK_FILTER);
  const q=(document.getElementById('taskSearch')?.value||'').trim().toLowerCase();
  if(q)list=list.filter(t=>((t.title||'')+' '+(t.task_id||'')).toLowerCase().includes(q));
  const p=document.getElementById('taskProfileFilter')?.value||'';
  if(p)list=list.filter(t=>t.profile===p);
  const time=document.getElementById('taskTimeFilter')?.value||'';
  if(time==='today')list=list.filter(t=>String(t.created_at||'').slice(0,10)===new Date().toISOString().slice(0,10));
  if(time==='7d'){
    const cutoff=Date.now()-7*86400000;
    list=list.filter(t=>new Date(t.created_at||0).getTime()>=cutoff);
  }
  return list;
}
function taskProgressHtml(t){
  const cc=Math.max(Number(t.case_count||0),1);
  const c=Math.min(Number(t.collected||0),cc),j=Math.min(Number(t.judged||0),cc);
  const cp=Math.round(c/cc*100),jp=Math.round(j/cc*100);
  return '<div class="progress-line"><b>采集</b><span class="mini-bar"><i style="width:'+cp+'%"></i></span><span>'+c+'/'+cc+'</span></div>'
       + '<div class="progress-line"><b>判定</b><span class="mini-bar"><i style="width:'+jp+'%;background:var(--green)"></i></span><span>'+j+'/'+cc+'</span></div>';
}
function taskResultHtml(t){
  if(t.state!=='DONE')return '<span class="muted">—</span>';
  const rate=Math.round((Number(t.passed||0)/Math.max(Number(t.judged||1),1))*100);
  return '<div class="result-line">'+rate+'%<span>用时 '+Math.round(Number(t.elapsed||0))+'s</span></div>';
}
function taskMetaHtml(t){
  const short=String(t.task_id||'').split('_').slice(-1)[0];
  const mode=t.mode==='expand_and_run'?'先拓展再执行':'直接执行';
  return '<div class="task-meta"><span>编号 '+esc(short)+'</span><span class="sep">·</span><span>'+esc(String(t.created_at||'').slice(5,16))+'</span><span class="sep">·</span><span>'+esc(mode)+'</span><span class="sep">·</span><span>'+esc(t.profile||'')+'</span></div>';
}
function renderAttention(tasks){
  const el=document.getElementById('attentionStrip');if(!el)return;
  const list=(tasks||[]).filter(t=>!t.deleted_at&&!t.archived_at&&taskStatusGroup(t.state)==='attention').slice(0,3);
  el.classList.toggle('on',list.length>0);
  el.innerHTML=list.map(t=>{
    const info=statusBanner(t,{error:t.error||''});
    return `<div class="attention-item">
      <div class="ic">!</div>
      <div class="body"><b>${esc(t.title||t.task_id)}</b><div>${esc(info.text)} · ${esc(info.next||'')}</div></div>
      <button class="btn" onclick="openTaskDetail('${esc(t.task_id)}')">去处理</button>
    </div>`;
  }).join('');
}
function renderTaskCenter(tasks){
  S.LAST_TASKS=tasks||[];
  renderAttention(S.LAST_TASKS);
  const rows=document.getElementById('taskCenterRows');
  const cards=document.getElementById('taskCenterCards');
  const nf=document.getElementById('taskProfileFilter');
  if(nf){
    const cur=nf.value;
    nf.innerHTML='<option value="">全部判卷标准</option>'+[...new Set(S.LAST_TASKS.map(t=>t.profile).filter(Boolean))].map(p=>'<option value="'+esc(p)+'">'+esc(p)+'</option>').join('');
    if([...nf.options].some(o=>o.value===cur))nf.value=cur;
  }
  const activeTasks=S.LAST_TASKS.filter(t=>!t.deleted_at&&!t.archived_at);
  const done=activeTasks.filter(t=>t.state==='DONE');
  const running=activeTasks.filter(t=>taskStatusGroup(t.state)==='running');
  const attention=activeTasks.filter(t=>taskStatusGroup(t.state)==='attention');
  const pass=done.length?Math.round(done.reduce((n,t)=>n+(Number(t.passed||0)/Math.max(Number(t.judged||1),1)),0)/done.length*100):0;
  const kpis=document.querySelectorAll('#taskKpis .kpi b');
  if(kpis.length>=5){
    kpis[0].textContent=activeTasks.length;kpis[1].textContent=running.length;
    kpis[2].textContent=done.length;kpis[3].textContent=attention.length;
    kpis[4].textContent=done.length?pass+'%':'—';
  }
  const taskPage=paginate(sortByCreated(filteredTaskList()),S.PAGE.tasks);
  const list=taskPage.items;
  renderPager('taskPager',taskPage,{view:'tasks',sizes:[10,20,50]});
  if(rows)rows.innerHTML=list.map(t=>`<tr class=" ${taskStatusGroup(t.state)==='attention'&&!t.archived_at&&!t.deleted_at?'task-row-attention':''}">
    <td class="task-check"><input type="checkbox" ${S.SELECTED_TASKS.has(t.task_id)?'checked':''} onchange="toggleTaskSelection('${esc(t.task_id)}',this.checked)"></td>
    <td><div class="task-title">${esc(t.title||t.task_id)}</div>${taskMetaHtml(t)}</td>
    <td class="nowrap">${stateBadge(t.state)}${t.deleted_at?' <span class="badge b-fail">已删除</span>':''}${t.archived_at?' <span class="badge b-info">已归档</span>':''}</td>
    <td>${taskProgressHtml(t)}</td>
    <td class="nowrap">${taskResultHtml(t)}</td>
    <td><div class="action-cell" onclick="event.stopPropagation()">${taskActions(t)}</div></td></tr>`).join('')||'<tr><td colspan="6" class="muted">没有符合条件的任务</td></tr>';
  if(rows)rows.innerHTML+=blankTableRows(S.PAGE.tasks.size-list.length,6);
  if(cards)cards.innerHTML=list.map(t=>`<div class="card task-list-card">
    <div class="head" style="margin-bottom:8px"><div><div class="task-title">${esc(t.title||t.task_id)}</div>${taskMetaHtml(t)}</div><div class="sp"></div>${stateBadge(t.state)}</div>
    ${taskProgressHtml(t)}<div style="margin-top:8px">${taskResultHtml(t)}</div>
    <div class="action-cell" style="justify-content:flex-start;margin-top:10px" onclick="event.stopPropagation()">${taskActions(t)}</div></div>`).join('')||'';
  if(cards)cards.innerHTML+=blankCards(S.PAGE.tasks.size-list.length);
  const validIds=new Set(S.LAST_TASKS.map(t=>t.task_id));
  [...S.SELECTED_TASKS].forEach(id=>{if(!validIds.has(id))S.SELECTED_TASKS.delete(id)});
  updateBatchBar();
}

export {batchAction, cancelTask, clearSelection, closeCurlParse, closeReview, confirmTask, currentTaskPageItems, filteredTaskList, openCurlParse, openReview, renderAttention, renderRecent, renderTaskCenter, rerunTask, resumeTask, saveTaskCurl, saveTaskSettings, setCurlFixKind, setTaskFilter, submitReview, taskActions, taskDeleteAction, taskDrawerActions, taskMetaHtml, taskProgressHtml, taskResultHtml, toggleSelectAll, toggleTaskSelection, updateBatchBar};
