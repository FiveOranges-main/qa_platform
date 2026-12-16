// 通用前端分页：只做切片和控件渲染，不依赖具体视图。
const PREF_KEY='qa_platform_pagination_v1';
export function loadPagerPrefs(){
  try{return JSON.parse(localStorage.getItem(PREF_KEY)||'{}')}catch(e){return {}}
}
export function savePagerPrefs(prefs){
  try{localStorage.setItem(PREF_KEY,JSON.stringify(prefs||{}))}catch(e){}
}
export function paginate(list, state){
  const rows=Array.isArray(list)?list:[];
  const size=Math.max(1,parseInt(state.size,10)||10);
  const total=rows.length;
  const totalPages=Math.max(1,Math.ceil(total/size));
  const page=Math.min(Math.max(1,parseInt(state.page,10)||1),totalPages);
  state.page=page;state.size=size;
  return {items:rows.slice((page-1)*size,page*size),page,size,total,totalPages};
}

function pageNumbers(page,total){
  if(total<=7)return Array.from({length:total},(_,i)=>i+1);
  const set=new Set([1,total,page-1,page,page+1]);
  const nums=[...set].filter(n=>n>=1&&n<=total).sort((a,b)=>a-b);
  const out=[];let prev=0;
  for(const n of nums){
    if(prev&&n-prev>1)out.push('…');
    out.push(n);prev=n;
  }
  return out;
}

export function renderPager(containerId,info,options){
  const el=document.getElementById(containerId);if(!el)return;
  const opt=options||{};
  const view=opt.view||'';
  const sizes=Array.isArray(opt.sizes)?opt.sizes:null;
  const compact=Boolean(opt.compact);
  if(!info.total){
    el.innerHTML='<div class="pager-info">共 0 条</div>';
    return;
  }
  const go=view?`setPagerPage('${view}',`:null;
  const buttons=compact
    ? `<button type="button" ${info.page<=1?'disabled':''} onclick="${go}${info.page-1})">上一页</button>
       <span class="pager-current">第 ${info.page} / ${info.totalPages} 页</span>
       <button type="button" ${info.page>=info.totalPages?'disabled':''} onclick="${go}${info.page+1})">下一页</button>`
    : `<button type="button" ${info.page<=1?'disabled':''} onclick="${go}1)">首页</button>
       <button type="button" ${info.page<=1?'disabled':''} onclick="${go}${info.page-1})">上一页</button>
       ${pageNumbers(info.page,info.totalPages).map(n=>n==='…'?'<span class="pager-gap">…</span>':`<button type="button" class="${n===info.page?'on':''}" onclick="${go}${n})">${n}</button>`).join('')}
       <button type="button" ${info.page>=info.totalPages?'disabled':''} onclick="${go}${info.page+1})">下一页</button>
       <button type="button" ${info.page>=info.totalPages?'disabled':''} onclick="${go}${info.totalPages})">末页</button>`;
  const sizeAction=opt.sizeAction||`setPagerSize('${view}',this.value)`;
  const sizeHtml=sizes&&view?`<label class="pager-size">每页
    <select onchange="${sizeAction}">
      ${sizes.map(s=>`<option value="${s}" ${s===info.size?'selected':''}>${s}</option>`).join('')}
    </select></label>`:'';
  el.innerHTML=`<div class="pager-info">共 ${info.total} 条 · 第 ${info.page} / ${info.totalPages} 页</div>
    <div class="pager-actions">${buttons}${sizeHtml}</div>`;
}
