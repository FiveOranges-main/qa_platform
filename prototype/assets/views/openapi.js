import { S } from '../lib/state.js?v=b3166f9a';
import { esc, val, api, toast, setBusy } from '../lib/core.js?v=b3166f9a';

function _msg(text, bad=false){
  const el=document.getElementById('openapiMsg');
  if(el){el.textContent=text;el.className='status-banner'+(bad?' bad':'');}
}
function _opts(list, selected=''){
  return (list||[]).map(x=>`<option value="${esc(x.value)}" ${x.value===selected?'selected':''}>${esc(x.label)}</option>`).join('');
}
async function loadOpenAssets(){
  try{
    const [agents, sets, plans]=await Promise.all([
      api('/api/openapi/agents'),
      api('/api/openapi/test-sets'),
      api('/api/openapi/test-plans?all=1'),
    ]);
    S.OPEN_AGENTS=agents||[];S.OPEN_SETS=sets||[];S.OPEN_PLANS=plans||[];
    const agentOpts=_opts(agents.map(a=>({value:a.agent_id,label:a.name})));
    const setOpts=_opts(sets.map(s=>({value:s.set_id,label:(s.name+' · '+(s.agent_id||''))})));

    const selA=document.getElementById('oaSetAgent');if(selA)selA.innerHTML=agentOpts;
    const selC=document.getElementById('oaCaseSet');if(selC)selC.innerHTML=setOpts;
    const selP=document.getElementById('oaPlanAgent');if(selP)selP.innerHTML=agentOpts;

    const ag=document.getElementById('oaAgents');
    if(ag)ag.innerHTML=agents.length?agents.map(a=>`<div class="hint">${esc(a.name)} · ${esc(a.agent_id)} · ${esc(a.assistant_ref||'—')}</div>`).join(''):'暂无 Agent';
    const st=document.getElementById('oaSets');
    if(st)st.innerHTML=sets.length?sets.map(s=>`<div class="hint">${esc(s.name)} · ${esc(s.set_id)} · Agent ${esc(s.agent_id)} · v${esc(s.version||1)}</div>`).join(''):'暂无标准测试集';
    const pl=document.getElementById('oaPlans');
    if(pl)pl.innerHTML=plans.length?plans.map(p=>`<div class="hint">${esc(p.name)} · ${esc(p.plan_id)} · ${esc(p.type)} · v${esc(p.version||1)} · ${esc(p.status)}</div>`).join(''):'暂无测试计划';
    _msg('开放测试资产已加载');
  }catch(e){_msg('加载失败：'+e.message,true)}
}
async function saveOpenAgent(btn){
  const done=setBusy(btn,'保存中…');
  try{
    const r=await api('/api/openapi/agents',{method:'POST',body:JSON.stringify({
      agent_id:val('oaAgentId'),name:val('oaAgentName'),assistant_ref:val('oaAssistantRef')
    })});
    toast('Agent 已保存：'+r.agent_id);await loadOpenAssets();
  }catch(e){_msg('保存 Agent 失败：'+e.message,true)}finally{done()}
}
async function saveOpenSet(btn){
  const done=setBusy(btn,'保存中…');
  try{
    const r=await api('/api/openapi/test-sets',{method:'POST',body:JSON.stringify({
      agent_id:val('oaSetAgent'),name:val('oaSetName'),description:val('oaSetDesc')
    })});
    toast('测试集已保存：'+r.set_id);await loadOpenAssets();
  }catch(e){_msg('保存测试集失败：'+e.message,true)}finally{done()}
}
async function uploadOpenCases(){
  const input=document.getElementById('oaCasesFile');const file=input&&input.files&&input.files[0];
  const msg=document.getElementById('oaCasesMsg');if(!file){if(msg)msg.textContent='请先选择 Excel';return}
  const setId=val('oaCaseSet');if(!setId){if(msg)msg.textContent='请先选择测试集';return}
  if(msg)msg.textContent='解析中…';
  try{
    const buf=await file.arrayBuffer();const bytes=new Uint8Array(buf);let binary='';
    for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
    const parsed=await api('/api/cases/import',{method:'POST',body:JSON.stringify({filename:file.name,content_base64:btoa(binary)})});
    const r=await api('/api/openapi/test-sets/'+encodeURIComponent(setId)+'/cases',{method:'POST',body:JSON.stringify({cases:parsed.cases||[]})});
    if(msg)msg.textContent='已导入 '+r.imported+' 条';
    toast('用例已导入');await loadOpenAssets();
  }catch(e){if(msg)msg.textContent='导入失败：'+e.message;_msg('导入用例失败：'+e.message,true)}
}
async function saveOpenPlan(btn){
  const done=setBusy(btn,'保存中…');
  try{
    const setIds=(val('oaPlanSets')||'').split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    const r=await api('/api/openapi/test-plans',{method:'POST',body:JSON.stringify({
      plan_id:val('oaPlanId'),name:val('oaPlanName'),agent_id:val('oaPlanAgent'),
      type:val('oaPlanType'),set_ids:setIds,profile:val('oaPlanProfile'),
      strategy:{type:val('oaPlanType'),per_set_count:1,prefer_tag:'smoke'}
    })});
    document.getElementById('oaPlanId').value=r.plan_id;
    toast('计划已保存：'+r.plan_id);await loadOpenAssets();
  }catch(e){_msg('保存计划失败：'+e.message,true)}finally{done()}
}
async function publishOpenPlan(){
  const id=val('oaPlanId');if(!id){toast('请先保存计划','err');return}
  try{const r=await api('/api/openapi/test-plans/'+encodeURIComponent(id)+'/publish',{method:'POST',body:'{}'});toast('计划已发布 v'+r.version);await loadOpenAssets()}
  catch(e){_msg('发布失败：'+e.message,true)}
}
async function previewOpenPlan(){
  const id=val('oaPlanId');if(!id){toast('请先保存计划','err');return}
  try{
    const r=await api('/api/openapi/test-plans/'+encodeURIComponent(id)+'/preview');
    const el=document.getElementById('oaPlanPreview');if(el){el.style.display='block';el.textContent=JSON.stringify(r,null,2)}
  }catch(e){_msg('预览失败：'+e.message,true)}
}
export {loadOpenAssets, previewOpenPlan, publishOpenPlan, saveOpenAgent, saveOpenPlan, saveOpenSet, uploadOpenCases};
