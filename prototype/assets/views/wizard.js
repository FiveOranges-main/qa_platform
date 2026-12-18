import { S } from '../lib/state.js?v=b3166f9a';
import { esc, val, numVal, checked, parseJson, api, setBusy, toast, stateLabel } from '../lib/core.js?v=b3166f9a';

function buildPayload(exp){
  const payload={
    mode:exp?'expand_and_run':'run_only',
    title:val('ntTitle'),
    target:{curl_text:val('ntCurl'),cookie_env:'QA_COOKIE'},
    cases:{format:'json',inline:S.CASES_INLINE.slice()},
    profile:(String(val('ntProfile')||'').replace(/\s*\((binary|score)\)\s*$/i,'').trim()||'ontoqa-smoke-binary-v2'),
    execution:{gap_seconds:numVal('exGap',15),fail_limit:numVal('exFail',3),probe_interval:numVal('exProbe',60),auto_judge:checked('exAuto',true)},
    report:{include_diff:true,include_sse_events:true}
  };
  if(exp){
    payload.source={curl_text:val('ntSourceCurl'),cookie_env:'K3_COOKIE',adapter:'k3cloud.json'};
    payload.expansion={target_count:numVal('exTargetCount',50),filter_field_confirmed:checked('exFilterConfirmed',false),require_review:checked('exRequireReview',true),templates:parseJson(val('exTemplatesAdvanced'),[])};
  }
  return payload;
}
async function uploadCasesFile(){
  const input=document.getElementById('ntCasesFile');
  const msg=document.getElementById('ntCasesMsg');
  const file=input&&input.files&&input.files[0];
  if(!file)return;
  msg.textContent='正在解析 '+file.name+' …';
  try{
    const buf=await file.arrayBuffer();
    const bytes=new Uint8Array(buf);
    let binary='';
    for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
    const res=await api('/api/cases/import',{method:'POST',body:JSON.stringify({filename:file.name,content_base64:btoa(binary)})});
    S.CASES_PENDING=res.cases||[];
    S.CASES_PENDING_SUMMARY=res.summary||{};
    S.CASES_PENDING_PREVIEW=res.preview||{};
    S.CASES_INLINE=[];
    S.CASES_SUMMARY=null;
    const pendingSummary=S.CASES_PENDING_SUMMARY;
    const preview=S.CASES_PENDING_PREVIEW;
    const cats=(pendingSummary.categories||[]).join(' / ');
    const critMap={expected:'正向标准',key_checks:'关键值',negative_criteria:'负例标准',gold_verdict:'人工金标',reference_reason:'判定依据'};
    const cols=pendingSummary.criteria_columns||{};
    const crit=Object.keys(cols).map(k=>(critMap[k]||k)+'（'+cols[k]+'）').join(' / ')||'未识别到表内评判标准';
    const source=preview.parse_source==='ai'?'AI 辅助识别':'确定性识别';
    const warnings=(preview.warnings||[]).length?'<br>提示：'+esc((preview.warnings||[]).join('；')):'';
    msg.innerHTML='预览解析 '+S.CASES_PENDING.length+' 条 · '+esc(file.name)+(cats?' · '+esc(cats):'')
      +'<br>识别方式：'+esc(source)+' · 表头行 '+(preview.header_row||pendingSummary.header_row||'—')
      +' · 映射 '+Object.keys(preview.mapping||{}).length+' 列'
      +'<br>评判标准：'+esc(crit)
      +' · 有标准 '+(pendingSummary.table_criteria_count||0)+' 条 / 无标准 '+(pendingSummary.no_criteria_count||0)+' 条'+warnings
      +'<br>请确认后再用于创建任务。';
    const btn=document.getElementById('ntCasesConfirmBtn');if(btn)btn.style.display='inline-block';
    setMode(document.getElementById('seg-exp').classList.contains('on')?'exp':'run');
  }catch(e){
    S.CASES_INLINE=[];S.CASES_SUMMARY=null;S.CASES_PENDING=[];S.CASES_PENDING_SUMMARY=null;S.CASES_PENDING_PREVIEW=null;
    msg.textContent='解析失败：'+e.message;
    const btn=document.getElementById('ntCasesConfirmBtn');if(btn)btn.style.display='none';
    setMode(document.getElementById('seg-exp').classList.contains('on')?'exp':'run');
  }
}
function confirmCasesPreview(){
  const msg=document.getElementById('ntCasesMsg');
  const btn=document.getElementById('ntCasesConfirmBtn');
  if(!S.CASES_PENDING||!S.CASES_PENDING.length){if(msg)msg.textContent='没有可确认的解析结果';return}
  S.CASES_INLINE=S.CASES_PENDING.slice();
  S.CASES_SUMMARY=S.CASES_PENDING_SUMMARY||{};
  if(msg)msg.textContent='已确认使用 '+S.CASES_INLINE.length+' 条用例。';
  if(btn)btn.style.display='none';
  setMode(document.getElementById('seg-exp').classList.contains('on')?'exp':'run');
}
function setWizardStep(n){
  document.querySelectorAll('.wizard-step').forEach(b=>{
    const s=Number(b.dataset.step||0);
    b.classList.toggle('on',s===n);
    b.classList.toggle('done',s<n);
  });
  document.querySelectorAll('.wizard-pane').forEach(p=>p.classList.toggle('on',Number(p.dataset.pane||0)===n));
  const hints={
    1:'第 1 步：先上传测试用例表，并给任务起一个容易识别的名字。',
    2:'第 2 步：粘贴被测网站请求，点击“解析”确认角色助手和登录信息无误。',
    3:'第 3 步：选择判卷标准；执行参数通常保持默认即可。',
    4:'第 4 步：核对摘要。确认无误后创建任务，后台会自动开始执行。'
  };
  const hint=document.getElementById('wizardHint');if(hint)hint.textContent=hints[n]||'';
  window.scrollTo(0,0);
  if(n===4&&typeof setMode==='function')setMode(document.getElementById('seg-exp').classList.contains('on')?'exp':'run');
}
function setMode(m){
  const exp=m==='exp';
  document.getElementById('seg-run').classList.toggle('on',!exp);
  document.getElementById('seg-exp').classList.toggle('on',exp);
  document.getElementById('f-src').style.display=exp?'block':'none';
  document.getElementById('f-exp').style.display=exp?'block':'none';
  const preview=buildPayload(exp);
  const plain=[
    '执行方式：'+(exp?'先拓展再执行':'直接执行'),
    '判卷标准：'+esc(preview.profile),
    '测试用例：'+S.CASES_INLINE.length+' 条',
    '自动判读：'+(preview.execution.auto_judge?'开启':'关闭'),
    '每题间隔：'+preview.execution.gap_seconds+' 秒'
  ];
  if(exp)plain.push('目标题数：'+preview.expansion.target_count,'人工审核：'+(preview.expansion.require_review?'需要':'不需要'));
  const plainEl=document.getElementById('payloadPlain');
  if(plainEl)plainEl.innerHTML=plain.map(x=>'<div>'+x+'</div>').join('');
  if(preview.target&&preview.target.curl_text)preview.target.curl_text='<已隐藏，提交时由后端解析>';
  if(preview.source&&preview.source.curl_text)preview.source.curl_text='<已隐藏，提交时由后端解析>';
  if(preview.cases&&preview.cases.inline)preview.cases.inline='<'+S.CASES_INLINE.length+' 条，来自 Excel>';
  document.getElementById('payload').textContent=JSON.stringify(preview,null,2);
}
function getCreateRequestId(){
  if(S.CREATE_REQUEST_ID)return S.CREATE_REQUEST_ID;
  try{S.CREATE_REQUEST_ID=sessionStorage.getItem('qa_create_request_id')||''}catch(e){}
  if(!S.CREATE_REQUEST_ID){
    S.CREATE_REQUEST_ID=(window.crypto&&crypto.randomUUID)?crypto.randomUUID():('r-'+Date.now()+'-'+Math.random().toString(36).slice(2));
    try{sessionStorage.setItem('qa_create_request_id',S.CREATE_REQUEST_ID)}catch(e){}
  }
  return S.CREATE_REQUEST_ID;
}
function clearCreateRequestId(){
  S.CREATE_REQUEST_ID='';
  try{sessionStorage.removeItem('qa_create_request_id')}catch(e){}
}
async function createTask(){
  if(S.CREATING)return;
  const msg=document.getElementById('ntMsg');
  const btn=document.getElementById('ntCreateBtn');
  if(!S.CASES_INLINE.length){msg.textContent='请先上传 Excel 测试用例集';return}
  S.CREATING=true;
  if(btn){btn.disabled=true;btn.textContent='创建中…'}
  try{
    const exp=document.getElementById('seg-exp').classList.contains('on');
    const payload=buildPayload(exp);
    payload.request_id=getCreateRequestId();
    const res=await api('/api/tasks',{method:'POST',body:JSON.stringify(payload)});
    const cookies=(res.credentials||[]).reduce((n,c)=>n+(c.cookie_count||0),0);
    if(res.existing&&res.duplicate_request){
      msg.textContent='检测到重复提交，已打开原任务。';
      toast('该任务已创建，已为你打开原任务');
    }else{
      msg.textContent='已创建任务 '+esc(res.title||payload.title)+' · 当前'+stateLabel(res.state)+(cookies?' · 已保存登录信息（'+cookies+' 项）':'');
      toast('任务已创建：'+(res.title||payload.title));
    }
    clearCreateRequestId();
    await boot();
    if(res.task_id)await openTaskDetail(res.task_id);
  }catch(e){msg.textContent='创建失败：'+e.message}
  finally{S.CREATING=false;if(btn){btn.disabled=false;btn.textContent='创建任务'}}
}

export {buildPayload, clearCreateRequestId, confirmCasesPreview, createTask, getCreateRequestId, setMode, setWizardStep, uploadCasesFile};
