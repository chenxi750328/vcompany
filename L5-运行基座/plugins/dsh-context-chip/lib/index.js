/**
 * 宿主半（Node）—— 纯 no-op。
 *
 * 为什么要有：本包是**纯客户端 bundle**（只有 lib/client.js），但 profile 通过
 * `- id: context-chip  name: '@vcompany/dsh-context-chip'` 把它当宿主插件 insert，
 * 宿主 import 的是包根（exports["."]）——原先指向 lib/client.js，
 * 那是浏览器端的 `window.__ModuleLoader__.load(...)`，在 Node 里必然失败：
 *   context-chip (@vcompany/dsh-context-chip): failed to import
 * 补这个空壳后宿主半可正常加载，客户端半仍由 dsh.client 机制下发。
 * 与 @deepseek-ai/vcompany-dashboards 的宿主半写法保持一致。
 */
function apply() {}
export { apply };
