// 前端全局状态：所有视图共享的数据和交互状态。
export const S = {
  DATA: [], TASKS: {}, LAST_TASKS: [], REPORTS: [], REPORT_TAB: 'mine',
  PAGE: {
    recent: {page:1, size:6},
    tasks: {page:1, size:20},
    generated: {page:1, size:10},
    reports: {page:1, size:10},
    audit: {page:1, size:50}
  },
  TASK_FILTER: 'all', SELECTED_TASKS: new Set(),
  CREATING: false, CREATE_REQUEST_ID: '', CURRENT_TASK_ID: '',
  REVIEW_ITEMS: [], MANUAL_REVIEW: null,
  CASES_INLINE: [], CASES_SUMMARY: null,
  AUTH: null, USERS: [], AUDIT: [],
  PROF: {
    binary: {name:'ontoqa-smoke-binary-v2',version:'v2',scene:'ontoqa 金蝶数仓冒烟测试',
      principle:'先读题面定范围，只看回答该范围的部分；答了题面没问的不算缺陷；查无负例中说明目标不存在且相近单号不作为查询结果即通过。',
      dims:[['pass','通过','—'],['fail','不通过','—'],['not_collected','未采集','—']],
      threshold:'binary：通过 / 不通过 / 未采集',
      history:[['v2','2026-12-17','当前 · v1 已删除','05ead1f301a2']]},
    score: {name:'customer-faq-v5',version:'v5',scene:'盛马客服 FAQ',
      principle:'先读题面确定实际问了什么，只看基准中回答该范围所需的部分。无依据补充才扣。',
      dims:[['cover','覆盖 cover','45'],['fact','事实 fact','25'],['view','对客 view','20'],['comp','合规 comp','10'],['extra','额外 extra','0~−10']],
      threshold:'pass: 85 · conditional: 70',
      history:[['v5','2026-10-28','当前 · 175 题','—'],['v4','2026-10-20','机械评分，已废弃','—']]}
  },
  curKey: 'binary',
  TOAST_TIMER: null, REFRESH_TIMER: null, REFRESHING: false,
};
