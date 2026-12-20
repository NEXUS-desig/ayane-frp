"""安装脚本模板加载与占位符渲染。

模板是真实脚本文件（app/script_templates/*.sh / *.ps1），便于语法高亮、
shellcheck 和独立修改；渲染只做 @@KEY@@ 替换，不执行任何内容。
"""
import re
from functools import lru_cache
from pathlib import Path

_TEMPLATE_DIR = Path(__file__).resolve().parent / "script_templates"
_PLACEHOLDER = re.compile(r"@@([A-Z0-9_]+)@@")


@lru_cache(maxsize=16)
def load(name):
    """读取模板并缓存（进程内只读一次）。"""
    path = _TEMPLATE_DIR / name
    if path.is_file():
        return path.read_text(encoding="utf-8")
    raise FileNotFoundError("模板不存在: %s" % name)


def render(name, mapping):
    """把模板中的 @@KEY@@ 替换为 mapping 对应值；未提供的占位符保持原样。"""
    def _sub(match):
        key = match.group(1)
        value = mapping.get(key)
        return str(value) if value is not None else match.group(0)
    return _PLACEHOLDER.sub(_sub, load(name))
