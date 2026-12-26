#!/usr/bin/env python3
"""一次性迁移：处置 docs/wiki/ 下 42 个 Windows 非法文件名。

两类问题，两种处置
------------------
**A. 32 个 ASCII 引号页 → 退役**
    它们与「全角引号正主」一一对应，且是**陈旧重复**（无 history、无 backlinks
    引用、不在 recent.jsonl、内容只差 id/label 两行）。**改名会与正主文件直接
    冲突**，故只能退役：把 ASCII id 追加进正主页的 aliases（保证既有链接/书签
    仍能解析），然后从索引移除。

**B. 10 个 ASCII 冒号文件（5 页 + 5 history）→ 改名**
    `Special:{All,AllPages,Random,Recent,知识量}`。无全角孪生，改名不冲突。
    全仓已有 306 个文件在用全角 `：`，这 10 个属"漏网"。

为什么必须从 git object 取内容
------------------------------
这 42 个文件在 Windows 上**物理不存在**（正因如此本仓长期 `git status` 干净
却缺 5.4 万个文件）。所以**不能读工作区**，一律 `git cat-file blob HEAD:<path>`。

安全措施
--------
  * 默认 dry-run，`--apply` 才动手
  * 硬断言数量 == 42，防止范围蔓延
  * 改名内容三重 blob sha1 校验（HEAD 值 → 读出重算 → 写盘后读回重算）
  * 全程 `subprocess` argv 列表（shell=False）；解析一律 `-z` + core.quotePath=false
    ——含 ':' / '"' 的路径过 shell 会被吃掉
  * 每类处置后立即断言

用法
----
    python3 scripts/migrate_wiki_illegal_filenames.py            # dry-run
    python3 scripts/migrate_wiki_illegal_filenames.py --apply
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / 'scripts'))
from wiki_filenames import safe_filename  # noqa: E402

SCOPE = 'docs/wiki'
EXPECTED_COUNT = 42


def git(*args: str) -> bytes:
    r = subprocess.run(['git', '-c', 'core.quotePath=false', *args],
                       capture_output=True, cwd=ROOT)
    if r.returncode != 0:
        raise SystemExit(f'⛔ git {" ".join(args)} 失败：\n'
                         f'{r.stderr.decode("utf-8", "replace")}')
    return r.stdout


def tracked_paths() -> list[str]:
    raw = git('ls-tree', '-r', '-z', '--full-tree', '--name-only', 'HEAD', '--', SCOPE)
    return [p for p in raw.decode('utf-8').split('\0') if p]


def blob_bytes(path: str) -> bytes:
    return git('cat-file', 'blob', f'HEAD:{path}')


def blob_sha_of(data: bytes) -> str:
    """按 git 的口径算 blob sha1。"""
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def is_illegal(path: str) -> bool:
    name = path.rsplit('/', 1)[-1]
    return any(c in name for c in ':"<>?*|\\')


def add_alias_to_frontmatter(text: str, alias: str) -> str | None:
    """在 frontmatter 末尾插入 aliases 条目。返回 None 表示结构不符合预期。"""
    if not text.startswith('---'):
        return None
    end = text.find('\n---', 3)
    if end == -1:
        return None

    fm = text[:end]
    # YAML 单引号标量：内部的单引号需写成两个
    yaml_alias = "'" + alias.replace("'", "''") + "'"

    m = re.search(r'^aliases:\s*(.*)$', fm, re.MULTILINE)
    if m:
        cur = m.group(1).strip()
        if cur in ('[]', ''):
            new_line = f'aliases: [{yaml_alias}]'
        elif cur.startswith('[') and cur.endswith(']'):
            inner = cur[1:-1].strip()
            new_line = f'aliases: [{inner}, {yaml_alias}]'
        else:
            return None  # 块状写法，交人工
        return fm[:m.start()] + new_line + text[m.end():]

    # 无 aliases 行 —— 追加到 frontmatter 末尾
    return fm + f'\naliases: [{yaml_alias}]' + text[end:]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='真正执行（默认 dry-run）')
    args = ap.parse_args()

    illegal = [p for p in tracked_paths() if is_illegal(p)]
    if len(illegal) != EXPECTED_COUNT:
        raise SystemExit(f'⛔ 预期 {EXPECTED_COUNT} 个非法路径，实得 {len(illegal)}；'
                         '范围已变，请复核后再执行')

    # ── 前置：已跟踪内容必须干净。两个例外： ─────────────────────────────
    #   * 未跟踪文件（--untracked-files=no）不影响迁移
    #   * 这 42 个非法文件在 Windows 上**物理不存在**，必然显示为 D。
    #     它们正是迁移的对象，不该阻塞自己 —— 在带 skip-worktree 的工作区里
    #     看不到这个 D（被标记遮蔽），在干净检出的工作区里才会暴露。
    allowed_deletions = set(illegal)
    dirty = []
    for rec in git('status', '--porcelain', '-z',
                   '--untracked-files=no').decode('utf-8').split('\0'):
        if not rec.strip():
            continue
        status, path = rec[:2].strip(), rec[3:]
        if status == 'D' and path in allowed_deletions:
            continue
        dirty.append(f'{status} {path}')
    if dirty:
        raise SystemExit('⛔ 已跟踪内容有未提交改动，迁移必须从干净状态开始：\n  ' +
                         '\n  '.join(dirty[:20]))

    quote_pages, colon_files = [], []
    for p in sorted(illegal):
        name = os.path.basename(p)
        (quote_pages if '"' in name else colon_files).append(p)

    print(f'非法路径 {len(illegal)} 个：')
    print(f'  引号类（退役）  {len(quote_pages)}')
    print(f'  冒号类（改名）  {len(colon_files)}')
    print()

    # ── A. 引号类：退役 + 记 alias ────────────────────────────────────────
    plan_a = []
    for old in quote_pages:
        d, name = old.rsplit('/', 1)
        twin = f'{d}/{safe_filename(name[:-3])}.md'
        twin_bytes = None
        try:
            twin_bytes = blob_bytes(twin)
        except SystemExit:
            raise SystemExit(f'⛔ {old} 的全角孪生不存在：{twin}')
        ascii_id = name[:-3]
        twin_text = twin_bytes.decode('utf-8')
        new_text = add_alias_to_frontmatter(twin_text, ascii_id)
        if new_text is None:
            raise SystemExit(f'⛔ {twin} 的 frontmatter 结构不符合预期，需人工处理')
        plan_a.append((old, twin, ascii_id, new_text))

    print('=== A. 退役（前 3 例）===')
    for old, twin, ascii_id, _ in plan_a[:3]:
        print(f'  退役 {old}')
        print(f'     └ 正主 {twin}')
        print(f'       + aliases: {ascii_id}')
    print(f'  …共 {len(plan_a)} 例')
    print()

    # ── B. 冒号类：改名 ──────────────────────────────────────────────────
    plan_b = []
    taken = set(tracked_paths())
    for old in colon_files:
        d, name = old.rsplit('/', 1)
        stem, ext = os.path.splitext(name)
        new = f'{d}/{safe_filename(stem)}{ext}'
        if new in taken:
            raise SystemExit(f'⛔ 改名碰撞：{new} 已被占用（来自 {old}）')
        taken.add(new)
        plan_b.append((old, new))

    print('=== B. 改名 ===')
    for old, new in plan_b:
        print(f'  {old}')
        print(f'    → {new}')
    print()

    if not args.apply:
        print('[dry-run] 未做任何修改。加 --apply 生效。')
        return 0

    # ── 执行 A ───────────────────────────────────────────────────────────
    print('=== 执行 A：退役 ===')
    for old, twin, ascii_id, new_text in plan_a:
        tw = ROOT / twin
        if tw.is_file():
            tw.write_text(new_text, encoding='utf-8')
        else:
            # 工作区里不存在（Windows）—— 但仍要在 index 层登记
            tw.parent.mkdir(parents=True, exist_ok=True)
            tw.write_text(new_text, encoding='utf-8')
        old_file = ROOT / old
        if old_file.is_file():
            old_file.unlink()
    # --sparse 必需：这 42 个文件在 Windows 上是 skip-worktree（曾被标记遮蔽），
    # git 把 skip-worktree 视为"稀疏锥外"，不加此选项会拒绝更新索引。
    git('rm', '--cached', '--sparse', '--quiet', '--ignore-unmatch', '--',
        *[o for o, *_ in plan_a])
    git('add', '--', *[t for _, t, *_ in plan_a])
    print(f'  退役 {len(plan_a)} 个，正主新增 alias {len(plan_a)} 条')

    # ── 执行 B ───────────────────────────────────────────────────────────
    print('=== 执行 B：改名 ===')
    for old, new in plan_b:
        data = blob_bytes(old)
        want = git('rev-parse', f'HEAD:{old}').decode().strip()
        if blob_sha_of(data) != want:
            raise SystemExit(f'⛔ 读出校验失败：{old}')
        dst = ROOT / new
        if dst.exists():
            raise SystemExit(f'⛔ 目标已存在：{dst}')
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        if blob_sha_of(dst.read_bytes()) != want:
            raise SystemExit(f'⛔ 写盘后校验失败：{dst}')
        print(f'  ✓ {new}  ({len(data)}B)')
    git('rm', '--cached', '--sparse', '--quiet', '--ignore-unmatch', '--',
        *[o for o, _ in plan_b])
    git('add', '--', *[n for _, n in plan_b])

    # ── 断言 ─────────────────────────────────────────────────────────────
    # 注意：必须查**索引**（git ls-files），不是 HEAD 树（git ls-tree HEAD）——
    # HEAD 在提交前不会变，拿它做断言必然误报。
    idx = git('ls-files', '-z')
    index_paths = [p for p in idx.decode('utf-8').split('\0') if p]
    remaining = [p for p in index_paths if is_illegal(p)]
    if remaining:
        raise SystemExit(f'⛔ 索引中仍有 {len(remaining)} 个非法名：{remaining[:5]}')
    print('\n✓ 索引中非法名已清零')

    print('\n下一步（顺序不可颠倒）：')
    print('  python3 wiki/scripts/build_registry.py docs/wiki/pages')
    print('  python3 wiki/scripts/build_registry.py docs/wiki/pages \\')
    print('      --out docs/wiki/data/registry.json')
    print('  python3 scripts/build_backlinks.py')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
