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
    if(!S.OPEN_CURRENT_AGENT||!agents.some(a=>a.agent_id===S.OPEN_CURRENT_AGENT)){
      S.OPEN_CURRENT_AGENT=agents[0]?.agent_id||'';
    }
    renderOpenUI();
    _msg('开放测试配置已加载 · 共 '+agents.length+' 个 Agent / '+sets.length+' 个测试集 / '+plans.length+' 个计划');
  }catch(e){_msg('加载失败：'+e.message,true)}
}

function renderOpenUI(){
  const agents=S.OPEN_AGENTS||[], sets=S.OPEN_SETS||[], plans=S.OPEN_PLANS||[];
  const current=S.OPEN_CURRENT_AGENT||'';
  _setText('oaCurrentAgent',_opts(agents.map(a=>({value:a.agent_id,label:a.name})),current,'请选择 Agent'));
  const agent=agents.find(a=>a.agent_id===current)||{};
  const agentSets=sets.filter(s=>s.agent_id===current);
  const agentPlans=plans.filter(p=>p.agent_id===current);
  const payload=agent.payload||{};
  const transport=payload.transport||'browser_curl';
  const configured=transport==='personal_agent_api'
    ?Boolean(payload.api?.base_url&&payload.api?.principal_ref)
    :Boolean(payload.target?.curl_file);
  _setText('oaAgentChecklist',(configured?'✅ ':'❌ ')
    +(transport==='personal_agent_api'?'正式 API 配置':'被测 cURL')
    +' · '+agentSets.length+' 个测试集 · '+agentPlans.length+' 个计划');

  let next='';
  if(!current)next='先新建或选择一个 Agent。';
  else if(!configured)next='第 1 步：完善当前 Agent 的接入配置。';
  else if(!agentSets.length)next='第 2 步：建立至少一个功能域标准测试集。';
  else if(agentSets.some(s=>!S.OPEN_CASE_COUNTS[s.set_id]))next='第 3 步：给未就绪的测试集上传 Excel 用例。';
  else if(!agentPlans.length)next='第 4 步：配置并保存一个测试计划。';
  else if(!agentPlans.some(p=>p.status==='enabled'))next='第 4 步：预览用例后发布测试计划。';
  else next='配置完成。可在第 5 步查看外部平台调用信息。';
  _setText('oaNextStep',next);

  _val('oaAgentName',agent.name||'');
  _val('oaAssistantRef',agent.assistant_ref||payload.api?.assistant_ref||'');
  _val('oaSuggestedSets',(payload.suggested_sets||[]).join('\n'));
  setOpenAgentTransport(transport,true);
  _val('oaCurlText','');
  _val('oaApiBaseUrl',payload.api?.base_url||'');
  _val('oaApiPrincipal',payload.api?.principal_ref||'');
  _val('oaApiIssuer',payload.api?.identity_issuer||'');
  _val('oaApiSubject',payload.api?.identity_subject||'');
  _val('oaApiClientIdEnv',payload.api?.client_id_env||'PA_CLIENT_ID');
  _val('oaApiClientSecretEnv',payload.api?.client_secret_env||'PA_CLIENT_SECRET');
  _val('oaApiSubjectTokenEnv',payload.api?.subject_token_env||'PA_SUBJECT_TOKEN');

  const suggested=payload.suggested_sets||[];
  const existingNames=new Set(agentSets.map(s=>s.name));
  _setText('oaQuickSets',suggested.length?suggested.map(name=>{
    const exists=existingNames.has(name);
    return `<button class="btn ghost" ${exists?'disabled title="已创建"':''} onclick="quickOpenSet('${esc(name).replace(/'/g,"\\'")}')">${esc(name)}${exists?'（已建）':''}</button>`;
  }).join(' '):'当前 Agent 尚未配置推荐测试集，可在第 1 步填写。');

  _setText('oaCaseSet',_opts(agentSets.map(s=>({value:s.set_id,label:s.name})),'','请选择测试集'));
  _setText('oaSets',agentSets.length?agentSets.map(s=>{
    const n=S.OPEN_CASE_COUNTS[s.set_id]||0;
    return `<div class="hint">${esc(s.name)} · <b>${n}</b> 条用例 · ${n?'已就绪':'未上传用例'}</div>`;
  }).join(''):'当前 Agent 还没有测试集。');

  const profileNames=[...new Set((S.OPEN_PROFILES||[]).map(p=>p.name||p).filter(Boolean))];
  const currentPlan=agentPlans.find(p=>p.plan_id===S.OPEN_CURRENT_PLAN)||{};
  const currentProfile=currentPlan.profile||'customer-faq-v5';
  if(!profileNames.includes(currentProfile))profileNames.unshift(currentProfile);
  _setText('oaPlanProfile',_opts(profileNames.map(p=>({value:p,label:p})),currentProfile));

  const checked=new Set((S.OPEN_PLAN_SETS&&S.OPEN_PLAN_SETS[current])||[]);
  _setText('oaPlanSetList',agentSets.length?agentSets.map(s=>{
    const n=S.OPEN_CASE_COUNTS[s.set_id]||0;
    return `<label class="review-item"><input type="checkbox" name="oaPlanSet" value="${esc(s.set_id)}" ${checked.has(s.set_id)?'checked':''}><span>${esc(s.name)} · ${n} 条</span></label>`;
  }).join(''):'请先建立测试集。');

  _setText('oaPlans',agentPlans.length?agentPlans.map(p=>
    `<div class="hint">${esc(p.name)} · ${esc(p.plan_id)} · ${esc(p.type)} · v${esc(p.version)} · ${esc(p.status)} <button class="btn ghost" onclick="selectOpenPlan('${esc(p.plan_id)}')">选择</button></div>`
  ).join(''):'当前 Agent 还没有测试计划。');
}

function onOpenAgentChange(id){
  S.OPEN_CURRENT_AGENT=id;S.OPEN_CURRENT_PLAN='';S.OPEN_PLAN_SETS={};renderOpenUI();
}
function newOpenAgent(){
  S.OPEN_CURRENT_AGENT='';S.OPEN_CURRENT_PLAN='';S.OPEN_PLAN_SETS={};
  _setText('oaCurrentAgent',_opts([], '', '请选择 Agent'));
  _val('oaAgentName','');_val('oaAssistantRef','');_val('oaCurlText','');_val('oaSuggestedSets','');
  _setText('oaQuickSets','新建 Agent 并配置推荐测试集后显示。');
  _setText('oaNextStep','先填写 Agent 名称并保存。');
  setOpenAgentTransport('browser_curl',true);
}
function setOpenAgentTransport(kind,silent=false){
  const apiMode=kind==='personal_agent_api';
  const b=document.getElementById('oaTransportBrowser'),a=document.getElementById('oaTransportApi');
  if(b)b.classList.toggle('on',!apiMode);
  if(a)a.classList.toggle('on',apiMode);
  const details=document.getElementById('oaApiDetails');if(details)details.open=apiMode;
  _show('oaBrowserConfig',!apiMode);_show('oaApiConfig',apiMode);
  if(!silent)S.OPEN_AGENT_TRANSPORT=kind;
}
function quickOpenSet(name){_val('oaSetName',name);}

async function saveOpenAgent(btn){
  const done=setBusy(btn,'保存中…');
  try{
    const transport=(document.getElementById('oaTransportApi')?.classList.contains('on'))?'personal_agent_api':'browser_curl';
    const body={agent_id:S.OPEN_CURRENT_AGENT||'',name:val('oaAgentName'),assistant_ref:val('oaAssistantRef'),
      transport,suggested_sets:val('oaSuggestedSets')};
    if(transport==='browser_curl'){
      const curl=val('oaCurlText');if(curl)body.curl_text=curl;
    }else{
      body.api_base_url=val('oaApiBaseUrl');body.api_principal_ref=val('oaApiPrincipal');
      body.api_identity_issuer=val('oaApiIssuer');body.api_identity_subject=val('oaApiSubject');
      body.api_client_id_env=val('oaApiClientIdEnv');body.api_client_secret_env=val('oaApiClientSecretEnv');
      body.api_subject_token_env=val('oaApiSubjectTokenEnv');
    }
    const r=await api('/api/openapi/agents',{method:'POST',body:JSON.stringify(body)});
    S.OPEN_CURRENT_AGENT=r.agent_id;toast('Agent 已保存');await loadOpenAssets();
  }catch(e){_msg('保存 Agent 失败：'+e.message,true)}finally{done()}
}
async function saveOpenSet(btn){
  const done=setBusy(btn,'保存中…');
  try{
    if(!S.OPEN_CURRENT_AGENT)throw new Error('请先选择或新建 Agent');
    await api('/api/openapi/test-sets',{method:'POST',body:JSON.stringify({
      agent_id:S.OPEN_CURRENT_AGENT,name:val('oaSetName'),description:val('oaSetDesc')})});
    toast('测试集已保存');await loadOpenAssets();
  }catch(e){_msg('保存测试集失败：'+e.message,true)}finally{done()}
}
async function uploadOpenCases(){
  const input=document.getElementById('oaCasesFile'),file=input&&input.files&&input.files[0];
  const msg=document.getElementById('oaCasesMsg');const setId=val('oaCaseSet');
  if(!setId){if(msg)msg.textContent='请先选择测试集';return}
  if(!file){if(msg)msg.textContent='请先选择 Excel';return}
  if(msg)msg.textContent='解析中…';
  try{
    const buf=await file.arrayBuffer();const bytes=new Uint8Array(buf);let binary='';
    for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
    const parsed=await api('/api/cases/import',{method:'POST',body:JSON.stringify({filename:file.name,content_base64:btoa(binary)})});
    S.OPEN_PENDING_CASES=parsed.cases||[];S.OPEN_PENDING_SET=setId;
    if(msg)msg.textContent='解析到 '+S.OPEN_PENDING_CASES.length+' 条，请确认导入';
    _setText('oaCasesPreview','<pre class="code">'+esc(JSON.stringify(S.OPEN_PENDING_CASES.slice(0,5),null,2))+'</pre>');
    _show('oaImportConfirmBtn',true);
  }catch(e){if(msg)msg.textContent='解析失败：'+e.message;_msg('解析 Excel 失败：'+e.message,true)}
}
async function confirmOpenCases(){
  const msg=document.getElementById('oaCasesMsg');
  if(!S.OPEN_PENDING_CASES||!S.OPEN_PENDING_SET){if(msg)msg.textContent='没有可确认的用例';return}
  try{
    const r=await api('/api/openapi/test-sets/'+encodeURIComponent(S.OPEN_PENDING_SET)+'/cases',{method:'POST',body:JSON.stringify({cases:S.OPEN_PENDING_CASES})});
    S.OPEN_PENDING_CASES=null;_show('oaImportConfirmBtn',false);
    if(msg)msg.textContent='已导入 '+r.imported+' 条';toast('用例已导入');await loadOpenAssets();
  }catch(e){if(msg)msg.textContent='导入失败：'+e.message;_msg('导入失败：'+e.message,true)}
}
function _selectedPlanSets(){
  return [...document.querySelectorAll('input[name="oaPlanSet"]:checked')].map(x=>x.value);
}
async function saveOpenPlan(btn){
  const done=setBusy(btn,'保存中…');
  try{
    if(!S.OPEN_CURRENT_AGENT)throw new Error('请先选择 Agent');
    const setIds=_selectedPlanSets();
    const body={plan_id:(S.OPEN_CURRENT_PLAN||val('oaPlanId')),name:val('oaPlanName'),agent_id:S.OPEN_CURRENT_AGENT,
      type:val('oaPlanType'),set_ids:setIds,profile:val('oaPlanProfile'),
      strategy:{type:val('oaPlanType'),per_set_count:1,prefer_tag:'smoke'}};
    const r=await api('/api/openapi/test-plans',{method:'POST',body:JSON.stringify(body)});
    S.OPEN_CURRENT_PLAN=r.plan_id;_val('oaPlanId',r.plan_id);
    if(!S.OPEN_PLAN_SETS)S.OPEN_PLAN_SETS={};S.OPEN_PLAN_SETS[S.OPEN_CURRENT_AGENT]=setIds;
    toast('计划已保存');await loadOpenAssets();
  }catch(e){_msg('保存计划失败：'+e.message,true)}finally{done()}
}
function selectOpenPlan(id){
  S.OPEN_CURRENT_PLAN=id;_val('oaPlanId',id);
  const plan=(S.OPEN_PLANS||[]).find(p=>p.plan_id===id)||{};
  _val('oaPlanName',plan.name||'');_val('oaPlanType',plan.type||'smoke');
  if(plan.profile)_val('oaPlanProfile',plan.profile);
  if(plan.agent_id!==S.OPEN_CURRENT_AGENT){S.OPEN_CURRENT_AGENT=plan.agent_id;loadOpenAssets()}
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
export {confirmOpenCases, loadOpenAssets, newOpenAgent, onOpenAgentChange, previewOpenPlan,
  publishOpenPlan, quickOpenSet, saveOpenAgent, saveOpenPlan, saveOpenSet,
  setOpenAgentTransport, showOpenApiInfo, uploadOpenCases};
