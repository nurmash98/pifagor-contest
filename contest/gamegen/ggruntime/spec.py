"""
Спецификация автопроверок (поле "checks" у шага задачи).

Используется:
  * импортом задач на сервере — чтобы сразу показать учителю ошибки в JSON;
  * harness.py в браузере — чтобы знать, как выполнять проверку.
"""

AST_TYPES = {"ast_call", "ast_contains"}
RUNTIME_TYPES = {"screen_size", "pixel_color", "var_value", "input_sim", "no_errors", "output"}
MANUAL_TYPES = {"manual"}
ALL_TYPES = AST_TYPES | RUNTIME_TYPES | MANUAL_TYPES

AST_NODES = {
    "while", "for", "if", "def", "class", "import", "assign", "list", "dict",
    "return", "try", "with", "lambda", "fstring",
}

DEFAULT_FRAMES = 5
MAX_FRAMES = 600


def check_kind(check):
    t = check.get("type")
    if t in AST_TYPES:
        return "ast"
    if t in RUNTIME_TYPES:
        return "runtime"
    if t in MANUAL_TYPES:
        return "manual"
    return None


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _validate_frames(check, field="after_frames"):
    if field in check:
        v = check[field]
        if not _is_int(v) or v < 1 or v > MAX_FRAMES:
            return f"«{field}» должно быть целым числом от 1 до {MAX_FRAMES}"
    return None


def _validate_inputs(inputs):
    if not isinstance(inputs, list):
        return "«inputs» должно быть списком"
    for i, item in enumerate(inputs, 1):
        if not isinstance(item, dict):
            return f"inputs[{i}] должно быть объектом"
        if "key" in item:
            if not isinstance(item["key"], str) or not item["key"]:
                return f"inputs[{i}].key должно быть названием клавиши, например \"RIGHT\" или \"SPACE\""
            has_at = "at" in item
            has_range = "from" in item and "to" in item
            if not (has_at or has_range):
                return f"inputs[{i}]: укажи \"at\" (нажатие) или \"from\" и \"to\" (удержание)"
            for f in ("at", "from", "to"):
                if f in item and (not _is_int(item[f]) or item[f] < 0):
                    return f"inputs[{i}].{f} должно быть номером кадра (целое ≥ 0)"
            if has_range and item["to"] < item["from"]:
                return f"inputs[{i}]: «to» меньше «from»"
        elif "click" in item:
            pos = item["click"]
            if not (isinstance(pos, list) and len(pos) == 2 and all(_is_int(p) for p in pos)):
                return f"inputs[{i}].click должно быть [x, y]"
            if not _is_int(item.get("at")):
                return f"inputs[{i}]: для клика укажи кадр \"at\""
        else:
            return f"inputs[{i}]: нужен \"key\" или \"click\""
    return None


def validate_check(check):
    """Возвращает текст ошибки (по-русски, для учителя) или None."""
    if not isinstance(check, dict):
        return "проверка должна быть объектом"
    t = check.get("type")
    if t not in ALL_TYPES:
        return f"неизвестный тип проверки «{t}». Допустимые: {', '.join(sorted(ALL_TYPES))}"

    if t == "ast_call":
        if not isinstance(check.get("name"), str) or not check["name"].strip():
            return "для ast_call нужно поле «name», например \"pygame.display.set_mode\""
        if "min_count" in check and (not _is_int(check["min_count"]) or check["min_count"] < 1):
            return "«min_count» должно быть целым ≥ 1"
    elif t == "ast_contains":
        if check.get("node") not in AST_NODES:
            return f"для ast_contains поле «node» должно быть одним из: {', '.join(sorted(AST_NODES))}"
        if "name" in check and not isinstance(check["name"], str):
            return "«name» должно быть строкой"
        if "min_count" in check and (not _is_int(check["min_count"]) or check["min_count"] < 1):
            return "«min_count» должно быть целым ≥ 1"
    elif t == "screen_size":
        if not (_is_int(check.get("width")) and _is_int(check.get("height"))):
            return "для screen_size нужны целые «width» и «height»"
    elif t == "pixel_color":
        if not (_is_int(check.get("x")) and _is_int(check.get("y"))):
            return "для pixel_color нужны целые «x» и «y»"
        color = check.get("color")
        if not (isinstance(color, list) and len(color) in (3, 4) and all(_is_int(c) and 0 <= c <= 255 for c in color)):
            return "«color» должно быть [r, g, b] со значениями 0–255"
        if "tolerance" in check and (not _is_int(check["tolerance"]) or not 0 <= check["tolerance"] <= 255):
            return "«tolerance» должно быть целым 0–255"
    elif t in ("var_value", "input_sim"):
        expr = check.get("expr")
        if not isinstance(expr, str) or not expr.strip():
            return f"для {t} нужно поле «expr» — условие на Python, например \"player.x > 100\""
        try:
            compile(expr, "<expr>", "eval")
        except SyntaxError as e:
            return f"«expr» не является выражением Python: {e.msg}"
        if t == "input_sim" and "inputs" not in check:
            return "для input_sim нужно поле «inputs»"
        if "inputs" in check:
            err = _validate_inputs(check["inputs"])
            if err:
                return err
    elif t == "no_errors":
        err = _validate_frames(check, "frames")
        if err:
            return err
    elif t == "output":
        if not isinstance(check.get("contains"), str) or not check["contains"]:
            return "для output нужно поле «contains» — текст, который должен появиться в консоли"

    err = _validate_frames(check)
    if err:
        return err
    for f in ("message", "message_kk"):
        if f in check and not isinstance(check[f], str):
            return f"«{f}» должно быть строкой"
    return None


def target_frames(check):
    t = check.get("type")
    if t == "no_errors":
        return check.get("frames", 60)
    if t == "screen_size":
        return check.get("after_frames", 1)
    if t == "output":
        return check.get("after_frames", 30)
    return check.get("after_frames", DEFAULT_FRAMES)
