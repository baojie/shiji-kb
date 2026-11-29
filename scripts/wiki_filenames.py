#!/usr/bin/env python3
"""wiki 页面文件名净化 —— page id → 合法文件名的单一算法实现。

背景
----
`docs/wiki/` 下曾有 42 个文件名含 Windows 非法字符（ASCII `"` 与 `:`）。
Windows 无法创建这类文件，而 `git checkout` 遇到非法路径是**整体中止**的——
一个坏文件名会让全部 5.4 万个文件都检不出来（本仓 2026-09 前长期如此）。

本模块提供唯一的净化算法。核心契约：

  * **id 是稳定标识**（frontmatter 的 `id:` 字段），永不因改名而变。
  * **文件名 = safe_filename(id)**，二者解耦。
  * **幂等**：safe_filename(safe_filename(x)) == safe_filename(x)
  * **纯函数**：不碰文件系统；**不做碰撞消解**——碰撞属数据错误，必须硬失败
    （若在此偷偷加 `-2` 后缀，safe_filename(id) 就再也算不出真实文件名了）。

本项目既有惯例是**全角化**：`docs/wiki/pages/` 下本就有数百个文件在用全角 `：`，
文件名里也在用 `（）`、`——` 等全角标点。本模块把这套惯例固化为函数。

用法
----
    from wiki_filenames import safe_filename, page_filename, history_filename

    page_filename('Special:All')       # -> 'Special：All.md'
    history_filename('Special:All')    # -> 'Special：All.jsonl'
    safe_filename('汲黯"门可罗雀"的典故')  # -> '汲黯“门可罗雀”的典故'

自检
----
    python3 scripts/wiki_filenames.py

创建日期: 2026-09-15
"""

from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------------------
# 映射表
# ---------------------------------------------------------------------------

#: ASCII 非法字符 → 全角等价字符。全角形式在 Windows 上完全合法，且视觉接近原字符。
_CHAR_MAP = {
    ':': '：',   # ：
    '<': '＜',   # ＜
    '>': '＞',   # ＞
    '?': '？',   # ？
    '*': '＊',   # ＊
    '|': '｜',   # ｜
    '\\': '＼',  # ＼
    '/': '／',   # ／   （id 应是单段 basename，见 allow_slash）
}

#: 直引号按出现顺序交替替换成中文弯引号（成对出现时排版正确）。
_OPEN_QUOTE = '“'   # “
_CLOSE_QUOTE = '”'  # ”

#: Windows 保留设备名（不区分大小写，带扩展名也算）。
_RESERVED_NAMES = frozenset(
    {'CON', 'PRN', 'AUX', 'NUL'}
    | {f'COM{i}' for i in range(1, 10)}
    | {f'LPT{i}' for i in range(1, 10)}
)

#: Windows 上无法出现在文件名里的字符（用于检测，不含 '/'，那是路径分隔符）。
ILLEGAL_CHARS = ':"<>?*|\\'

_ILLEGAL_RE = re.compile(r'[:<>?*|\\]')          # 不含 "，它需要成对处理
_CONTROL_RE = re.compile(r'[\x00-\x1f\x7f]')

#: 文件名长度上限（按 UTF-16 码元计，Windows 的度量口径）。兜底防极端值。
_MAX_NAME_UNITS = 200


class UnsafeFilename(ValueError):
    """page id 无法映射为合法文件名。"""


# ---------------------------------------------------------------------------
# 核心函数
# ---------------------------------------------------------------------------

def safe_filename(pid: str, *, allow_slash: bool = False) -> str:
    """把 page id 净化成合法文件名主干（**不含扩展名**）。

    Args:
        pid: page id（frontmatter 的 `id:` 值）。
        allow_slash: 若为 True，保留 '/' 语义（用于 id 本身含路径层级的场景）。

    Returns:
        可在 Windows 上创建的文件名主干。

    Raises:
        UnsafeFilename: id 为空、含 '/'（且未显式允许）、净化后为空、或超长。
    """
    if not isinstance(pid, str) or not pid:
        raise UnsafeFilename('page id 为空')

    # macOS 上 os.listdir 返回 NFD，而 frontmatter 里通常是 NFC；
    # 不归一化会导致同名判断在 mac 开发机上全部失败。
    s = unicodedata.normalize('NFC', pid)

    if '/' in s and not allow_slash:
        raise UnsafeFilename(f'page id 含 "/"，不是单段 basename：{pid!r}')

    s = _CONTROL_RE.sub('', s)

    out = []
    quote_index = 0
    for ch in s:
        if ch == '"':
            # 按出现顺序交替：1st -> “, 2nd -> ”, 3rd -> “ ...
            out.append(_OPEN_QUOTE if quote_index % 2 == 0 else _CLOSE_QUOTE)
            quote_index += 1
        elif ch in _CHAR_MAP:
            out.append(_CHAR_MAP[ch])
        else:
            out.append(ch)
    s = ''.join(out)

    # Windows 不允许文件名以点或空格结尾。
    s = s.rstrip('. ').strip()

    if not s:
        raise UnsafeFilename(f'净化后为空：{pid!r}')

    # 保留设备名：CON / NUL / COM1 ... 加前缀规避。
    if s.upper() in _RESERVED_NAMES or s.split('.')[0].upper() in _RESERVED_NAMES:
        s = '_' + s

    if len(s.encode('utf-16-le')) // 2 > _MAX_NAME_UNITS:
        raise UnsafeFilename(f'文件名过长（{len(s)} 字符）：{pid!r}')

    return s


def page_filename(pid: str) -> str:
    """page id → 页面正文文件名（含 .md）。"""
    return safe_filename(pid) + '.md'


def history_filename(pid: str) -> str:
    """page id → 修订历史文件名（含 .jsonl）。"""
    return safe_filename(pid) + '.jsonl'


def is_illegal(name: str) -> bool:
    """该名称（basename）在 Windows 上是否无法创建？"""
    return bool(_ILLEGAL_RE.search(name)) or '"' in name or name != name.rstrip('. ')


def is_illegal_path(path: str) -> bool:
    """该路径的 basename 是否为 Windows 非法名？"""
    return is_illegal(path.rsplit('/', 1)[-1])


# ---------------------------------------------------------------------------
# 路径解析（写入点统一走这里，避免各处自行拼名）
# ---------------------------------------------------------------------------

def resolve_page(pages_dir, pid: str, registry: dict | None = None):
    """page id → 磁盘上的 .md 路径。

    registry 存在且其 entry 带 `path` 时以 registry 为准（尊重既有落盘位置）；
    否则回退到 `pages_dir / page_filename(pid)`（新建页面走这条）。
    """
    if registry:
        entry = registry.get(pid)
        if entry and entry.get('path'):
            return pages_dir.parent / entry['path']
    return pages_dir / page_filename(pid)


def resolve_history(history_dir, pid: str, registry: dict | None = None):
    """page id → 磁盘上的 .jsonl 历史路径。语义同 resolve_page。"""
    if registry:
        entry = registry.get(pid)
        if entry and entry.get('history'):
            return history_dir.parent / entry['history']
    return history_dir / history_filename(pid)


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _self_test() -> int:
    failures = []

    def check(expr, got, want):
        ok = got == want
        if not ok:
            failures.append(f'{expr}\n    得到 {got!r}\n    期望 {want!r}')
        print(f'  [{"OK" if ok else "FAIL"}] {expr}')
        if ok:
            print(f'        -> {got!r}')

    print('=== safe_filename 基本映射 ===')
    check("safe_filename('扁鹊\"六不治\"原则')", safe_filename('扁鹊"六不治"原则'), '扁鹊“六不治”原则')
    check("safe_filename('Special:All')", safe_filename('Special:All'), 'Special：All')
    check("safe_filename('a<b>c')", safe_filename('a<b>c'), 'a＜b＞c')

    print('=== 幂等性（关键不变式）===')
    for pid in ['扁鹊"六不治"原则', 'Special:All', '001_五帝本纪', 'a"b"c"d"e']:
        once = safe_filename(pid)
        twice = safe_filename(once)
        check(f'幂等 {pid!r}', twice, once)

    print('=== 正常 id 必须原样通过（对现状是 no-op）===')
    for pid in ['001_五帝本纪', '扁鹊', '太史公曰·扁鹊仓公列传', '扁鹊“六不治”原则', 'Special：All']:
        check(f'不变 {pid!r}', safe_filename(pid), pid)

    print('=== 4 引号成对交替 ===')
    check('4 引号', safe_filename('从"不出手"到"必出手"的判断'), '从“不出手”到“必出手”的判断')

    print('=== 保留名与边界 ===')
    check('保留名 NUL', safe_filename('NUL'), '_NUL')
    check('尾点', safe_filename('abc.'), 'abc')
    check('尾空格', safe_filename('abc  '), 'abc')

    print('=== 异常 ===')
    for bad, why in [('', '空 id'), ('a/b', '含斜杠')]:
        try:
            safe_filename(bad)
            failures.append(f'{why} 应当抛 UnsafeFilename')
            print(f'  [FAIL] {why} 未抛异常')
        except UnsafeFilename:
            print(f'  [OK] {why} 正确抛出 UnsafeFilename')

    print()
    if failures:
        print(f'✗ {len(failures)} 项失败：')
        for f in failures:
            print('   ', f)
        return 1
    print('✓ 全部通过')
    return 0


if __name__ == '__main__':
    raise SystemExit(_self_test())
