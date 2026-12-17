"""時間與計算（2 個工具）。模型不知道今天幾號，也常算錯數字，所以給它這兩個。

計算機移植自 byte_town：用 AST 白名單解析，不執行任何程式碼。
"""

import ast
import math
import operator
from datetime import datetime, timedelta, timezone

TAIPEI = timezone(timedelta(hours=8))
WEEKDAYS = "一二三四五六日"


def get_current_time() -> str:
    now = datetime.now(TAIPEI)
    open_now = now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) <= (13, 30)
    return (f"現在是 {now:%Y-%m-%d}（星期{WEEKDAYS[now.weekday()]}）{now:%H:%M}，台灣時間。\n"
            f"台股交易時間：週一到週五 9:00–13:30（不含國定假日），現在{'在' if open_now else '不在'}交易時間內。")


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"abs": abs, "round": round, "sqrt": math.sqrt, "log": math.log, "log10": math.log10,
          "exp": math.exp, "ceil": math.ceil, "floor": math.floor, "min": min, "max": max}
_CONSTS = {"pi": math.pi, "e": math.e}


def _eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("次方太大")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise ValueError(f"不支援：{ast.dump(node)[:40]}")


def calculate(expression: str) -> str:
    expr = expression.strip().replace("×", "*").replace("÷", "/").replace("，", ",").replace("^", "**")
    try:
        value = _eval(ast.parse(expr, mode="eval").body)
    except ZeroDivisionError:
        return "計算錯誤：除以零"
    except (ValueError, SyntaxError, TypeError, OverflowError) as e:
        return f"算不出來（{e}）。只支援數字、+ - * / ** %、括號，以及 sqrt、round、log 這類函式。"
    if isinstance(value, float):
        value = int(value) if value.is_integer() and abs(value) < 1e15 else float(f"{value:.10g}")
    return f"{expression.strip()} = {value:,}" if isinstance(value, int) else f"{expression.strip()} = {value}"


TOOLS = [
    {"name": "get_current_time", "run": get_current_time,
     "description": "取得現在的日期、星期和時間（台灣時間），以及台股是否在交易時間。問到「今天、最近、現在」時先查。",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "calculate", "run": calculate,
     "description": "計算數學式，例如報酬率、平均成本、複利。不要心算，用這個算。",
     "parameters": {"type": "object", "properties": {
         "expression": {"type": "string", "description": "數學式，例如 (86.5-85)/85*100 或 10000*(1+0.05)**10"}},
         "required": ["expression"]}},
]
