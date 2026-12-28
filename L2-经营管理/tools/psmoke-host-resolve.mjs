/**
 * psmoke-host-resolve.mjs —— plugin-smoke.sh 的 ESM 解析对齐 loader
 *
 * 背景：profiles/node_modules/@deepseek-ai/ 符号链接森林指向全局旧副本
 *   dsh-commands@0.1.0-rc.6（无 CommandDefinitionId 导出），
 * 而宿主 dsh-02 自用 0.2.0-rc.2（有该导出）。
 * 插件在生产环境（宿主加载）无恙，冒烟裸 node 走 symlink 森林则 SyntaxError。
 *
 * 做法：拦截 @deepseek-ai/* 裸说明符 → 用宿主 node_modules 的 CJS resolve
 *   解析出真实文件路径（尊重 package.json exports 映射），shortCircuit 返回。
 *   解析失败则 fallthrough 到默认解析。
 *
 * 用法（plugin-smoke.sh 内部调用）：
 *   node --input-type=module --import "data:text/javascript,..." -e "..."
 */
import { createRequire } from 'node:module';
const HOST_NM = '/home/cx/.local/dsh-02/node_modules';
const req = createRequire(HOST_NM + '/x.js');

export async function resolve(specifier, context, nextResolve) {
  if (specifier.startsWith('@deepseek-ai/') && !specifier.startsWith('.') && !specifier.startsWith('/')) {
    try {
      const resolved = req.resolve(specifier);
      return { url: 'file://' + resolved, shortCircuit: true };
    } catch { /* fallthrough to default resolution */ }
  }
  return nextResolve(specifier, context);
}
