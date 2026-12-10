import { S } from '../lib/state.js';
import { esc, reportUrl } from '../lib/core.js';
import { paginate, renderPager } from '../lib/pager.js';

function renderReports(tasks){
  const el=document.getElementById('reportList');if(!el)return;
  const done=(tasks||[]).filter(t=>!t.deleted_at&&!t.archived_at&&t.state==='DONE')
    .sort((a,b)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
  const page=paginate(done,S.PAGE.reports);
  el.innerHTML=page.items.map(t=>`<div class="rpt"><div class="ic">▤</div>
    <div class="info"><b>${esc(t.title)}</b><div>判卷标准：${esc(t.profile)} · 通过 ${t.passed}/${t.case_count}</div></div>
    <div class="acts"><a class="btn ghost" href="${reportUrl(t.task_id)}" target="_blank">打开报告</a>
    <a class="btn" href="${reportUrl(t.task_id,true)}" download>下载报告</a></div></div>`).join('');
  if(!page.items.length)el.innerHTML='<div class="muted">暂无已完成报告。任务跑完后会自动出现在这里。</div>';
  renderPager('reportPager',page,{view:'reports',sizes:[5,10,20]});
}

export {renderReports};
