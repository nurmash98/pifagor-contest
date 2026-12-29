"""
Преобразование кода ученика для запуска в браузере.

Обычный pygame-код с `while running:` в браузере повесил бы вкладку: цикл
никогда не отдаёт управление браузеру. Поэтому перед запуском мы
переписываем дерево программы (AST):

  * в начало каждого `while` вставляется `await __gg_frame()` — здесь
    браузер успевает нарисовать кадр и обработать клавиши, здесь же
    срабатывают кнопка «Стоп» и автопроверки;
  * функции и методы, внутри которых есть `while`, становятся `async def`,
    а их вызовы — `await __gg_maybe(...)` (так же и для функций, которые
    их вызывают); `__gg_maybe` безопасен, даже если совпало имя
    с чужим методом (например, `group.update()`);
  * в начало каждого `for` и в циклы, которые нельзя сделать асинхронными,
    вставляется `__gg_guard()` — он не даёт «вечному» циклу заморозить
    страницу;
  * `asyncio.run(main())` превращается в `await main()`.

Номера строк сохраняются, поэтому ошибки показываются в строках
исходного кода ученика.
"""
import ast

FRAME = "__gg_frame"
GUARD = "__gg_guard"
MAYBE = "__gg_maybe"
FILENAME = "main.py"

_ALLOWED_DECORATORS = {"staticmethod", "classmethod"}


def _walk_scope(node):
    """Обходит узлы внутри функции/модуля, не заходя во вложенные def/class/lambda."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        n = stack.pop()
        yield n
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(n))


def _call_name(call):
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _decorator_name(dec):
    if isinstance(dec, ast.Name):
        return dec.id
    if isinstance(dec, ast.Attribute):
        return dec.attr
    if isinstance(dec, ast.Call):
        return _decorator_name(dec.func)
    return None


def _can_be_async(fn):
    if fn.name.startswith("__") and fn.name.endswith("__"):
        return False
    if any(_decorator_name(d) not in _ALLOWED_DECORATORS for d in fn.decorator_list):
        return False
    # Генераторы не трогаем: async-генератор сломал бы `for x in gen()`.
    if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in _walk_scope(fn)):
        return False
    return True


def _find_async_functions(tree):
    """Возвращает (id узлов функций, которые станут async; имена async-функций)."""
    funcs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    async_ids = set()
    async_names = {n.name for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)}

    for fn in funcs:
        if _can_be_async(fn) and any(isinstance(n, ast.While) for n in _walk_scope(fn)):
            async_ids.add(id(fn))
            async_names.add(fn.name)

    changed = True
    while changed:
        changed = False
        for fn in funcs:
            if id(fn) in async_ids or not _can_be_async(fn):
                continue
            for n in _walk_scope(fn):
                if isinstance(n, ast.Call) and _call_name(n) in async_names:
                    async_ids.add(id(fn))
                    async_names.add(fn.name)
                    changed = True
                    break
    return async_ids, async_names


def _is_asyncio_run(call):
    f = call.func
    return (
        isinstance(f, ast.Attribute) and f.attr == "run"
        and isinstance(f.value, ast.Name) and f.value.id == "asyncio"
        and len(call.args) == 1
    )


def _frame_stmt(loc):
    node = ast.Expr(ast.Await(ast.Call(ast.Name(FRAME, ast.Load()), [], [])))
    return ast.copy_location(node, loc)


def _guard_stmt(loc):
    node = ast.Expr(ast.Call(ast.Name(GUARD, ast.Load()), [], []))
    return ast.copy_location(node, loc)


class _Transformer(ast.NodeTransformer):
    def __init__(self, async_ids, async_names):
        self.async_ids = async_ids
        self.async_names = async_names
        # "module" — верхний уровень (разрешён top-level await), "async", "sync"
        self.ctx = ["module"]

    def _await_ok(self):
        return self.ctx[-1] in ("module", "async")

    # --- области видимости ---
    def visit_FunctionDef(self, node):
        if id(node) in self.async_ids:
            new = ast.AsyncFunctionDef(**{f: getattr(node, f, None) for f in node._fields})
            ast.copy_location(new, node)
            new.end_lineno = getattr(node, "end_lineno", None)
            new.end_col_offset = getattr(node, "end_col_offset", None)
            self.ctx.append("async")
            self.generic_visit(new)
            self.ctx.pop()
            return new
        self.ctx.append("sync")
        self.generic_visit(node)
        self.ctx.pop()
        return node

    def visit_AsyncFunctionDef(self, node):
        self.ctx.append("async")
        self.generic_visit(node)
        self.ctx.pop()
        return node

    def visit_ClassDef(self, node):
        # Тело класса выполняется синхронно, но методы внутри — свои области.
        self.ctx.append("sync")
        self.generic_visit(node)
        self.ctx.pop()
        return node

    def visit_Lambda(self, node):
        self.ctx.append("sync")
        self.generic_visit(node)
        self.ctx.pop()
        return node

    # --- циклы ---
    def visit_While(self, node):
        self.generic_visit(node)
        stmt = _frame_stmt(node) if self._await_ok() else _guard_stmt(node)
        node.body.insert(0, stmt)
        return node

    def visit_For(self, node):
        self.generic_visit(node)
        node.body.insert(0, _guard_stmt(node))
        return node

    # --- вызовы ---
    def visit_Await(self, node):
        # Ученик уже написал await сам — сам вызов не оборачиваем, только аргументы.
        if isinstance(node.value, ast.Call):
            if _is_asyncio_run(node.value):
                node.value = self.visit(node.value)
                if isinstance(node.value, ast.Await):
                    return node.value
                return node
            self.generic_visit(node.value)
        else:
            node.value = self.visit(node.value)
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        if not self._await_ok():
            return node
        if _is_asyncio_run(node):
            arg = node.args[0]
            if isinstance(arg, ast.Await):
                return arg
            wrapped = ast.Await(ast.Call(ast.Name(MAYBE, ast.Load()), [arg], []))
            return ast.copy_location(wrapped, node)
        if _call_name(node) in self.async_names:
            wrapped = ast.Await(ast.Call(ast.Name(MAYBE, ast.Load()), [node], []))
            return ast.copy_location(wrapped, node)
        return node


def transform_tree(tree):
    async_ids, async_names = _find_async_functions(tree)
    tree = _Transformer(async_ids, async_names).visit(tree)
    ast.fix_missing_locations(tree)
    return tree


def transform_source(source):
    """Разбирает и преобразует код. Бросает SyntaxError при ошибке в коде ученика."""
    tree = ast.parse(source, filename=FILENAME)
    return transform_tree(tree)


def compile_user_code(source):
    tree = transform_source(source)
    return compile(tree, FILENAME, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT, dont_inherit=True)


def transformed_text(source):
    """Текст преобразованного кода — для отладки и тестов."""
    return ast.unparse(transform_source(source))
