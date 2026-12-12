"""Shared, strict protocol fields. JSON booleans are not angles or port IDs."""

import math
import re


def number(value, lo=0.0, hi=1.0):
    if type(value) not in (int, float) or not lo <= value <= hi or not math.isfinite(value):
        raise ValueError(f"数值须在 {lo} 与 {hi} 之间")
    return value


def integer(value, lo=1, hi=16):
    if type(value) is not int:
        raise ValueError("请输入整数")
    return number(value, lo, hi)


def flag(value):
    if type(value) is not bool:
        raise ValueError("请使用 true 或 false")
    return value


def label(value, limit=80):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= limit
        or not value.isprintable()
    ):
        raise ValueError(f"请输入 1 至 {limit} 个可见字符")
    return value.strip()


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,48}", value):
        raise ValueError("标识限字母、数字、点、横线和下划线，最多 48 字符")
    return value


def fields(obj, required=(), optional=()):
    if not isinstance(obj, dict):
        raise ValueError("参数须为对象")
    if set(required) - obj.keys():
        raise ValueError("缺少字段 " + ", ".join(sorted(set(required) - obj.keys())))
    extra = obj.keys() - set(required) - set(optional)
    if extra:
        raise ValueError("未知字段 " + ", ".join(sorted(extra))[:150])
    return obj


def vector(values, size, lo=0, hi=1):
    if not isinstance(values, list) or len(values) != size:
        raise ValueError(f"需要 {size} 个数值")
    return [number(x, lo, hi) for x in values]
