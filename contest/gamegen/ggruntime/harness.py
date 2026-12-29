"""
Исполнитель кода ученика внутри Pyodide (в браузере).

JS вызывает:
    await harness.run(code, lang)            → JSON {"status", "error", ...}
    await harness.check(code, checks, lang)  → JSON {"results": [...]}
    harness.request_stop()                   — кнопка «Стоп»

Каждая runtime-проверка запускает игру отдельно: подаёт нажатия клавиш,
ждёт нужный кадр, смотрит на экран/переменные и останавливает игру.
"""
import ast
import asyncio
import builtins
import importlib
import inspect
import json
import random
import re
import sys
import time
import traceback

from . import ast_checks
from . import messages as M
from . import spec
from . import transform


class GameStopped(BaseException):
    """Останавливает игру ученика. BaseException — чтобы `except Exception` в коде ученика её не перехватил."""


CHECK_TIMEOUT = 10.0       # сек. на одну runtime-проверку
LOOP_TOO_LONG = 5.0        # сек. без кадра → цикл считается зависшим
RUN_YIELD_EVERY = 0.05     # в обычном запуске отдаём управление браузеру хотя бы раз в 50 мс
CHECK_YIELD_EVERY = 0.03

_SESSION = None
_CANCEL = False
_ORIG = {}


class _Session:
    def __init__(self, mode, check=None, lang="ru"):
        self.mode = mode
        self.check = check or {}
        self.lang = lang
        self.stop = False
        self.frames = 0
        self.dirty = False
        self.pending_delay = 0.0
        now = time.perf_counter()
        self.started = now
        self.last_yield = now
        self.guard_count = 0
        self.result = None
        self.timed_out = False
        self.loop_too_long = False
        self.finished = None
        self.error = None
        self.output = []
        self.ns = None
        self.pygame = None
        self.held = set()
        self.mouse_pos = None
        self.mouse_down = False
        self.inputs = self.check.get("inputs", []) if check else []
        self.inputs_frame = -1
        self.snap = None       # числа из переменных ученика в момент проверки
        self.size = None
        self.points = []       # середины нарисованных фигур
        self.strict_px = False  # СОР/СОЧ: точные цвета и координаты
        self.target = spec.target_frames(check) if check else None


# ---------------------------------------------------------------------------
# Функции, которые преобразованный код вызывает сам (см. transform.py)
# ---------------------------------------------------------------------------

async def _gg_frame():
    s = _SESSION
    if s is None:
        return
    s.guard_count = 0
    if s.stop:
        raise GameStopped()
    now = time.perf_counter()

    if s.mode == "check":
        _apply_inputs(s)
        if s.result is None and s.frames >= s.target:
            caller = sys._getframe(1)
            s.result = _evaluate(s, caller.f_globals, caller.f_locals)
            raise GameStopped()
        if now - s.started > CHECK_TIMEOUT:
            s.timed_out = True
            raise GameStopped()
        need = now - s.last_yield > CHECK_YIELD_EVERY
        delay = 0.0
    else:
        need = s.dirty or s.pending_delay > 0 or now - s.last_yield > RUN_YIELD_EVERY
        delay = s.pending_delay

    if not need:
        return
    s.dirty = False
    s.pending_delay = 0.0
    await asyncio.sleep(delay)
    s.last_yield = time.perf_counter()
    if s.stop:
        raise GameStopped()


def _gg_guard():
    s = _SESSION
    if s is None:
        return
    s.guard_count += 1
    if s.guard_count & 4095:
        return
    if s.stop:
        raise GameStopped()
    if time.perf_counter() - s.last_yield > LOOP_TOO_LONG:
        s.loop_too_long = True
        raise GameStopped()


async def _gg_maybe(value):
    if inspect.isawaitable(value):
        return await value
    return value


# ---------------------------------------------------------------------------
# Подмены pygame на время запуска
# ---------------------------------------------------------------------------

class _Clock:
    """Неблокирующая замена pygame.time.Clock: ожидание делает _gg_frame через asyncio.sleep."""

    def __init__(self):
        self._prev = time.perf_counter()
        self._resume = self._prev
        self._dt = 0
        self._raw = 0
        self._times = []

    def tick(self, framerate=0):
        now = time.perf_counter()
        s = _SESSION
        if s is not None and s.mode == "check":
            # В проверке время «идеальное» — физика с dt ведёт себя одинаково у всех.
            dt = (1.0 / framerate) if framerate else max(now - self._prev, 0.0)
            self._raw = int((now - self._prev) * 1000)
        else:
            work = max(now - self._resume, 0.0)
            self._raw = int(work * 1000)
            wait = (1.0 / framerate - work) if framerate else 0.0
            if wait > 0 and s is not None:
                s.pending_delay = max(s.pending_delay, wait)
            self._resume = now + max(wait, 0.0)
            dt = max(now - self._prev, 0.0)
        self._prev = now
        self._dt = int(round(dt * 1000))
        self._times.append(dt)
        if len(self._times) > 10:
            self._times.pop(0)
        return self._dt

    tick_busy_loop = tick

    def get_time(self):
        return self._dt

    def get_rawtime(self):
        return self._raw

    def get_fps(self):
        total = sum(self._times)
        return len(self._times) / total if total > 0 else 0.0


def _delay(ms):
    s = _SESSION
    if s is not None and s.mode == "run" and ms > 0:
        s.pending_delay += ms / 1000.0
    return int(ms)


def _sleep(seconds):
    s = _SESSION
    if s is not None and s.mode == "run" and seconds > 0:
        s.pending_delay += float(seconds)


def _make_flip(orig):
    def flip(*args, **kwargs):
        result = orig(*args, **kwargs)
        s = _SESSION
        if s is not None:
            s.frames += 1
            s.dirty = True
        return result
    return flip


class _Pressed:
    def __init__(self, real, held):
        self._real = real
        self._held = held

    def __getitem__(self, key):
        if key in self._held:
            return True
        try:
            return bool(self._real[key])
        except (IndexError, KeyError, TypeError):
            return False

    def __len__(self):
        return len(self._real)


def _get_pressed(*args, **kwargs):
    real = _ORIG["key.get_pressed"](*args, **kwargs)
    s = _SESSION
    return _Pressed(real, s.held if s is not None else set())


def _mouse_get_pos(*args, **kwargs):
    s = _SESSION
    if s is not None and s.mouse_pos is not None:
        return s.mouse_pos
    return _ORIG["mouse.get_pos"](*args, **kwargs)


def _mouse_get_pressed(*args, **kwargs):
    s = _SESSION
    if s is not None and s.mouse_pos is not None:
        return (s.mouse_down, False, False)
    return _ORIG["mouse.get_pressed"](*args, **kwargs)


def _import_pygame():
    try:
        return importlib.import_module("pygame")
    except ImportError:
        return None


def _patch(pg, session):
    if pg is None:
        return
    _ORIG.clear()
    _ORIG["Clock"] = pg.time.Clock
    _ORIG["delay"] = pg.time.delay
    _ORIG["wait"] = pg.time.wait
    _ORIG["flip"] = pg.display.flip
    _ORIG["update"] = pg.display.update
    pg.time.Clock = _Clock
    pg.time.delay = _delay
    pg.time.wait = _delay
    pg.display.flip = _make_flip(_ORIG["flip"])
    pg.display.update = _make_flip(_ORIG["update"])
    if session.mode == "check":
        _ORIG["key.get_pressed"] = pg.key.get_pressed
        _ORIG["mouse.get_pos"] = pg.mouse.get_pos
        _ORIG["mouse.get_pressed"] = pg.mouse.get_pressed
        pg.key.get_pressed = _get_pressed
        pg.mouse.get_pos = _mouse_get_pos
        pg.mouse.get_pressed = _mouse_get_pressed


def _unpatch(pg):
    if pg is None or not _ORIG:
        return
    pg.time.Clock = _ORIG["Clock"]
    pg.time.delay = _ORIG["delay"]
    pg.time.wait = _ORIG["wait"]
    pg.display.flip = _ORIG["flip"]
    pg.display.update = _ORIG["update"]
    if "key.get_pressed" in _ORIG:
        pg.key.get_pressed = _ORIG["key.get_pressed"]
        pg.mouse.get_pos = _ORIG["mouse.get_pos"]
        pg.mouse.get_pressed = _ORIG["mouse.get_pressed"]
    _ORIG.clear()


def _prepare_pygame(pg):
    """Убирает следы прошлого запуска: старые события и звуки."""
    if pg is None:
        return
    try:
        if pg.get_init():
            pg.event.clear()
            if pg.mixer.get_init():
                pg.mixer.stop()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Имитация ввода в проверках
# ---------------------------------------------------------------------------

def _key_const(pg, name):
    for cand in ("K_" + name, "K_" + name.lower(), "K_" + name.upper()):
        if hasattr(pg, cand):
            return getattr(pg, cand)
    return None


def _post(pg, etype, **attrs):
    try:
        pg.event.post(pg.event.Event(etype, attrs))
    except Exception:
        pass


def _apply_inputs(s):
    pg = s.pygame
    if pg is None or not s.inputs:
        return
    f = s.frames
    if f == s.inputs_frame:
        return
    prev = s.inputs_frame
    s.inputs_frame = f
    held = set()
    for item in s.inputs:
        if "key" in item:
            key = _key_const(pg, item["key"])
            if key is None:
                continue
            start = item.get("at", item.get("from", 0))
            end = item.get("at", item.get("to", start))
            if start <= f <= end:
                held.add(key)
            if prev < start <= f:
                _post(pg, pg.KEYDOWN, key=key, mod=0, unicode="", scancode=0)
            if prev < end + 1 <= f:
                _post(pg, pg.KEYUP, key=key, mod=0, unicode="", scancode=0)
        elif "click" in item:
            at = item["at"]
            pos = tuple(item["click"])
            if prev < at <= f:
                s.mouse_pos = pos
                s.mouse_down = True
                _post(pg, pg.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(1, 0, 0))
                _post(pg, pg.MOUSEBUTTONDOWN, pos=pos, button=1)
            if prev < at + 1 <= f:
                s.mouse_down = False
                _post(pg, pg.MOUSEBUTTONUP, pos=pos, button=1)
    s.held = held


# ---------------------------------------------------------------------------
# Проверка состояния игры
# ---------------------------------------------------------------------------

def _custom(check, lang):
    return ast_checks.custom_message(check, lang)


def _fail(s, text):
    custom = _custom(s.check, s.lang)
    return False, (custom + " — " + text) if custom else text


def _color3(c):
    return tuple(int(v) for v in tuple(c)[:3])


def _evaluate(s, g, l):
    c = s.check
    t = c.get("type")
    lang = s.lang
    pg = s.pygame
    s.snap = _snapshot(g, l)
    try:
        if t == "_snap":
            s.points = _shape_points(pg)
            return True, ""
        if t == "no_errors":
            return True, M.msg(lang, "ok")
        if t == "output":
            text = "".join(s.output)
            if c["contains"] in text:
                return True, M.msg(lang, "ok")
            return _fail(s, M.msg(lang, "output_missing", text=c["contains"]))
        if t in ("var_value", "input_sim"):
            value = eval(c["expr"], g, l)
            if value:
                return True, M.msg(lang, "ok")
            return _fail(s, M.msg(lang, "condition_false", expr=c["expr"]))
        if t in ("screen_size", "pixel_color"):
            surf = pg.display.get_surface() if pg is not None else None
            if surf is None:
                return _fail(s, M.msg(lang, "no_window"))
            size = tuple(surf.get_size())
            if t == "screen_size":
                need = (c["width"], c["height"])
                if size == need:
                    return True, M.msg(lang, "ok")
                return _fail(s, M.msg(lang, "screen_size_wrong", got=size, need=need))
            if not (c.get("strict") or s.strict_px):
                return (True, M.msg(lang, "ok")) if _drawn(surf) else (False, M.msg(lang, "nothing_drawn"))
            x, y = c["x"], c["y"]
            if not (0 <= x < size[0] and 0 <= y < size[1]):
                return _fail(s, M.msg(lang, "pixel_outside", x=x, y=y, size=size))
            got = _color3(surf.get_at((x, y)))
            need = _color3(c["color"])
            tol = c.get("tolerance", 30)
            if all(abs(a - b) <= tol for a, b in zip(got, need)):
                return True, M.msg(lang, "ok")
            return _fail(s, M.msg(lang, "pixel_wrong", x=x, y=y, got=got, need=need))
    except GameStopped:
        raise
    except Exception as e:
        expr = c.get("expr", t)
        return _fail(s, M.msg(lang, "expr_error", expr=expr, err=f"{type(e).__name__}: {e}"))
    return False, f"unknown check {t}"


# ---------------------------------------------------------------------------
# Свободная проверка: имена, цвета и координаты у каждого свои
# ---------------------------------------------------------------------------

def _samples(surf, step=8):
    w, h = surf.get_size()
    for y in range(step // 2, h, step):
        for x in range(step // 2, w, step):
            yield x, y, tuple(surf.get_at((x, y)))[:3]


def _drawn(surf):
    """На экране есть рисунок или хотя бы залитый цветом фон (не чёрная пустота)."""
    first = None
    for _x, _y, c in _samples(surf, 4):
        if first is None:
            first = c
        elif c != first:
            return True
    return first not in (None, (0, 0, 0))


def _shape_points(pg):
    surf = pg.display.get_surface() if pg is not None else None
    if surf is None:
        return []
    spots = {}
    for x, y, c in _samples(surf):
        spots.setdefault(c, []).append((x, y))
    if len(spots) < 2:
        return []
    ranked = sorted(spots.values(), key=len, reverse=True)[1:9]
    return [min(pts, key=lambda p, cx=sum(q[0] for q in pts) / len(pts), cy=sum(q[1] for q in pts) / len(pts):
                (p[0] - cx) ** 2 + (p[1] - cy) ** 2) for pts in ranked]


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _snapshot(*spaces):
    """{"x": 400, "player.x": 10, "len(stars)": 50, …} — все числа, которые ученик держит в переменных."""
    out = {}
    for space in spaces:
        for name, v in list((space or {}).items()):
            if name.startswith("_") or name in ("pygame", "event"):
                continue
            if _is_num(v):
                out[name] = v
            elif isinstance(v, (list, tuple, set, dict)):
                out[f"len({name})"] = len(v)
                pairs = v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, (list, tuple)) else ()
                for k, x in list(pairs)[:6]:
                    if _is_num(x):
                        out[f"{name}[{k}]"] = x
            elif hasattr(v, "x") and hasattr(v, "y") and not callable(v):
                for a in ("x", "y"):
                    if _is_num(getattr(v, a)):
                        out[f"{name}.{a}"] = getattr(v, a)
            elif isinstance(getattr(v, "__dict__", None), dict) and not isinstance(v, type) and not inspect.ismodule(v) \
                    and type(v).__module__ == "__main__":
                for a, x in list(vars(v).items())[:20]:
                    if _is_num(x):
                        out[f"{name}.{a}"] = x
    return out


class _Put(ast.NodeTransformer):
    """Подставляет число вместо переменной ученика: x > 450 → 470 > 450."""

    def __init__(self, value):
        self.value = value

    def _swap(self, node):
        return ast.copy_location(ast.Constant(self.value), node)

    visit_Name = visit_Attribute = visit_Subscript = visit_Call = _swap


def _holds(part, value):
    try:
        tree = ast.fix_missing_locations(ast.Expression(_Put(value).visit(ast.parse(ast.unparse(part), mode="eval").body)))
        return bool(eval(compile(tree, "<expr>", "eval"), {"__builtins__": {}}))
    except Exception:  # noqa: BLE001
        return False


async def _free_check(source, c, s, lang):
    """Условие с именами учителя не сошлось — смотрим, делает ли код ученика то же самое по-своему."""
    try:
        body = ast.parse(c["expr"], mode="eval").body
    except SyntaxError:
        return False
    parts = body.values if isinstance(body, ast.BoolOp) and isinstance(body.op, ast.And) else [body]
    if not all(isinstance(p, ast.Compare) for p in parts):
        return False
    sim = c["type"] == "input_sim"

    async def look(inputs, frames):
        t = _Session("check", check={"type": "_snap", "inputs": inputs, "after_frames": frames}, lang=lang)
        await _run_session(source, t)
        return t

    now = s.snap or {}
    base = await look([], s.target if sim else 1)
    changed = {k: (base.snap[k], v) for k, v in now.items() if base.snap and k in base.snap and base.snap[k] != v}
    hold = max([i.get("to", 0) - i.get("from", 0) for i in c.get("inputs", []) if "key" in i] or [0])
    size = max(s.size or (800, 600)) + 60

    def passes(p):
        ops = {type(o) for o in p.ops}
        if any(isinstance(n, ast.Call) for n in ast.walk(p)):     # len(stars) >= 50
            pool = [v for k, v in now.items() if k.startswith("len(")]
            return bool(pool) and (all if ops <= {ast.Lt, ast.LtE} else any)(_holds(p, v) for v in pool)
        if ops == {ast.Eq}:
            if _holds(p, 0) and not sim:
                return any(_holds(p, v) for v in now.values())
            if _holds(p, 0):
                return not changed
            return any(_holds(p, v) for _, v in changed.values()) if sim else (
                not changed or any(_holds(p, v) for v in now.values()))
        if ops == {ast.NotEq}:
            return bool(changed)
        bound = len(p.ops) > 1 or hold >= 60 or (not sim and ops <= {ast.Lt, ast.LtE})
        if bound:                                                    # не улетает за край экрана
            return bool(changed) and all(-60 <= v <= size for k, (_, v) in changed.items() if not k.startswith("len("))
        if not sim and "after_frames" not in c:                       # просто переменная: k > 1
            return any(_holds(p, v) for v in now.values())
        up = ops <= {ast.Gt, ast.GtE}
        return any((v > b) if up else (v < b) for b, v in changed.values())

    if all(passes(p) for p in parts):
        return True
    clicks = [i for i in c.get("inputs", []) if "click" in i] if sim else []
    if len(clicks) == 1:                                            # фигура у ученика стоит в другом месте
        for pt in (await look([], max(1, clicks[0]["at"] - 1))).points:
            t = await look([{**clicks[0], "click": list(pt)}], s.target)
            got = {k: v for k, v in (t.snap or {}).items() if base.snap and base.snap.get(k) != v}
            if all(any(_holds(p, v) for v in got.values()) for p in parts):
                return True
    return False


def _verdict(s):
    lang = s.lang
    if s.result is not None:
        return s.result
    if s.loop_too_long:
        return _fail(s, M.msg(lang, "loop_too_long"))
    if s.error:
        return _fail(s, s.error["text"])
    if s.timed_out:
        return _fail(s, M.msg(lang, "timeout", need=s.target, got=s.frames))
    if s.finished in ("ok", "exit"):
        # Программа закончилась сама — проверяем по её итоговому состоянию.
        ok, text = _evaluate(s, s.ns, s.ns)
        if not ok and s.check.get("type") in ("screen_size", "pixel_color", "input_sim"):
            return _fail(s, M.msg(lang, "ended_early", need=s.target))
        return ok, text
    return False, "—"


# ---------------------------------------------------------------------------
# Ошибки
# ---------------------------------------------------------------------------

def _error_name(e):
    name = type(e).__name__
    mod = type(e).__module__ or ""
    if name == "error" and "pygame" in mod:
        return "pygame_error"
    return name


def _source_line(source, line):
    if not source or not line:
        return ""
    lines = source.splitlines()
    return lines[line - 1] if 0 < line <= len(lines) else ""


def _suggestion(e):
    """Python 3.12+ сам находит похожее имя («Did you mean: 'x'?») — достаём его."""
    try:
        text = "".join(traceback.TracebackException.from_exception(e).format_exception_only())
    except Exception:  # noqa: BLE001
        return None
    found = re.search(r"Did you mean:? '?([\w.]+)'?\?", text)
    return found.group(1) if found else None


def _hint(lang, name, e, message, source, line):
    smart = M.smart_hint(lang, name, message, _source_line(source, line), _suggestion(e))
    return smart or M.error_hint(lang, name)


def _syntax_error(e, lang, source=None):
    line = e.lineno
    name = type(e).__name__
    text = M.msg(lang, "syntax_error", line=line or "?", msg=e.msg)
    return {"type": name, "message": e.msg, "line": line, "hint": _hint(lang, name, e, e.msg, source, line),
            "text": text, "trace": ""}


def _format_error(e, lang, source=None):
    if isinstance(e, SyntaxError) and e.filename == transform.FILENAME:
        return _syntax_error(e, lang, source)
    frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == transform.FILENAME]
    line = frames[-1].lineno if frames else None
    err = f"{type(e).__name__}: {e}"
    if line:
        text = M.msg(lang, "runtime_error", line=line, err=err)
    else:
        text = M.msg(lang, "runtime_error_noline", err=err)
    trace = "\n".join(f"  main.py:{f.lineno}  {f.line or ''}".rstrip() for f in frames)
    name = _error_name(e)
    hint = _hint(lang, type(e).__name__, e, str(e), source, line) if name != "pygame_error" else \
        (M.smart_hint(lang, "pygame_error", str(e), _source_line(source, line)) or M.error_hint(lang, name))
    return {"type": name, "message": err, "line": line, "hint": hint, "text": text, "trace": trace}


# ---------------------------------------------------------------------------
# Запуск
# ---------------------------------------------------------------------------

class _Tee:
    def __init__(self, orig, buf):
        self._orig = orig
        self._buf = buf

    def write(self, text):
        self._buf.append(text)
        return self._orig.write(text)

    def flush(self):
        try:
            self._orig.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self._orig, name)


async def _run_session(source, s):
    global _SESSION
    pg = _import_pygame()
    s.pygame = pg
    _SESSION = s
    _patch(pg, s)
    old_stdout = sys.stdout
    old_sleep = time.sleep
    if s.mode == "check":
        random.seed(20260101)  # одинаковая «случайность» в каждой проверке
    sys.stdout = _Tee(old_stdout, s.output)
    time.sleep = _sleep
    ns = {
        "__name__": "__main__",
        "__file__": transform.FILENAME,
        "__builtins__": builtins,
        transform.FRAME: _gg_frame,
        transform.GUARD: _gg_guard,
        transform.MAYBE: _gg_maybe,
    }
    s.ns = ns
    try:
        try:
            code = transform.compile_user_code(source)
        except SyntaxError as e:
            s.error = _syntax_error(e, s.lang, source)
            s.finished = "error"
            return
        _prepare_pygame(pg)
        result = eval(code, ns)
        if inspect.isawaitable(result):
            await result
        s.finished = "ok"
    except GameStopped:
        s.finished = "stopped"
    except SystemExit:
        s.finished = "exit"
    except KeyboardInterrupt:
        s.finished = "stopped"
    except BaseException as e:  # noqa: BLE001 — показываем ученику любую ошибку
        s.finished = "error"
        s.error = _format_error(e, s.lang, source)
    finally:
        try:
            surf = pg.display.get_surface() if pg is not None else None
            s.size = tuple(surf.get_size()) if surf else None
        except Exception:  # noqa: BLE001
            s.size = None
        sys.stdout = old_stdout
        time.sleep = old_sleep
        _unpatch(pg)
        _SESSION = None


def syntax_ok(source):
    """Для live-режима: код уже дописан и его можно запускать?"""
    try:
        transform.compile_user_code(source)
        return True
    except Exception:  # noqa: BLE001
        return False


def request_stop():
    global _CANCEL
    _CANCEL = True
    if _SESSION is not None:
        _SESSION.stop = True


def is_running():
    return _SESSION is not None


async def run(source, lang="ru"):
    global _CANCEL
    _CANCEL = False
    s = _Session("run", lang=lang)
    await _run_session(source, s)
    error = s.error
    if s.loop_too_long:
        error = {"type": "LoopTooLong", "message": "", "line": None, "hint": "",
                 "text": M.msg(lang, "loop_too_long"), "trace": ""}
    return json.dumps({"status": s.finished, "error": error, "frames": s.frames}, ensure_ascii=False)


async def check(source, checks_json, lang="ru", strict_px=False):
    global _CANCEL
    _CANCEL = False
    checks = json.loads(checks_json) if isinstance(checks_json, str) else checks_json
    ast_res = ast_checks.run_ast_checks(source, checks, lang, bool(strict_px))
    results = []
    for i, c in enumerate(checks):
        if _CANCEL:
            return json.dumps({"cancelled": True, "results": results}, ensure_ascii=False)
        kind = spec.check_kind(c)
        if kind == "ast":
            results.append({"index": i, "type": c["type"], **ast_res[i]})
        elif kind == "manual":
            results.append({"index": i, "type": "manual", "ok": None, "msg": M.msg(lang, "manual")})
        else:
            s = _Session("check", check=c, lang=lang)
            s.strict_px = bool(strict_px)
            await _run_session(source, s)
            if _CANCEL:
                return json.dumps({"cancelled": True, "results": results}, ensure_ascii=False)
            ok, text = _verdict(s)
            if not ok and c["type"] in ("var_value", "input_sim") and not c.get("strict") and s.snap is not None and not s.error:
                if await _free_check(source, c, s, lang):
                    ok, text = True, M.msg(lang, "ok")
                else:
                    text = _custom(c, lang) or M.msg(lang, "not_yet")
            results.append({"index": i, "type": c["type"], "ok": bool(ok), "msg": text})
    return json.dumps({"cancelled": False, "results": results}, ensure_ascii=False)
