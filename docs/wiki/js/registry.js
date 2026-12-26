/* 页面注册表加载与 id 解析。 */

export async function loadRegistry(url = 'pages.json') {
  const bust = `?v=${Math.floor(Date.now() / 60000)}`;
  const r = await fetch(url + bust);
  if (!r.ok) throw new Error(`pages.json HTTP ${r.status}`);
  return r.json();
}

/**
 * 路由/wikilink 的 id 解析:
 *   1. 精确匹配 pages[raw]
 *   2. 别名 alias_index[raw]
 *   3. 若 raw 带 "type/slug" 前缀, 取 slug 再按别名查 (兼容旧 slug 式)
 * @returns {[string, object] | null}  [pid, pageEntry] 或 null
 */
export function resolvePageId(raw, registry) {
  if (!raw) return null;
  if (raw in registry.pages) return [raw, registry.pages[raw]];
  if (raw in registry.alias_index) {
    const pid = registry.alias_index[raw];
    return [pid, registry.pages[pid]];
  }
  if (raw.includes('/')) {
    const tail = raw.split('/', 2)[1];
    if (tail in registry.pages) return [tail, registry.pages[tail]];
    if (tail in registry.alias_index) {
      const pid = registry.alias_index[tail];
      return [pid, registry.pages[pid]];
    }
  }
  return null;
}

/**
 * page id -> 修订历史 jsonl 的 URL。
 *
 * history 文件名由 page id 派生，但 id 可能含 Windows 非法字符（':' / '"'），
 * 磁盘上存的是净化后的全角形式（如 Special:All -> history/Special：All.jsonl）。
 * 该映射由 build_registry 物化进 pages.json 的 `history` 字段。
 *
 * 刻意**不在 JS 里复刻净化规则**：引号成对交替是有状态规则（依赖出现顺序），
 * 跨语言复刻一旦漂移，history / revision / diff 三个视图会静默 404 而不报错。
 * 结果物化进清单即消灭这类漂移，也与既有的 fetch(meta.path) 同构。
 *
 * 回退分支保留旧的拼接方式，兼容 pages.json 尚未重建的场景。
 */
export function historyUrl(core, page) {
  const reg = core && core.registry;
  const pages = (reg && reg.pages) || {};
  if (pages[page] && pages[page].history) return pages[page].history;
  if (reg) {
    const hit = resolvePageId(page, reg);
    if (hit && hit[1] && hit[1].history) return hit[1].history;
  }
  return `history/${encodeURIComponent(page)}.jsonl`;
}
