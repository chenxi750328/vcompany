/** 工单系统 · 项目健康条（需求/项目管理视图共用） */
(function () {
  const PROJECT = window.WO_PROJECT || 'vcompany-v1';
  const LIGHT = { red: '🔴', yellow: '🟡', green: '🟢' };
  const LAYER_CLS = { or: 'hb-or', ft: 'hb-ft', sr: 'hb-sr', ar: 'hb-ar' };

  function e(s) {
    return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  window.renderWorkOrderHealthBar = async function (el) {
    if (!el) return;
    try {
      const d = await fetch('/api/projects/' + PROJECT + '/overview').then((r) => r.json());
      const pipe = (d.pipeline || [])
        .map(
          (p) =>
            `<span class="hb-seg ${LAYER_CLS[p.layer] || ''}" title="${e(p.label)} 层 · ${e(p.traffic)}">` +
            `<span class="hb-lbl">${e(p.label)}</span>${e(LIGHT[p.traffic])}</span>`
        )
        .join('<span class="hb-arrow">→</span>');
      const head = (d.headlines || []).slice(0, 2).map((h) => `<li>${e(h)}</li>`).join('');
      const wl = d.weakestLink;
      const weak =
        wl && wl.traffic !== 'green'
          ? `<span class="hb-weak">${e(LIGHT[wl.traffic])} 短板 <b>${e(wl.layerLabel)}</b> · ${e(wl.id || '—')}</span>`
          : '';
      const pd = (d.primaryDims || [])[0];
      const mainDim =
        pd && typeof dimBadge === 'function'
          ? `<span>主因 ${dimBadge({ dim: pd.dim, label: pd.label, detail: `${pd.red}红/${pd.yellow}黄` })}</span>`
          : pd
            ? `<span class="hb-weak">主因·${e(pd.label)}</span>`
            : '';
      el.innerHTML =
        `<div class="hb-wrap">` +
        `<div class="hb-top">` +
        `<span class="hb-proj">${e(LIGHT[d.traffic])} <a href="/dashboard/work-orders-overview.html">${e(d.title || PROJECT)}</a></span>` +
        mainDim +
        `<span class="hb-pipe">${pipe}</span>` +
        weak +
        `<a class="hb-more" href="/dashboard/work-orders-overview.html">项目总览 →</a>` +
        `</div>` +
        (head ? `<ul class="hb-heads">${head}</ul>` : '') +
        `</div>`;
    } catch (err) {
      el.innerHTML = `<span class="hb-err">${e(err.message)}</span>`;
    }
  };
})();
