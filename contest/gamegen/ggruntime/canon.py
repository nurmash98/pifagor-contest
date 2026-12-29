"""
Строка кода «без имён и чисел»: имена переменных, цвета, координаты и тексты не важны.
По таким отпечаткам отмечаются пункты инструкции. Та же функция есть в static/js/ide.js (canonLine).
"""
import re

KEEP = set("""import from while for in if elif else and or not True False None def return class break continue global pass
lambda try except with as range len print str int float abs min max round sum list dict set tuple enumerate zip sorted
input pygame random math time sys os""".split())
COLLAPSE = set("""circle rect line lines aaline ellipse polygon arc fill blit set_mode set_caption SysFont Font render
randint choice uniform Rect Surface tick scale load""".split())
TOKEN = re.compile(r"""([fFrRbBuU]{0,2}(?:"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?))|(\d+\.?\d*)|([^\W\d]\w*)|(\S)""")


def canon_line(line):
    """Одна строка → список отпечатков (обычно один; «x, y = 1, 2» — это две строки)."""
    toks = []
    for m in TOKEN.finditer(line):
        if m.group(4) == "#":
            break
        toks.append(("s", '"') if m.group(1) else ("n", "0") if m.group(2) else
                    ("w", m.group(3)) if m.group(3) else ("c", m.group(4)))
    out, i = [], 0
    while i < len(toks):
        kind, v = toks[i]
        if kind == "w":
            attr = i > 0 and toks[i - 1][1] == "."
            out.append(v if attr or v in KEEP else "V")
            if ((attr and v in COLLAPSE) or v == "range") and i + 1 < len(toks) and toks[i + 1][1] == "(":
                depth, i = 0, i + 1
                while i < len(toks):
                    depth += {"(": 1, ")": -1}.get(toks[i][1], 0)
                    i += 1
                    if not depth:
                        break
                out.append("()")
                continue
        else:
            out.append(v)
        i += 1
    s = "".join(out)
    if not s:
        return []
    if s.startswith("while"):
        return ["while:"]
    s = s.replace(">=", ">").replace("<=", "<")
    s = re.sub(r"([=(,\[])-0", r"\g<1>0", s)
    s = re.sub(r"^V=V([+-])", r"V\1=", s)
    if re.fullmatch(r"V(,V)+=0(,0)+", s):
        return ["V=0"] * (s.count("V"))
    return [s]


def canon(code):
    return [c for line in (code or "").split("\n") for c in canon_line(line)]
