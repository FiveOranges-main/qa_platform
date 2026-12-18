import { S } from '../lib/state.js?v=6d85ffa1';
import { esc, api, numVal, toast, defaultDims, modeLabel } from '../lib/core.js?v=6d85ffa1';

function isNewProf(){return S.curKey==='__new__'}
function dimRows(dims){
  return dims.map((d,i)=>`<div class="dimrow"><input value="${esc(d[0])}" data-d="0" data-i="${i}" placeholder="key"><input value="${esc(d[1])}" data-d="1" data-i="${i}" placeholder="名称"><input value="${esc(d[2])}" data-d="2" data-i="${i}" placeholder="满分"></div>`).join('');
}
function syncProfMode(){
  const mode=document.getElementById('pmMode').value;
  if(isNewProf())document.getElementById('pmDims').innerHTML=dimRows(defaultDims(mode));
  document.getElementById('pmThresholdBox').style.display=mode==='score'?'block':'none';
  document.getElementById('pmNote').textContent=isNewProf()
    ? '将创建一套新的判卷标准；名称不能和现有标准重复。'
    : '保存后会生成一个新版本，当前已有任务的结果不会改变。';
  document.getElementById('pmSaveBtn').textContent=isNewProf()?'创建判卷标准':'保存为新版本';
  const del=document.getElementById('pmDeleteBtn');if(del)del.style.display=isNewProf()?'none':'inline-flex';
}
function openNewProf(){
  S.curKey='__new__';
  S.PROF[S.curKey]={name:'',version:'v1',scene:'',principle:'',mode:'score',
    dims:defaultDims('score'),threshold:'pass: 85 · conditional: 70',history:[]};
  document.getElementById('pmTitle').textContent='新增判卷标准';
  document.getElementById('pmName').value='';
  document.getElementById('pmVersion').value='v1';
  document.getElementById('pmMode').value='score';
  document.getElementById('pmScene').value='';
  document.getElementById('pmPrinciple').value='';
  document.getElementById('pmPass').value=85;
  document.getElementById('pmConditional').value=70;
  document.getElementById('pmDims').innerHTML=dimRows(defaultDims('score'));
  renderVer();syncProfMode();
  document.getElementById('pmMsg').textContent='';
  document.getElementById('profMask').classList.add('on');
}
function openProf(k){
  S.curKey=k;const p=S.PROF[k];
  const mode=p.mode||(String((p.dims||[])[0]?.[2])==='—'?'binary':'score');
  document.getElementById('pmTitle').textContent='编辑判卷标准 · '+p.name;
  document.getElementById('pmName').value=p.name;
  document.getElementById('pmVersion').value=nextVer(p.version);
  document.getElementById('pmMode').value=mode;
  document.getElementById('pmScene').value=p.scene;
  document.getElementById('pmPrinciple').value=p.principle;
  const passM=String(p.threshold||'').match(/pass\s*:\s*(-?\d+(?:\.\d+)?)/i);
  const condM=String(p.threshold||'').match(/conditional\s*:\s*(-?\d+(?:\.\d+)?)/i);
  document.getElementById('pmPass').value=passM?passM[1]:85;
  document.getElementById('pmConditional').value=condM?condM[1]:70;
  document.getElementById('pmDims').innerHTML=dimRows(p.dims||[]);
  renderVer();syncProfMode();
  const del=document.getElementById('pmDeleteBtn');if(del)del.disabled=Boolean(p.used_by);
  document.getElementById('pmMsg').textContent=p.used_by?('该标准被 '+p.used_by+' 个任务使用，不能删除'):'';
  document.getElementById('profMask').classList.add('on');
}
function editProf(k){openProf(k)}
function closeProf(){document.getElementById('profMask').classList.remove('on')}
async function deleteProf(k){
  const name=k||S.curKey;
  const p=S.PROF[name]||{};
  if(p.used_by){toast('该标准仍被任务使用，不能删除','err');return}
  if(!confirm('确定删除判卷标准 '+name+' 吗？删除后不可恢复。'))return;
  const msg=document.getElementById('pmMsg');
  try{
    const r=await api('/api/profiles/delete',{method:'POST',body:JSON.stringify({name:name})});
    toast('已删除判卷标准 '+r.name);
    closeProf();
    await boot();
  }catch(e){if(msg)msg.textContent='删除失败：'+e.message;toast('删除失败：'+e.message,'err')}
}
function nextVer(v){const m=String(v).match(/v(\d+)/);return 'v'+((m?+m[1]:0)+1)}
function renderVer(){
  const p=S.PROF[S.curKey];const hist=p.history||[];
  document.getElementById('pmVer').innerHTML='<span class="hint">版本历史：</span>'+
    (hist.length?hist.map(h=>`<span class="v ${h[0]===p.version?'cur':''}" title="${esc(h[2]||'')}">${esc(h[0])} · ${esc(h[1]||'')}</span>`).join(''):'<span class="hint">新标准，暂无历史版本</span>');
}
function renderProfileCards(list){
  const el=document.getElementById('profileGrid');if(!el)return;
  el.innerHTML=list.map(p=>{
    const mode=p.verdict_mode||'score';
    S.PROF[p.name]={name:p.name,version:p.version||'',scene:p.scene||'',principle:p.principle||'',mode:mode,
      used_by:p.used_by||0,
      dims:mode==='binary'?defaultDims('binary'):(p.dimensions||[]).map(d=>[d.key,d.name,String(d.max)+(d.min!==undefined?'~'+d.min:'')]),
      threshold:Object.entries(p.thresholds||{}).map(([k,v])=>k+': '+v).join(' · '),
      history:(p.history||[]).map(h=>[h.version,h.used_by?('被 '+h.used_by+' 个任务使用'):'',String(h.sha256||'').slice(0,12)])};
    const hist=(p.history||[]).slice(0,4).map(h=>`<span class="v" title="${esc(h.sha256||'')}">版本 ${esc(h.version)}（${h.used_by||0} 次使用）</span>`).join('');
    return `<div class="prof"><div class="nm">${esc(p.name)} <span class="badge ${mode==='binary'?'b-info':'b-purple'}">${esc(modeLabel(mode))}</span>
      <span style="flex:1"></span><button class="btn ghost" style="padding:5px 11px;font-size:11.5px" onclick="editProf('${esc(p.name)}')">编辑</button>
      <button class="btn ghost" style="padding:5px 11px;font-size:11.5px" ${p.used_by?'disabled title="已被任务使用，不能删除"':''} onclick="deleteProf('${esc(p.name)}')">删除</button></div>
      <div class="desc">${esc(p.scene)}</div><div class="hint">第 ${esc(p.version)} 版 · 已有 ${p.used_by||0} 个任务使用</div>
      <div class="ver" style="margin:8px 0 0">${hist||'<span class="hint">暂无历史版本</span>'}</div></div>`;
  }).join('')||'<div class="muted">暂无判卷标准，点击右上角新增</div>';
  const sel=document.getElementById('ntProfile');
  if(sel){
    const current=sel.value;
    sel.innerHTML=list.filter(p=>p.name&&!p.error).map(p=>`<option value="${esc(p.name)}">${esc(p.name)}（${esc(modeLabel(p.verdict_mode||'score'))}）</option>`).join('');
    if([...sel.options].some(o=>o.value===current))sel.value=current;
    else if(sel.options.length)sel.value=sel.options[0].value;
  }
}
async function saveProf(){
  const isNew=isNewProf();
  const p=S.PROF[S.curKey]||{name:'',version:'v1'};
  const mode=document.getElementById('pmMode').value;
  const name=(isNew?document.getElementById('pmName').value.trim():p.name);
  const dims=[...document.querySelectorAll('#pmDims .dimrow')].map(row=>{
    const get=i=>row.querySelector(`[data-d="${i}"]`).value.trim();
    const d={key:get(0),label:get(1),name:get(1)};
    const raw=get(2);
    if(raw.includes('~')){d.max=0;d.min=-Math.abs(Number(raw.split('~')[1])||10)}
    else if(/^-?\d+(\.\d+)?$/.test(raw)) d.max=Number(raw);
    else d.max=raw;
    return d;
  });
  const passLine=numVal('pmPass',85);
  const conditionalLine=numVal('pmConditional',70);
  const thText='pass: '+passLine+' · conditional: '+conditionalLine;
  const th={pass:passLine,conditional:conditionalLine};
  const payload={name:name,version:document.getElementById('pmVersion').value.trim(),verdict_mode:mode,
    scene:document.getElementById('pmScene').value.trim(),
    principle:document.getElementById('pmPrinciple').value.trim()};
  if(mode==='score'){
    payload.dimensions=dims.map(d=>({key:d.key,name:d.name,max:d.max,...(d.min!==undefined?{min:d.min}:{})}));
    if(Object.keys(th).length)payload.thresholds=th;
  }else{
    payload.verdicts=dims.filter(d=>['pass','fail','not_collected'].includes(d.key)).map(d=>({key:d.key,label:d.label}));
  }
  try{
    const endpoint=isNew?'/api/profiles/create':'/api/profiles';
    const res=await api(endpoint,{method:'POST',body:JSON.stringify(payload)});
    S.PROF[res.name]={name:res.name,version:res.version||'v1',scene:payload.scene,principle:payload.principle,
      mode:mode,dims:mode==='binary'?defaultDims('binary'):dims.map(d=>[d.key,d.name,String(d.max)]),
      threshold:thText,history:[[res.version||'v1','当前',String(res.sha256||'').slice(0,12)]]};
    S.curKey=res.name;
    document.getElementById('pmMsg').textContent=(isNew?'已创建 ':'已保存新版本 ')+res.name+' · '+res.version;
    document.getElementById('pmSaveBtn').textContent='保存为新版本';
    await boot();
  }catch(e){document.getElementById('pmMsg').textContent='保存失败：'+e.message}
};

export {closeProf, deleteProf, dimRows, editProf, isNewProf, nextVer, openNewProf, openProf, renderProfileCards, renderVer, saveProf, syncProfMode};
