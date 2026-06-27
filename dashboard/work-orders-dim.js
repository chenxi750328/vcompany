/** 工单归因维度徽章（质量/进度/成本/闸门/依赖/范围） */
(function () {
  const DIM_CLS = {
    quality: 'dim-quality',
    progress: 'dim-progress',
    cost: 'dim-cost',
    gate: 'dim-gate',
    dependency: 'dim-dependency',
    scope: 'dim-scope',
  };

  function e(s) {
    return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  window.dimBadge = function (cause, opts) {
    if (!cause || !cause.label) return '';
    const cls = DIM_CLS[cause.dim] || 'dim-other';
    const title = opts && opts.title !== false ? ` title="${e(cause.detail || '')}"` : '';
    return `<span class="dim-badge ${cls}"${title}>${e(cause.label)}</span>`;
  };

  window.dimBadges = function (causes) {
    return (causes || []).map((c) => dimBadge(c)).join('');
  };
})();
