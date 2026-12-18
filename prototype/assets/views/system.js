import { S } from '../lib/state.js?v=b3166f9a';
import { api, esc, setBusy, toast, isAdmin, getSessionToken } from '../lib/core.js?v=b3166f9a';
import { renderPager } from '../lib/pager.js?v=b3166f9a';

const ROLE_LABELS = {admin: '管理员', tester: '测试员', viewer: '只读用户'};

function roleLabel(role){
  return ROLE_LABELS[role] || role || '—';
}

function detailText(detail){
  if(!detail)return '—';
  const parts=[];
  for(const [key,value] of Object.entries(detail)){
    if(value===undefined||value===null||value==='')continue;
    if(key==='username')parts.push('用户 '+value);
    else if(key==='ids')parts.push('任务 '+(Array.isArray(value)?value.length:0)+' 个');
    else if(key==='action')parts.push('操作 '+value);
    else if(key==='name')parts.push('名称 '+value);
    else parts.push(key+'='+(typeof value==='object'?JSON.stringify(value):value));
  }
  return parts.join(' · ')||'—';
}

function renderAuth(auth){
  S.AUTH = auth || null;
  const user = (auth || {}).user || {};
  const label = user.name || (user.username ? (user.username + ' · ' + roleLabel(user.role)) : '本机用户');
  const badge = document.getElementById('currentUser');
  if(badge)badge.textContent = label;
  document.querySelectorAll('[data-v="system"]').forEach(el=>{
    el.style.display = isAdmin() ? '' : 'none';
  });
  const logout = document.getElementById('loginLogoutBtn');
  if(logout)logout.style.display = user.username ? '' : 'none';
}

function renderSystem(){
  const body = document.getElementById('systemBody');
  if(!body)return;
  if(!isAdmin()){
    body.innerHTML='<div class="muted">当前账号没有管理权限，只能查看任务和报告。</div>';
    return;
  }
  const auth=S.AUTH||{},user=auth.user||{};
  const users=(S.USERS||[]).map(u=>`<tr>
    <td class="mono" data-label="用户名">${esc(u.username)}</td>
    <td data-label="角色">${esc(roleLabel(u.role))}</td>
    <td class="hint" data-label="创建时间">${esc(u.created_at||'')}</td>
    <td data-label="调整角色">
      <select onchange="setUserRole('${esc(u.username)}',this.value)">
        ${Object.entries(ROLE_LABELS).map(([k,v])=>`<option value="${k}" ${k===u.role?'selected':''}>${v}</option>`).join('')}
      </select>
    </td>
    <td data-label="操作"><div class="action-cell">
      <button class="btn ghost" onclick="resetUserPassword('${esc(u.username)}')">重置密码</button>
      <button class="btn ghost" onclick="deleteUser('${esc(u.username)}')">删除</button>
    </div></td></tr>`).join('')||'<tr><td colspan="5" class="muted">暂无用户，当前为本机匿名管理模式。</td></tr>';
  const auditData=S.AUDIT||{};
  const auditRows=Array.isArray(auditData)?auditData:(auditData.items||[]);
  const audit=auditRows.map(a=>`<tr>
    <td class="mono" data-label="时间">${esc(a.time)}</td>
    <td data-label="操作人">${esc(a.actor)}</td>
    <td data-label="角色">${esc(roleLabel(a.role))}</td>
    <td data-label="接口">${esc(a.method)} ${esc(a.path)}</td>
    <td class="mono" data-label="状态">${esc(a.status)}</td>
    <td data-label="摘要"><span class="audit-detail">${esc(detailText(a.detail))}</span></td></tr>`).join('')||'<tr><td colspan="6" class="muted">暂无审计记录。</td></tr>';
  body.innerHTML=`
    <div class="kpi-strip">
      <div class="kpi"><b>${esc(user.username||'本机')}</b><span>当前身份</span></div>
      <div class="kpi"><b>${esc(roleLabel(user.role))}</b><span>当前角色</span></div>
      <div class="kpi"><b>${(S.USERS||[]).length}</b><span>本地用户</span></div>
      <div class="kpi"><b>${auditRows.length}</b><span>本页审计</span></div>
    </div>
    <div class="card">
      <h3>本地用户</h3>
      <div class="hint">首次创建用户时强制为管理员；创建用户后，本机匿名访问自动关闭。</div>
      <div class="toolbar" style="margin-top:10px">
        <input id="suUsername" placeholder="用户名">
        <input id="suPassword" type="password" placeholder="密码（至少 8 位）">
        <select id="suRole">${Object.entries(ROLE_LABELS).map(([k,v])=>`<option value="${k}" ${k==='tester'?'selected':''}>${v}</option>`).join('')}</select>
        <button class="btn" onclick="createUser()">新增用户</button>
      </div>
      <div class="system-table-wrap"><table class="system-table system-table-users"><thead><tr><th>用户名</th><th>角色</th><th>创建时间</th><th>调整角色</th><th>操作</th></tr></thead><tbody>${users}</tbody></table></div>
    </div>
    <div class="card">
      <div class="page-head"><h3 style="margin:0">操作审计</h3><div class="sp"></div><button class="btn ghost" onclick="refreshSystem()">刷新</button></div>
      <div class="system-table-wrap"><table class="system-table system-table-audit"><thead><tr><th>时间</th><th>操作人</th><th>角色</th><th>接口</th><th>状态</th><th>摘要</th></tr></thead><tbody>${audit}</tbody></table></div>
      <div class="pager" id="auditPager"></div>
    </div>`;
  const auditInfo=Array.isArray(auditData)
    ?{page:1,totalPages:1,total:auditData.length}
    :{page:Number(auditData.page||1),totalPages:Number(auditData.pages||1),total:Number(auditData.total||0)};
  renderPager('auditPager',auditInfo,{view:'audit',sizes:[10,20,50],sizeAction:'setAuditPageSize(this.value)'});
}

async function refreshSystem(){
  if(!isAdmin()){renderSystem();return}
  try{
    const [users,audit]=await Promise.all([
      api('/api/users'),
      api('/api/audit?page='+S.PAGE.audit.page+'&size='+S.PAGE.audit.size)
    ]);
    S.USERS=users||[];S.AUDIT=audit||[];
    renderSystem();
  }catch(e){toast('加载权限数据失败：'+e.message,'err')}
}

async function loginUser(){
  const btn=document.getElementById('loginBtn'),done=setBusy(btn,'登录中…');
  try{
    const username=String(document.getElementById('loginUser').value||'').trim();
    const password=document.getElementById('loginPass').value||'';
    const r=await api('/api/login',{method:'POST',body:JSON.stringify({username:username,password:password})});
    if(r.token)localStorage.setItem('qa_session_token',r.token);
    toast('已登录：'+r.user.username);
    closeTokenModal();
    await boot();
  }catch(e){toast('登录失败：'+e.message,'err')}finally{done()}
}

async function logoutUser(){
  try{
    await api('/api/logout',{method:'POST',body:'{}'});
  }catch(e){}
  try{localStorage.removeItem('qa_session_token')}catch(e){}
  toast('已退出登录');
  closeTokenModal();
  await boot();
}

async function createUser(){
  const username=String(document.getElementById('suUsername')?.value||'').trim();
  const password=document.getElementById('suPassword')?.value||'';
  const role=document.getElementById('suRole')?.value||'tester';
  try{
    await api('/api/users/create',{method:'POST',body:JSON.stringify({username:username,password:password,role:role})});
    toast('已创建用户 '+username+'，请用该账号登录');
    await boot();
    if(isAdmin())await refreshSystem();
  }catch(e){toast('创建失败：'+e.message,'err')}
}

async function setUserRole(username,role){
  try{
    await api('/api/users/'+encodeURIComponent(username)+'/role',{method:'POST',body:JSON.stringify({role:role})});
    toast('已调整 '+username+' 的角色');
    await boot();await refreshSystem();
  }catch(e){toast('调整失败：'+e.message,'err')}
}

async function resetUserPassword(username){
  const password=prompt('为 '+username+' 设置新密码（至少 8 位）：');
  if(!password)return;
  try{
    await api('/api/users/'+encodeURIComponent(username)+'/password',{method:'POST',body:JSON.stringify({password:password})});
    toast('已重置 '+username+' 的密码');
  }catch(e){toast('重置失败：'+e.message,'err')}
}

async function deleteUser(username){
  if(!confirm('确定删除用户 '+username+' 吗？'))return;
  try{
    await api('/api/users/'+encodeURIComponent(username)+'/delete',{method:'POST',body:'{}'});
    toast('已删除用户 '+username);
    await boot();await refreshSystem();
  }catch(e){toast('删除失败：'+e.message,'err')}
}

export {renderAuth, renderSystem, refreshSystem, loginUser, logoutUser, createUser, setUserRole, resetUserPassword, deleteUser, roleLabel};
