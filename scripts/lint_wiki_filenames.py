#!/usr/bin/env python3
"""阻断 wiki 非法文件名 —— 防复发门禁。

背景
----
`docs/wiki/` 下曾有 42 个文件名含 Windows 非法字符（ASCII ':' 与 '"'）。
Windows 无法创建这类文件，而 `git checkout` 遇非法路径是**整体中止**的——
一个坏文件名会让全部 5.4 万个文件都检不出来，且 `git status` 仍显示"干净"，
极具迷惑性。

治本靠 `wiki_filenames.safe_filename()`；本脚本是**兜底门禁**，
防止将来某个漏改的调用点在 Linux 上静默造出非法名（Linux 上能创建成功，
不会报错，只会让 Windows 用户 clone 失败）。

检查项
------
  A. index（或工作区）中存在 Windows 非法文件名的路径
  B. pages.json 每条 entry 的 `path` 在磁盘上不存在
  C. pages.json 中 id 与 path 的文件名不成净化对应关系
     （即 path 的 stem != safe_filename(id)，说明绕过净化函数直接拼名了）

退出码非零 = 有问题。

用法
----
    python3 scripts/lint_wiki_filenames.py             # 检查工作区 + pages.json
    python3 scripts/lint_wiki_filenames.py --staged    # 只检查暂存区（pre-commit 用）
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / 'scripts'))
from wiki_filenames import is_illegal_path, safe_filename  # noqa: E402

PAGES_JSON = ROOT / 'docs' / 'wiki' / 'pages.json'
PAGES_DIR = ROOT / 'docs' / 'wiki' / 'pages'
HISTORY_DIR = ROOT / 'docs' / 'wiki' / 'history'


def git(*args: str) -> bytes:
    """跑 git 并返回原始字节。

    一律用 argv 列表（shell=False）——含 ':' / '"' / '\\' 的路径过 shell 会被吃掉。
    core.quotePath=false 关闭八进制转义；但注意 git 对含 '"' 或 '\\' 的路径
    **无论该设置如何都会做 C 风格转义**，所以必须配 -z 按 NUL 切分。
    """
    r = subprocess.run(['git', '-c', 'core.quotePath=false', *args],
                       capture_output=True, cwd=ROOT)
    if r.returncode != 0:
        raise RuntimeError(f'git {" ".join(args)} 失败：{r.stderr.decode("utf-8", "replace")}')
    return r.stdout


def check_illegal_paths(staged_only: bool) -> list[str]:
    """A. 列出含 Windows 非法文件名的路径。"""
    if staged_only:
        raw = git('diff', '--cached', '--name-only', '-z', '--diff-filter=ACMR')
    else:
        raw = git('ls-files', '-z')
    paths = [p for p in raw.decode('utf-8', 'replace').split('\0') if p]
    return [p for p in paths if is_illegal_path(p)]


def check_registry(dry: bool) -> tuple[list[str], list[str]]:
    """B + C. 返回 (缺失的 path, 与净化函数不一致的条目)。"""
    if not PAGES_JSON.is_file():
        return [], []
    pages = json.loads(PAGES_JSON.read_text(encoding='utf-8'))['pages']

    missing, mismatch = [], []
    for pid, entry in pages.items():
        path = entry.get('path')
        if not path:
            continue
        if not (ROOT / 'docs' / 'wiki' / path).is_file():
            missing.append(f'{pid} → {path}')
        stem = Path(path).stem
        if stem != safe_filename(pid):
            mismatch.append(f'{pid} → {path}（应为 {safe_filename(pid)}.md）')
    return missing, mismatch


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--staged', action='store_true',
                    help='只检查暂存区（pre-commit 钩子用）')
    ap.add_argument('--skip-registry', action='store_true',
                    help='跳过 pages.json 一致性检查（快速模式）')
    args = ap.parse_args()

    failed = False

    illegal = check_illegal_paths(args.staged)
    if illegal:
        failed = True
        print(f'⛔ 发现 {len(illegal)} 个 Windows 非法文件名：', file=sys.stderr)
        for p in illegal:
            print(f'   {p}', file=sys.stderr)
        print('\n这些文件在 Windows 上无法检出，且会让 git checkout 整体中止。\n'
              '请改用 scripts/wiki_filenames.py 的 safe_filename()：\n'
              '   \':\' → \'：\'   \'"\' → 成对 \'“”\'',
              file=sys.stderr)

    if not args.skip_registry:
        missing, mismatch = check_registry(args.staged)
        if missing:
            failed = True
            print(f'⛔ pages.json 有 {len(missing)} 条 path 在磁盘上不存在：', file=sys.stderr)
            for m in missing[:20]:
                print(f'   {m}', file=sys.stderr)
            if len(missing) > 20:
                print(f'   … 还有 {len(missing) - 20} 条', file=sys.stderr)
        if mismatch:
            failed = True
            print(f'⛔ pages.json 有 {len(mismatch)} 条 path 未经净化函数：', file=sys.stderr)
            for m in mismatch[:20]:
                print(f'   {m}', file=sys.stderr)
            if len(mismatch) > 20:
                print(f'   … 还有 {len(mismatch) - 20} 条', file=sys.stderr)

    if failed:
        return 1
    print('✓ wiki 文件名检查通过')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
