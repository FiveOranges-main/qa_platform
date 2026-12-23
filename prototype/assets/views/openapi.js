import { S } from '../lib/state.js?v=b3166f9a';
import { esc, val, api, toast, setBusy } from '../lib/core.js?v=b3166f9a';

function _msg(text, bad=false){
  const el=document.getElementById('openapiMsg');
  if(el){el.textContent=text;el.className='status-banner'+(bad?' bad':'');}
}
function _opts(list, selected='', placeholder=''){
  return (placeholder?`<option value="">${esc(placeholder)}</option>`:'')+(list||[]).map(x=>
    `<option value="${esc(x.value)}" ${x.value===selected?'selected':''}>${esc(x.label)}</option>`).join('');
}
function _setText(id,text){const el=document.getElementById(id);if(el)el.innerHTML=text;}
function _show(id,on){const el=document.getElementById(id);if(el)el.style.display=on?'block':'none';}
function _val(id,value){const el=document.getElementById(id);if(el)el.value=value;}
function _fileId(setId){return 'oaFile_'+String(setId||'').replace(/[^A-Za-z0-9_-]/g,'_');}
function _setMsgId(setId){return 'oaCaseMsg_'+String(setId||'').replace(/[^A-Za-z0-9_-]/g,'_');}

async function loadOpenAssets(){
  try{
    const [agents, sets, plans, bootstrap]=await Promise.all([
      api('/api/openapi/agents'),
      api('/api/openapi/test-sets'),
      api('/api/openapi/test-plans?all=1'),
      api('/api/bootstrap').catch(()=>({profiles:[]})),
    ]);
    S.OPEN_AGENTS=agents||[];S.OPEN_SETS=sets||[];S.OPEN_PLANS=plans||[];S.OPEN_CASE_COUNTS={};
    S.OPEN_PROFILES=bootstrap.profiles||[];
    await Promise.all((sets||[]).map(async s=>{
      try{
        const cases=await api('/api/openapi/test-cases?set_id='+encodeURIComponent(s.set_id));
        S.OPEN_CASE_COUNTS[s.set_id]=(cases||[]).length;
      }catch(e){S.OPEN_CASE_COUNTS[s.set_id]=0}
    }));
    if(!S.OPEN_CURRENT_AGENT||!agents.some(a=>a.assistant_ref===S.OPEN_CURRENT_AGENT)){
      S.OPEN_CURRENT_AGENT=agents[0]?.assistant_ref||'';
    }
    renderOpenUI();
    _msg('已实时获取 '+agents.length+' 个 Agent · '+sets.length+' 个标准测试集 · '+plans.length+' 个测试计划');
  }catch(e){_msg('正式 API 不可用：'+e.message+' · 无法加载 Agent 列表',true)}
}

function renderOpenUI(){
  const agents=S.OPEN_AGENTS||[], sets=S.OPEN_SETS||[], plans=S.OPEN_PLANS||[];
  const current=S.OPEN_CURRENT_AGENT||'';
  const agent=agents.find(a=>a.assistant_ref===current)||{};
  const agentSets=sets.filter(s=>s.agent_id===current);
  const readySets=agentSets.filter(s=>S.OPEN_CASE_COUNTS[s.set_id]);

  _setText('oaAgents',agents.length?agents.map(a=>
    `<div class="hint"><b>${esc(a.display_name||a.assistant_ref)}</b> · ${esc(a.assistant_ref)} · ${esc(a.description||'')}</div>`
  ).join(''):'暂无可用 Agent');

  _setText('oaSetAgent',_opts(agents.map(a=>({value:a.assistant_ref,label:a.display_name||a.assistant_ref})),current,'请选择 Agent'));
  const suggested=agent.suggested_sets||[];
  const existingNames=new Set(agentSets.map(s=>s.name));
  _setText('oaQuickSets',suggested.length?suggested.map(name=>{
    const exists=existingNames.has(name);
    return `<button class="btn ghost" ${exists?'disabled title="已创建"':''} onclick="quickOpenSet('${esc(name).replace(/'/g,"\\'")}')">${esc(name)}${exists?'（已建）':''}</button>`;
  }).join(' '):'当前 Agent 未配置推荐测试集，可手动填写。');

  _setText('oaSets',agentSets.length?agentSets.map(s=>{
    const n=S.OPEN_CASE_COUNTS[s.set_id]||0;
    const fid=_fileId(s.set_id), mid=_setMsgId(s.set_id);
    const sid=esc(s.set_id).replace(/'/g,"\\'");
    return `<div class="review-item" style="align-items:center;gap:10px;flex-wrap:wrap">
      <span><b>${esc(s.name)}</b> · ${n} 条用例 · ${n?'已就绪':'未上传用例'}</span>
      <span class="sp"></span>
      <input id="${fid}" type="file" accept=".xlsx" style="max-width:240px">
      <button class="btn ghost" onclick="parseOpenCases('${sid}')">解析并导入</button>
      <span class="hint" id="${mid}"></span>
    </div>`;
  }).join(''):'当前 Agent 还没有测试集。');

  _setText('oaPlanAgents',agents.map(a=>
    `<label class="review-item"><input type="checkbox" name="oaPlanAgent" value="${esc(a.assistant_ref)}" ${(S.OPEN_PLAN_AGENTS||[]).includes(a.assistant_ref)?'checked':''}><span>${esc(a.display_name||a.assistant_ref)} · ${esc(a.assistant_ref)}</span></label>`
  ).join(''));

  const profileNames=[...new Set((S.OPEN_PROFILES||[]).map(p=>p.name||p).filter(Boolean))];
  const currentPlan=plans.find(p=>p.plan_id===S.OPEN_CURRENT_PLAN)||{};
  const currentProfile=currentPlan.profile||'customer-faq-v5';
  if(!profileNames.includes(currentProfile))profileNames.unshift(currentProfile);
  _setText('oaPlanProfile',_opts(profileNames.map(p=>({value:p,label:p})),currentProfile));

  _setText('oaPlans',plans.length?plans.map(p=>
    `<div class="hint">${esc(p.name)} · ${esc(p.plan_id)} · ${esc(p.type)} · ${esc(p.scope)} · v${esc(p.version)} · ${esc(p.status)} <button class="btn ghost" onclick="selectOpenPlan('${esc(p.plan_id)}')">选择</button></div>`
  ).join(''):'暂无测试计划。');

  let next='';
  if(!agents.length)next='正式 API 未返回 Agent，无法继续配置。';
  else if(!current)next='第 2 步：选择一个 Agent。';
  else if(!agentSets.length)next='第 2 步：建立至少一个功能域标准测试集。';
  else if(!readySets.length)next='第 2 步：直接在测试集右侧上传 Excel 用例。';
  else if(!plans.length)next='第 3 步：配置并保存一个测试计划。';
  else if(!plans.some(p=>p.status==='enabled'))next='第 3 步：预览用例后发布测试计划。';
  else next='配置完成。可在第 4 步查看外部平台调用信息。';
  _setText('oaNextStep',next);
}

function onOpenAgentChange(ref){S.OPEN_CURRENT_AGENT=ref;renderOpenUI();}
function onOpenPlanScopeChange(){_show('oaPlanAgentsWrap',val('oaPlanScope')==='selected');}
function quickOpenSet(name){_val('oaSetName',name);}

async function saveOpenSet(btn){
  const done=setBusy(btn,'保存中…');
  try{
    if(!S.OPEN_CURRENT_AGENT)throw new Error('请先选择 Agent');
    await api('/api/openapi/test-sets',{method:'POST',body:JSON.stringify({
      agent_ref:S.OPEN_CURRENT_AGENT,name:val('oaSetName'),description:val('oaSetDesc')})});
    toast('测试集已保存');await loadOpenAssets();
  }catch(e){_msg('保存测试集失败：'+e.message,true)}finally{done()}
}
async function parseOpenCases(setId){
  const input=document.getElementById(_fileId(setId)),file=input&&input.files&&input.files[0];
  const msg=document.getElementById(_setMsgId(setId));
  if(!file){if(msg)msg.textContent='请先选择 Excel';return}
  if(msg)msg.textContent='解析中…';
  try{
    const buf=await file.arrayBuffer();const bytes=new Uint8Array(buf);let binary='';
    for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
    const parsed=await api('/api/cases/import',{method:'POST',body:JSON.stringify({filename:file.name,content_base64:btoa(binary)})});
    S.OPEN_PENDING_CASES=parsed.cases||[];S.OPEN_PENDING_SET=setId;
    if(msg)msg.textContent='解析到 '+S.OPEN_PENDING_CASES.length+' 条，请确认导入';
    const setName=(S.OPEN_SETS||[]).find(s=>s.set_id===setId)?.name||setId;
    _setText('oaCasesPreviewText','待导入测试集：<b>'+esc(setName)+'</b> · 共 '+S.OPEN_PENDING_CASES.length+' 条');
    const bodyEl=document.getElementById('oaCasesPreviewBody');
    if(bodyEl)bodyEl.textContent=JSON.stringify(S.OPEN_PENDING_CASES.slice(0,5),null,2);
    _show('oaCasesPreview',true);
  }catch(e){if(msg)msg.textContent='解析失败：'+e.message;_msg('解析 Excel 失败：'+e.message,true)}
}
function cancelOpenCases(){
  const msg=document.getElementById(_setMsgId(S.OPEN_PENDING_SET));
  S.OPEN_PENDING_CASES=null;S.OPEN_PENDING_SET='';_show('oaCasesPreview',false);
  if(msg)msg.textContent='已取消';
}
async function confirmOpenCases(){
  const setId=S.OPEN_PENDING_SET,msg=document.getElementById(_setMsgId(setId));
  if(!S.OPEN_PENDING_CASES||!setId){_msg('没有可确认的用例',true);return}
  try{
    const r=await api('/api/openapi/test-sets/'+encodeURIComponent(setId)+'/cases',{method:'POST',body:JSON.stringify({cases:S.OPEN_PENDING_CASES})});
    S.OPEN_PENDING_CASES=null;S.OPEN_PENDING_SET='';_show('oaCasesPreview',false);
    if(msg)msg.textContent='已导入 '+r.imported+' 条';toast('用例已导入');await loadOpenAssets();
  }catch(e){if(msg)msg.textContent='导入失败：'+e.message;_msg('导入失败：'+e.message,true)}
}
function _selectedAgentRefs(){
  return [...document.querySelectorAll('input[name="oaPlanAgent"]:checked')].map(x=>x.value);
}
async function saveOpenPlan(btn){
  const done=setBusy(btn,'保存中…');
  try{
    const scope=val('oaPlanScope')||'all';
    const agentRefs=scope==='selected'?_selectedAgentRefs():[];
    const setIds=(val('oaPlanSets')||'').split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    const body={plan_id:val('oaPlanId'),name:val('oaPlanName'),type:val('oaPlanType'),
      scope,agent_refs:agentRefs,set_ids:setIds,profile:val('oaPlanProfile'),
      strategy:{type:val('oaPlanType'),per_set_count:1,prefer_tag:'smoke'}};
    const r=await api('/api/openapi/test-plans',{method:'POST',body:JSON.stringify(body)});
    S.OPEN_CURRENT_PLAN=r.plan_id;S.OPEN_PLAN_AGENTS=agentRefs;_val('oaPlanId',r.plan_id);
    toast('计划已保存');await loadOpenAssets();
  }catch(e){_msg('保存计划失败：'+e.message,true)}finally{done()}
}
function selectOpenPlan(id){
  S.OPEN_CURRENT_PLAN=id;_val('oaPlanId',id);
  const plan=(S.OPEN_PLANS||[]).find(p=>p.plan_id===id)||{};
  _val('oaPlanName',plan.name||'');_val('oaPlanType',plan.type||'smoke');
  _val('oaPlanScope',plan.scope||'all');S.OPEN_PLAN_AGENTS=plan.agent_refs||[];
  onOpenPlanScopeChange();renderOpenUI();
}
async function publishOpenPlan(){
  const id=S.OPEN_CURRENT_PLAN||val('oaPlanId');if(!id){toast('请先保存计划','err');return}
  try{const r=await api('/api/openapi/test-plans/'+encodeURIComponent(id)+'/publish',{method:'POST',body:'{}'});toast('计划已发布 v'+r.version);await loadOpenAssets()}
  catch(e){_msg('发布失败：'+e.message,true)}
}
async function previewOpenPlan(){
  const id=S.OPEN_CURRENT_PLAN||val('oaPlanId');if(!id){toast('请先保存计划','err');return}
  try{
    const r=await api('/api/openapi/test-plans/'+encodeURIComponent(id)+'/preview');
    const el=document.getElementById('oaPlanPreview');if(el){el.style.display='block';el.textContent=JSON.stringify(r,null,2)}
  }catch(e){_msg('预览失败：'+e.message,true)}
}
async function showOpenApiInfo(){
  const id=S.OPEN_CURRENT_PLAN||val('oaPlanId');if(!id){toast('请先保存计划','err');return}
  const info='plan_id: '+id+'\n\nGET  /api/openapi/test-plans\nPOST /api/openapi/test-plans/'+id+'/run\nGET  /api/openapi/test-runs/{run_id}\n\n请求体可为空，或：\n{"request_id":"external-001"}\n\n完成后从 run 结果读取 report_url。';
  _setText('oaApiInfo','<pre class="code">'+esc(info)+'</pre>');
}
export {cancelOpenCases, confirmOpenCases, loadOpenAssets, onOpenAgentChange, onOpenPlanScopeChange,
  parseOpenCases, previewOpenPlan, publishOpenPlan, quickOpenSet, saveOpenPlan, saveOpenSet,
  selectOpenPlan, showOpenApiInfo};
