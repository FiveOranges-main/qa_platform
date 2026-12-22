import { S } from '../lib/state.js?v=b3166f9a';
import { esc, api, stateLabel, stateClass, statusBanner, setBusy, toast, go, verdictClass } from '../lib/core.js?v=b3166f9a';
import { taskDrawerActions } from './tasks.js?v=b3166f9a';

const PHASES=[
  {key:'created', label:'创建', states:['CREATED']},
  {key:'validate', label:'校验', states:['VALIDATING']},
  {key:'expand', label:'拓展', states:['EXPANDING','WAIT_CONFIRM']},
  {key:'collect', label:'采集', states:['COLLECTING']},
  {key:'score', label:'判定', states:['SCORING','WAIT_REVIEW']},
  {key:'report', label:'报告', states:['REPORTING','DONE']},
];
const RUNNING_STATES=['CREATED','VALIDATING','EXPANDING','COLLECTING','SCORING','REPORTING'];
function phaseIndex(state){
  return PHASES.findIndex(p=>p.states.includes(state));
}
function renderTaskPhase(events,state){
  const el=document.getElementById('taskPhase');if(!el)return;
  el.className='legend phase-timeline';
  const times={};let last=-1;
  (events||[]).filter(e=>e.event==='state'&&e.state).forEach(e=>{
    const idx=phaseIndex(e.state);
    if(idx>=0){times[idx]=e.time;last=idx}
  });
  let current=phaseIndex(state);
  if(current<0)current=last;
  const done=state==='DONE',error=['PAUSED','FAILED','CANCELLED'].includes(state);
  el.innerHTML=PHASES.map((p,i)=>{
    const cls=done||i<current?'done':(i===current?(error?'error':'active'):'pending');
    const time=times[i]?`<time>${esc(String(times[i]).slice(11,19))}</time>`:'<time>—</time>';
    const marker=cls==='active'?'<span class="phase-pulse"></span>':'';
    return `<div class="phase-step ${cls}"><i></i><div class="phase-label"><b>${esc(p.label)}</b>${time}</div>${marker}</div>`;
  }).join('');
}

function renderRows(data,preserve){
  const order={'未采集':0,'不通过':1,'待判定':2,'条件通过':3,'通过':4};
  const root=document.getElementById('caseRows');if(!root)return;
  const openRows=new Set([...root.querySelectorAll('tr.row-exp')].filter(e=>e.style.display!=='none').map(e=>e.dataset.qid));
  const openAnswers=new Set([...root.querySelectorAll('.answer[data-qid]')].filter(e=>e.style.display==='block').map(e=>e.dataset.qid));
  S.DATA=(data||[]).slice().sort((a,b)=>(order[a.verdict]??5)-(order[b.verdict]??5));
  root.innerHTML=S.DATA.map((d,i)=>{
    const cls=verdictClass(d.verdict),qid=esc(d.qid);
    const answer=d.answer_html?`<div class="answer-toggle" onclick="togAnswer(${i})"><span data-answer-qid="${qid}">▸</span> 助手回答 <span class="hint">${d.anslen} 字 · 点击展开</span></div><div class="answer" id="ans${i}" data-qid="${qid}" style="display:none">${d.answer_html}</div>`:
      `<div class="answer muted">${d.collect_error?('采集失败：'+esc(d.collect_error)):'尚未采集到回答'}</div>`;
    return `<tr onclick="tog(${i})" style="cursor:pointer">
      <td class="mono">${esc(d.qid)}</td><td>${esc(d.cat)}</td><td>${esc(d.prompt)}</td>
      <td><span class="badge ${cls}">${esc(d.verdict)}</span></td>
      <td class="mono">${d.elapsed}s</td><td class="mono">${d.anslen}</td><td class="hint">▾</td></tr>
    <tr class="row-exp" id="ex${i}" data-qid="${qid}" style="display:none"><td colspan="7" class="row-exp">
      <div class="blk">${answer}</div>
      <div class="blk"><div class="lbl">预期要点</div>${esc(d.expected)}</div>
      ${d.reason?`<div class="blk"><div class="lbl">判定依据</div>${esc(d.reason)}</div>`:''}
      ${d.rejudged?`<div class="blk"><span class="badge b-info">已重判</span> <span class="hint">${esc(d.rejudged)}</span></div>`:''}
      <div class="hint">当前状态：${esc(d.verdict)} · 采集耗时 ${d.elapsed}s · 答案 ${d.anslen} 字</div>
    </td></tr>`;
  }).join('');
  if(preserve){
    root.querySelectorAll('tr.row-exp[data-qid]').forEach(e=>{
      if(openRows.has(e.dataset.qid)){e.style.display='table-row';const a=e.previousElementSibling?.querySelector('.hint');if(a)a.textContent='▾'}
    });
    root.querySelectorAll('.answer[data-qid]').forEach(e=>{
      if(openAnswers.has(e.dataset.qid)){e.style.display='block';const a=[...root.querySelectorAll('[data-answer-qid]')].find(x=>x.dataset.answerQid===e.dataset.qid);if(a)a.textContent='▾'}
    });
  }
}
function tog(i){const e=document.getElementById('ex'+i);if(!e)return;const open=e.style.display!=='none';e.style.display=open?'none':'table-row';const a=e.previousElementSibling?.querySelector('.hint');if(a)a.textContent=open?'▾':'▴'}
function togAnswer(i){const e=document.getElementById('ans'+i);if(!e)return;const a=[...document.querySelectorAll('#caseRows [data-answer-qid]')].find(x=>x.dataset.answerQid===e.dataset.qid);const open=e.style.display!=='none';e.style.display=open?'none':'block';if(a)a.textContent=open?'▸':'▾'}
function setText(id,value){const e=document.getElementById(id);if(e)e.textContent=value||'—'}
function toggleManualReview(force){
  const body=document.getElementById('manualReviewBody'),btn=document.getElementById('manualReviewToggleBtn');
  if(!body||!btn)return;
  const open=force===undefined?body.style.display!=='block':Boolean(force);
  body.style.display=open?'block':'none';
  btn.textContent=open?'收起判读':'展开判读';
}
function renderManualReview(review){
  S.MANUAL_REVIEW=review||null;
  const card=document.getElementById('manualReviewCard'),itemsEl=document.getElementById('manualReviewItems');
  if(!card||!itemsEl)return;
  if(!review||!review.items||!review.items.length){card.style.display='none';return}
  card.style.display=review.editable?'block':'none';
  if(!review.editable)return;
  toggleManualReview(false);
  const done=review.items.filter(x=>x.manual||x.rejudged).length;
  setText('manualReviewProgress','已判读 '+done+' / '+review.items.length);
  const verdictOpts='<option value="">请选择判定</option>'+(review.verdicts||[]).map(v=>`<option value="${esc(v.label)}">${esc(v.label)}</option>`).join('');
  itemsEl.innerHTML=review.items.map((it,i)=>{
    const q=esc(it.qid),answer=esc(it.answer||'（未采集到回答）');
    const state=it.manual?'<span class="badge b-pass">已判读</span>':'<span class="badge b-wait">待判读</span>';
    let fields='';
    if(review.mode==='binary'){
      const selected=(review.verdicts||[]).find(v=>v.label===it.verdict||v.key===it.verdict);
      fields=`<div class="fld"><label>判定</label><select data-mr="${i}" data-field="verdict">${verdictOpts}</select></div>
        <div class="fld"><label>判定理由</label><textarea data-mr="${i}" data-field="reason" rows="2" placeholder="说明是否符合预期、关键依据">${esc(it.reason||'')}</textarea></div>`;
      if(selected)fields=fields.replace(`value="${esc(selected.label)}"`,`value="${esc(selected.label)}" selected`);
    }else{
      fields='<div class="exec-grid">'+(review.dimensions||[]).map(d=>{
        const key=esc(d.key),mx=d.max,mn=d.min,value=it.scores?.[d.key]??0;
        const range=mx===0?`min="${esc(mn)}" max="0"`:`min="0" max="${esc(mx)}"`;
        return `<div><label>${esc(d.name||d.key)}</label><input type="number" step="1" ${range} data-mr="${i}" data-field="score" data-key="${key}" value="${esc(value)}"></div>`;
      }).join('')+'</div>'
        +`<div class="fld"><label>判定说明</label><textarea data-mr="${i}" data-field="why" rows="2">${esc(it.why||'')}</textarea></div>`
        +`<div class="fld"><label>扣分点（每行一个）</label><textarea data-mr="${i}" data-field="issues" rows="2">${esc((it.issues||[]).join('\n'))}</textarea></div>`
        +`<div class="fld"><label>漏答点（每行一个）</label><textarea data-mr="${i}" data-field="miss" rows="2">${esc((it.miss||[]).join('\n'))}</textarea></div>`;
    }
    return `<details class="manual-item" data-qid="${q}" ${i===0?'open':''}>
      <summary>${state} <b>${q}</b> · ${esc(it.prompt||'')}</summary>
      <div class="hint" style="margin-top:8px">预期：${esc(it.expected||'—')}</div>
      <pre class="manual-answer">${answer}</pre>${fields}</details>`;
  }).join('');
  const btn=document.getElementById('manualReviewBtn');
  if(btn)btn.textContent=review.state==='DONE'?'保存判读并更新报告':'保存判读并生成报告';
}
function collectManualReview(){
  const review=S.MANUAL_REVIEW;
  if(!review)return [];
  return review.items.map((it,i)=>{
    const root=document.querySelector(`#manualReviewItems [data-mr="${i}"]`)?.closest('.manual-item');
    if(!root)return null;
    const get=field=>root.querySelector(`[data-mr="${i}"][data-field="${field}"]`);
    if(review.mode==='binary'){
      return {qid:it.qid,verdict:get('verdict')?.value||'',reason:get('reason')?.value||''};
    }
    const scores={};
    root.querySelectorAll(`[data-mr="${i}"][data-field="score"]`).forEach(el=>{
      const v=Number(el.value);scores[el.dataset.key]=Number.isFinite(v)?v:0;
    });
    const split=v=>String(v||'').split('\n').map(x=>x.trim()).filter(Boolean);
    return {qid:it.qid,scores:scores,why:get('why')?.value||'',issues:split(get('issues')?.value),miss:split(get('miss')?.value)};
  }).filter(Boolean);
}
async function saveManualReview(){
  const id=S.CURRENT_TASK_ID;if(!id){toast('请先选择任务','err');return}
  const items=collectManualReview();if(!items.length){toast('没有可保存的判读结果','err');return}
  const btn=document.getElementById('manualReviewBtn'),done=setBusy(btn,'保存中…'),msg=document.getElementById('manualReviewMsg');
  try{
    const r=await api('/api/tasks/'+encodeURIComponent(id)+'/manual-review',{method:'POST',body:JSON.stringify({items:items})});
    if(msg)msg.textContent='已判读 '+r.reviewed+' / '+r.total;
    toast(r.complete?'判读完成，报告已生成':'判读已保存，仍有题目未完成');
    await boot();await openTaskDetail(id);
  }catch(e){toast('保存失败：'+e.message,'err')}finally{done()}
}
function renderRerunCompare(cmp){
  const el=document.getElementById('rerunCompareBody');if(!el)return;
  cmp=cmp||{};
  if(!cmp.has_previous){
    el.innerHTML='<div class="muted">首次运行，暂无可对比的历史轮次。本轮结果会作为下次重跑的对比基线。</div>';
    return;
  }
  const s=cmp.summary||{},changed=(cmp.items||[]).filter(x=>x.change!=='无变化');
  const metric=esc(cmp.metric||'判定');
  el.innerHTML='<div class="hint">对比对象：上一次运行结果（'+esc(cmp.run_at||'时间未知')+'）· 用于确认重跑是否解决失败题或引入新问题。指标：'+metric+'</div>'
    +'<div class="change-summary"><span class="good"><b>'+esc(s.improved||0)+'</b>改善</span><span class="bad"><b>'+esc(s.regressed||0)+'</b>退化</span><span><b>'+esc(s.unchanged||0)+'</b>无变化</span><span><b>'+esc(s.total||0)+'</b>总题数</span></div>'
    +(changed.length?`<table><thead><tr><th>题号</th><th>上轮${metric}</th><th>本轮${metric}</th><th>变化</th><th>结论</th></tr></thead><tbody>${changed.map(x=>`<tr><td class="mono">${esc(x.qid)}</td><td>${esc(x.previous)}</td><td>${esc(x.current)}</td><td>${esc(x.delta||'—')}</td><td><span class="badge ${x.change==='改善'||x.change==='提升'?'b-pass':'b-fail'}">${esc(x.change)}</span></td></tr>`).join('')}</tbody></table>`:'<div class="muted">本轮与上一轮判定结果无变化。</div>');
}
function renderStability(data){
  const el=document.getElementById('stabilityBody');if(!el)return;
  data=data||{};
  const items=data.items||[],s=data.summary||{};
  if(!items.length){
    el.innerHTML='<div class="muted">暂无题目结果。</div>';
    return;
  }
  const rounds=(data.rounds||[]).length;
  if(rounds<2){
    el.innerHTML='<div class="muted">当前只有 1 轮结果。重跑任务后，这里会按多轮记录分析失败题是否稳定、偶发、已恢复或回归。</div>';
    return;
  }
  const risky=items.filter(x=>['稳定失败','高频失败','偶发失败','回归'].includes(x.trend));
  const cls=trend=>trend==='回归'||trend==='稳定失败'||trend==='高频失败'?'b-fail':(
    trend==='已恢复'||trend==='稳定通过'?'b-pass':'b-wait');
  el.innerHTML='<div class="hint">基于最近 '+esc(rounds)+' 轮结果分析'+(data.metric?(' · 指标：'+esc(data.metric)):'')+'。稳定失败和回归题应优先处理。</div>'
    +'<div class="change-summary">'
    +'<span class="bad"><b>'+esc(s.stable_fail||0)+'</b>稳定失败</span>'
    +'<span class="bad"><b>'+esc(s.high_freq||0)+'</b>高频失败</span>'
    +'<span><b>'+esc(s.occasional||0)+'</b>偶发失败</span>'
    +'<span><b>'+esc(s.recovered||0)+'</b>已恢复</span>'
    +'<span class="bad"><b>'+esc(s.regression||0)+'</b>回归</span>'
    +'<span class="good"><b>'+esc(s.stable_pass||0)+'</b>稳定通过</span></div>'
    +(risky.length?`<table><thead><tr><th>题号</th><th>趋势</th><th>失败率</th><th>连续失败</th><th>最近结果</th><th>多轮轨迹</th></tr></thead><tbody>${risky.map(x=>`<tr>
      <td class="mono">${esc(x.qid)}</td>
      <td><span class="badge ${cls(x.trend)}">${esc(x.trend)}</span></td>
      <td>${esc(x.failure_rate)}%</td>
      <td>${esc(x.consecutive_failures||0)}</td>
      <td>${esc((x.history||[]).slice(-1)[0]?.value||'—')}</td>
      <td class="hint">${esc((x.values||[]).join(' → '))}</td></tr>`).join('')}</tbody></table>`
      :'<div class="muted">当前没有需要重点关注的失败题。</div>');
}
function renderTaskDetail(d){
  const t=d.task||{};const detail=d.detail||{};
  setText('tdTaskTitle',t.title||t.task_id);
  setText('tdTaskMeta','编号：'+String(t.task_id||'').split('_').slice(-1)[0]+' · 判卷标准：'+(t.profile||''));
  setText('tdTaskState',stateLabel(t.state));const el=document.getElementById('tdTaskState');if(el)el.className='badge '+stateClass(t.state)+(RUNNING_STATES.includes(t.state)?' state-running':'');
  setText('tdTaskFlow',t.mode==='expand_and_run'?'拓展后执行':'仅执行');
  setText('tdTaskTarget',t.target);
  setText('tdTaskCreated',t.created_at);
  setText('tdTaskStatus',detail.error||stateLabel(t.state));
  const banner=document.getElementById('tdTaskBanner');
  if(banner){
    const info=statusBanner(t,detail);
    banner.className='status-banner '+info.cls;
    banner.innerHTML='<b>当前状态：</b>'+esc(stateLabel(t.state))+'<br><b>原因：</b>'+esc(info.text)
      +'<div class="next-action"><b>下一步：</b>'+esc(info.next||'')+'</div>';
  }
  renderRerunCompare(d.rerun_compare);
  renderStability(d.stability_compare);
  renderManualReview(d.manual_review);
  const fix=document.getElementById('curlFixCard');
  const fixText=detail.error||t.error||'';
  const sourceFix=/取数|取数会话|CSRF|source_curl|K3_COOKIE/i.test(fixText);
  const targetFix=/Cookie|登录态|messages|QA_COOKIE/i.test(fixText);
  if(fix){
    fix.style.display=(['PAUSED','FAILED'].includes(t.state)&&(sourceFix||targetFix))?'block':'none';
    if(fix.style.display==='block'&&typeof setCurlFixKind==='function')setCurlFixKind(sourceFix?'source':'target');
  }
  const settingsCard=document.getElementById('taskSettingsCard');
  if(settingsCard){
    settingsCard.style.display=['PAUSED','FAILED','CANCELLED'].includes(t.state)?'block':'none';
    const ex=t.execution||{};
    const auto=document.getElementById('tsAuto');if(auto)auto.checked=ex.auto_judge!==false;
    const gap=document.getElementById('tsGap');if(gap)gap.value=ex.gap_seconds!==undefined?ex.gap_seconds:15;
    const fail=document.getElementById('tsFail');if(fail)fail.value=ex.fail_limit!==undefined?ex.fail_limit:3;
    const probe=document.getElementById('tsProbe');if(probe)probe.value=ex.probe_interval!==undefined?ex.probe_interval:60;
  }
  const actions=document.getElementById('tdTaskActions');
  if(actions&&t.task_id)actions.innerHTML=taskDrawerActions(t);
  renderTaskPhase(d.events,t.state);
  setText('caseSummary',(d.view_data||[]).length+' 条 · 已采集 '+(t.collected||0)+'/'+t.case_count+' · 已判定 '+(t.judged||0)+'/'+t.case_count);
}
function refreshTaskDetail(d){
  const t=d.task||{},detail=d.detail||{};
  setText('tdTaskTitle',t.title||t.task_id);
  setText('tdTaskMeta','编号：'+String(t.task_id||'').split('_').slice(-1)[0]+' · 判卷标准：'+(t.profile||''));
  setText('tdTaskState',stateLabel(t.state));const badge=document.getElementById('tdTaskState');
  if(badge)badge.className='badge '+stateClass(t.state)+(RUNNING_STATES.includes(t.state)?' state-running':'');
  setText('tdTaskStatus',detail.error||stateLabel(t.state));
  const banner=document.getElementById('tdTaskBanner');
  if(banner){
    const info=statusBanner(t,detail);
    banner.className='status-banner '+info.cls;
    banner.innerHTML='<b>当前状态：</b>'+esc(stateLabel(t.state))+'<br><b>原因：</b>'+esc(info.text)
      +'<div class="next-action"><b>下一步：</b>'+esc(info.next||'')+'</div>';
  }
  renderTaskPhase(d.events,t.state);
  setText('caseSummary',(d.view_data||[]).length+' 条 · 已采集 '+(t.collected||0)+'/'+t.case_count+' · 已判定 '+(t.judged||0)+'/'+t.case_count);
  renderRows(d.view_data||[],true);
}
async function openTaskDetail(id){
  try{
    const d=await api('/api/tasks/'+encodeURIComponent(id));
    S.CURRENT_TASK_ID=id;renderTaskDetail(d);
    if((d.view_data||[]).length)renderRows(d.view_data);
    go('tasks');
    document.getElementById('taskDrawerMask')?.classList.add('on');
    document.getElementById('taskDrawer')?.classList.add('on');
  }catch(e){console.warn('加载任务详情失败',e)}
}
function closeTaskDetail(){
  document.getElementById('taskDrawerMask')?.classList.remove('on');
  document.getElementById('taskDrawer')?.classList.remove('on');
}

export {closeTaskDetail, collectManualReview, openTaskDetail, refreshTaskDetail, renderManualReview, renderRerunCompare, renderStability, renderRows, renderTaskDetail, saveManualReview, setText, tog, togAnswer, toggleManualReview};
