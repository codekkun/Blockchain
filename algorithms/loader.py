"""仅解析受信任的本地入口，不扫描目录或猜测版本。"""
from importlib import import_module
import re


def load_class(name: str):
    if name in ("fixed", "template"):
        return import_module(f"algorithms.{name}").Policy
    if not re.fullmatch(r"strategy_[123]\.v(?!000)[0-9]{3}", name):
        raise ValueError("请指定 fixed、template 或具体版本，如 strategy_1.v001")
    return import_module(f"algorithms.{name}.policy").Policy
