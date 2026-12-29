"""
Статические (AST) проверки кода ученика.

Работают одинаково на сервере и в браузере, поэтому сервер может
перепроверить их сам и не доверять ответу браузера.
"""
import ast
import json

from . import messages as M

_NODE_TYPES = {
    "while": (ast.While,),
    "for": (ast.For, ast.AsyncFor),
    "if": (ast.If,),
    "def": (ast.FunctionDef, ast.AsyncFunctionDef),
    "class": (ast.ClassDef,),
    "import": (ast.Import, ast.ImportFrom),
    "assign": (ast.Assign, ast.AnnAssign, ast.AugAssign),
    "list": (ast.List, ast.ListComp),
    "dict": (ast.Dict, ast.DictComp),
    "return": (ast.Return,),
    "try": (ast.Try,) + ((ast.TryStar,) if hasattr(ast, "TryStar") else ()),
    "with": (ast.With, ast.AsyncWith),
    "lambda": (ast.Lambda,),
    "fstring": (ast.JoinedStr,),
}


_MODULES = {"pygame", "random", "math", "time"}


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _aliases(tree):
    """`import pygame as pg` → {"pg": "pygame"}; `from pygame import display` → {"display": "pygame.display"}."""
    result = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    result[a.asname] = a.name
        elif isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                if a.name != "*":
                    result[a.asname or a.name] = f"{n.module}.{a.name}"
    return result


def _resolve(dotted, aliases):
    if not dotted:
        return dotted
    head, _, rest = dotted.partition(".")
    if head in aliases:
        return aliases[head] + ("." + rest if rest else "")
    return dotted


def _call_matches(found, wanted):
    if found == wanted:
        return True
    # `set_mode(...)` после `from pygame.display import *` и т.п.
    return wanted.endswith("." + found) or found.endswith("." + wanted)


def _node_names(node):
    """Имена, по которым можно отфильтровать конструкцию (поле "name")."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, ast.Import):
        return {a.name for a in node.names} | {a.asname for a in node.names if a.asname}
    if isinstance(node, ast.ImportFrom):
        return {node.module or ""}
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = set()
        for t in targets:
            for sub in ast.walk(t):
                if isinstance(sub, (ast.Name, ast.Attribute)):
                    d = _dotted(sub)
                    if d:
                        names.add(d)
                        names.add(d.split(".")[-1])
        return names
    return set()


def count_calls(tree, name):
    aliases = _aliases(tree)
    count = 0
    if "." in name and name.split(".")[0] not in _MODULES:
        name = name.rsplit(".", 1)[-1]  # screen.fill: своё окно ученик может назвать иначе
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            d = _resolve(_dotted(n.func), aliases)
            if d and _call_matches(d, name):
                count += 1
    return count


def count_nodes(tree, node, name=None):
    types = _NODE_TYPES[node]
    count = 0
    for n in ast.walk(tree):
        if isinstance(n, types):
            if name is None or name in _node_names(n):
                count += 1
    return count


def run_one(tree, check, lang="ru", strict=False):
    t = check["type"]
    if t == "ast_call":
        need = check.get("min_count", 1)
        found = count_calls(tree, check["name"])
        if found >= need:
            return True, M.msg(lang, "ok")
        if found == 0:
            return False, M.msg(lang, "ast_call_missing", name=check["name"])
        return False, M.msg(lang, "ast_call_count", name=check["name"], found=found, need=need)
    if t == "ast_contains":
        need = check.get("min_count", 1)
        # имена переменных и функций ученик выбирает сам; точное имя — только с "strict": true
        name = check.get("name") if strict or check.get("strict") or check["node"] == "import" else None
        found = count_nodes(tree, check["node"], name)
        name_part = M.msg(lang, "name_part", name=name) if name else ""
        node = M.node_name(lang, check["node"])
        if found >= need:
            return True, M.msg(lang, "ok")
        if found == 0:
            return False, M.msg(lang, "ast_contains_missing", node=node, name_part=name_part)
        return False, M.msg(lang, "ast_contains_count", node=node, name_part=name_part, found=found, need=need)
    raise ValueError(f"не AST-проверка: {t}")


def custom_message(check, lang):
    if lang == "kk" and check.get("message_kk"):
        return check["message_kk"]
    return check.get("message") or ""


def run_ast_checks(source, checks, lang="ru", strict=False):
    """
    Выполняет все AST-проверки из списка checks.
    Возвращает {индекс: {"ok": bool, "msg": str}} только для AST-проверок.
    При синтаксической ошибке все AST-проверки не пройдены.
    """
    results = {}
    indices = [i for i, c in enumerate(checks) if c.get("type") in ("ast_call", "ast_contains")]
    if not indices:
        return results
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        text = M.msg(lang, "syntax_error", line=e.lineno or "?", msg=e.msg)
        return {i: {"ok": False, "msg": text} for i in indices}
    for i in indices:
        ok, text = run_one(tree, checks[i], lang, strict)
        if not ok and custom_message(checks[i], lang):
            text = custom_message(checks[i], lang) + " — " + text
        results[i] = {"ok": ok, "msg": text}
    return results


def plan_status(source, checks_json):
    """
    Для пунктов плана с AST-проверкой: JSON-список true/false (null — пункт без проверки
    или код пока не разбирается, тогда браузер сверяет код-образец построчно).
    """
    checks = json.loads(checks_json)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return json.dumps([None] * len(checks))
    out = []
    for c in checks:
        if not c:
            out.append(None)
            continue
        try:
            out.append(run_one(tree, c)[0])
        except (KeyError, ValueError):
            out.append(None)
    return json.dumps(out)
