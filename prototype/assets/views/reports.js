import { S } from '../lib/state.js';
import { esc } from '../lib/core.js';
import { paginate, renderPager } from '../lib/pager.js';

function reportLink(item,download){
  const q=download?'&download=1':'';
  return '/reports/'+encodeURIComponent(item.publication_id)+'/report?t='+encodeURIComponent(String(item.published_at||''))+q;
}
function renderReports(pubs){
  const el=document.getElementById('reportList');if(!el)return;
  const list=(pubs||[]).filter(x=>!x.revoked_at)
    .sort((a,b)=>String(b.published_at||'').localeCompare(String(a.published_at||'')));
  const page=paginate(list,S.PAGE.reports);
  el.innerHTML=page.items.map(t=>`<div class="rpt"><div class="ic">▤</div>
    <div class="info"><b>${esc(t.title||t.task_id)}</b><div>判卷标准：${esc(t.profile)} · 通过率 ${esc(t.pass_rate)} · ${esc(t.case_count)} 题 · 发布人 ${esc(t.publisher||'')}</div></div>
    <div class="acts"><a class="btn ghost" href="${reportLink(t,false)}" target="_blank">打开报告</a>
    <a class="btn" href="${reportLink(t,true)}" download>下载报告</a></div></div>`).join('');
  if(!page.items.length)el.innerHTML='<div class="muted">暂无已发布报告。请在已完成任务详情中发布。</div>';
  renderPager('reportPager',page,{view:'reports',sizes:[5,10,20]});
}

export {renderReports};
