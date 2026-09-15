# Windows checkout 修复说明（2026-09-15）

> 对应 issue #97「Windows 下无法 checkout 仓库：文件路径包含非法字符」
> 分支：`clean/wiki-safe-filenames-20260915`

## 一句话

`docs/wiki/` 下有 **42 个文件名含 Windows 非法字符**。Windows 上 `git checkout` 遇到非法路径会**整体中止**，所以这 42 个文件让全部 5.4 万个文件一个都检不出来——而 `git status` 仍显示"干净"，极难自查。

## 为什么 #97 修复后又复发

先厘清一处容易踩的路径关系：仓库里 `docs/wiki/` 是**实体目录**，而 `wiki/public` 是指向它的**符号链接**——两者是同一处内容。该符号链接在 Windows 上会被检出成一个 12 字节的文本文件。

| 日期 | 事件 |
|---|---|
| 2026-04-15 / 04-27 | `4bd06a7c` / `7ec09d29` / `08950ddb` 三笔修复（实际分别只改了 1 / 2 / 5 个文件） |
| **2026-05-04** | `6e2955d6` **「docs/wiki 符号链接→实体目录首次发布（20001页）」** |
| 2026-05-06 | `36c43a5f` 改动的 134 个文件中，包含那 10 个 `Special:` 文件 |
| 2026-05-09 | `9a563c52` / `35ee1b26` 继续触碰这些页 |

4 月修的是 `wiki/public/`；5 月把 `docs/wiki/` 作为实体目录重新发布时，非法名又回来了。**生成管线仍是从 page id 直接拼文件名，没有净化层——只清数据、不改生成器，就会复发。**

## 两类问题，两种处置

这 42 个不是一类问题：

### A. 32 个半角引号页 → 退役

仓库里**同时存在全角引号的正主**：

```
汲黯"门可罗雀"的典故.md   ← 半角（非法名；无 history、无 backlinks 引用、不在 recent.jsonl）
汲黯“门可罗雀”的典故.md   ← 全角正主（有 history，符合全仓 4,964 页的惯例）
```

两份内容只差 `id:` / `label:` 两行。它们**不是"需要改名的页面"，而是正主的陈旧副本**——改名会与正主文件直接冲突，只能退役。同时把半角 id 追加进正主的 `aliases`，保证既有链接与书签仍能解析。

### B. 10 个半角冒号文件 → 改名

```
docs/wiki/pages/Special:{All,AllPages,Random,Recent,知识量}.md
docs/wiki/history/Special:{All,AllPages,Random,Recent,知识量}.jsonl
```

无全角孪生，改名不冲突。全角 `：` 是本项目既有惯例（全仓已有 306 个文件在用），这 10 个属"漏网"。内容经三重 blob sha1 校验（HEAD 值 → 读出重算 → 写盘后读回重算）。

## 源头治理（本次新增，4 月那次缺的部分）

命名策略与 4 月一致（全角化：`:` → `：`、`"` → 成对 `“”`），但补上了防止复发的部分：

| 新增 | 作用 |
|---|---|
| `scripts/wiki_filenames.py` | `safe_filename(page_id)` 单一净化实现。幂等、纯函数、不做碰撞消解（碰撞属数据错误须硬失败） |
| 全仓 45+ 处调用点统一 | `butler/*`、`wiki/scripts/*`、`kg/entities/scripts/*` 等所有 id→文件名拼接改走该函数 |
| `scripts/lint_wiki_filenames.py` | 门禁：查 ①非法文件名 ②`pages.json` 的 path 在磁盘不存在 ③path 与净化函数不一致。`--staged` 只查暂存区，避免历史遗留阻塞正常提交 |
| `.githooks/pre-commit` | 接入上述 lint（**注意：`core.hooksPath` 尚未启用**） |

**关键**：`wiki_filenames.py` 与 JS 的分工——前端**不复刻**净化规则。引号成对交替是有状态规则，跨语言复刻一旦漂移，`history` / `revision` / `diff` 三个视图会**静默 404**。改为把结果物化进 `pages.json` 的 `history` 字段（与既有的 `fetch(meta.path)` 同构）。

## 验证

```
树中非法名:            42 → 0
pages.json:          20,833 → 20,801（恰好 −32）
git read-tree HEAD:   EXIT=0            ← 此前必然报 invalid path
全量 checkout-index:   写出 54,754 个文件，零错误
```

15 项对账全过，其中关键一项：**5 个 Special 页的 `quality_score` 7 → 7 分毫不差**——该项专抓 `build_registry.py` 按 `f"{pid}.jsonl"` 读 history 导致含 `:` 的 id 静默归零的问题。

## 顺带修正

`docs/wiki/backlinks.json` 存量陈旧：原 6,252 个被引用目标 / 9,572 个源页，重新生成为 16,581 / 20,272。A/B 对照（把脚本回退到旧逻辑重跑）确认差异与本次改动无关，纯粹是该文件生成后长期未重建。

## 已知的 Windows 不兼容（未在本次修复）

`scripts/build_backlinks.py` 使用 `wiki/public/...` 路径（该符号链接在 Windows 上退化成 12 字节文本文件），在 Windows 上直接运行会 `FileNotFoundError`。与本次改动无关，但意味着该脚本目前只能在 Linux 上运行。
