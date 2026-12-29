# -*- coding: utf-8 -*-
"""Game Generator: ученики пишут игры на Python (pygame) прямо в браузере.
Движок, уроки и готовые игры — из проекта Абишева Ернара (github.com/yerekeeee/game-generator), с его разрешения.
Данные выгружены в JSON: lessons.json (уроки с проверками), book.json (готовые игры), ui.json (тексты редактора).
ggruntime/ работает и в браузере (Pyodide), и на сервере: проверки кода сервер повторяет сам."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).parent
RUNTIME = ('__init__.py', 'messages.py', 'spec.py', 'transform.py', 'ast_checks.py', 'canon.py', 'harness.py')
PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/'


@lru_cache(maxsize=None)
def data(name):
    return json.loads((DIR / f'{name}.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def start_code():
    return (DIR / 'start.py.txt').read_text(encoding='utf-8')


@lru_cache(maxsize=1)
def version():
    return hashlib.sha1(b''.join((DIR / 'ggruntime' / n).read_bytes() for n in RUNTIME)).hexdigest()[:10]


@lru_cache(maxsize=1)
def lessons():
    """{slug: урок} по порядку."""
    return {t['slug']: t for g in data('lessons') for t in g['tasks']}


@lru_cache(maxsize=1)
def games():
    """{'arcade-3': (раздел, игра)} по порядку."""
    return {f'{c["slug"]}-{g["n"]}': (c, g) for c in data('book') for g in c['games']}
