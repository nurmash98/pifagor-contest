"""Мастерская игр: виды игр кроме одного HTML-файла.

html       — один HTML-файл (как раньше), до 5 МБ
zip        — архив с index.html и файлами (картинки, звуки, js) — подходит для GDevelop / Construct, до 25 МБ
scratch    — файл Scratch .sb3, запускается у нас плеером TurboWarp (Scaffolding), до 15 МБ
scratchurl — ссылка на опубликованный проект scratch.mit.edu (окно Scratch)
python     — текстовая игра на Python (input/print), работает в браузере (Pyodide)
link       — ссылка на игру на другом сайте (открывается в новой вкладке)

Файлы из архива и .sb3 отдаются по подписанной ссылке без входа: игра работает в песочнице (iframe sandbox
без allow-same-origin), и браузер не отправляет туда куки. Ссылка живёт 12 часов.
"""
import io
import json
import mimetypes
import posixpath
import re
import zipfile
from collections import OrderedDict

from django.core import signing
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.urls import reverse

from .models import WorkshopGame

MAX_ZIP = 25_000_000
MAX_SB3 = 15_000_000
MAX_UNZIPPED = 80_000_000
MAX_FILES = 800
MAX_PY = 100_000
TOKEN_AGE = 12 * 3600
SCAFFOLDING = 'https://cdn.jsdelivr.net/npm/@turbowarp/packager@3.14.0/dist/scaffolding/scaffolding-min.js'
PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/'
KINDS = dict(WorkshopGame.KIND_CHOICES)
BLOB_KINDS = ('zip', 'scratch')
_SALT = 'workshop-asset'


# ---------- проверка загрузок ----------
def _zip_root(names):
    """Папка, где лежит index.html: корень архива или единственная папка верхнего уровня."""
    if 'index.html' in names:
        return ''
    tops = {n.split('/', 1)[0] for n in names if '/' in n}
    if len(tops) == 1:
        top = tops.pop() + '/'
        if top + 'index.html' in names:
            return top
    return None


def check_zip(data):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in z.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, ValueError, OSError):
        return 'Это не ZIP-архив. Упакуйте папку с игрой в .zip.'
    if len(infos) > MAX_FILES:
        return f'В архиве больше {MAX_FILES} файлов.'
    if sum(i.file_size for i in infos) > MAX_UNZIPPED:
        return 'Распакованный архив больше 80 МБ.'
    names = [i.filename for i in infos]
    if any(n.startswith('/') or '..' in n.split('/') or '\\' in n for n in names):
        return 'В архиве странные пути к файлам.'
    if _zip_root(names) is None:
        return 'В архиве нет файла index.html (он должен быть в корне архива или в единственной папке).'
    return None


def check_sb3(data):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        json.loads(z.read('project.json'))
    except (zipfile.BadZipFile, KeyError, ValueError, OSError):
        return 'Это не проект Scratch 3. В Scratch выберите «Файл → Сохранить на компьютер» и загрузите файл .sb3.'
    return None


SCRATCH_RE = re.compile(r'^(?:https?://)?(?:www\.)?scratch\.mit\.edu/projects/(\d{1,12})', re.I)


def scratch_id(url):
    m = SCRATCH_RE.match((url or '').strip())
    return m.group(1) if m else None


def clean_link(url):
    url = (url or '').strip()[:400]
    if url and not url.lower().startswith(('http://', 'https://')):
        url = 'https://' + url
    if not url or ' ' in url or '.' not in url.split('//', 1)[1].split('/', 1)[0]:
        return None
    return url


# ---------- подписанные ссылки на файлы игры ----------
def make_token(game, new=False):
    return signing.dumps({'g': game.id, 'n': 1 if new else 0}, salt=_SALT, compress=True)


def read_token(token):
    try:
        d = signing.loads(token, salt=_SALT, max_age=TOKEN_AGE)
        return int(d['g']), bool(d.get('n'))
    except (signing.BadSignature, KeyError, ValueError, TypeError):
        raise Http404


_cache = OrderedDict()      # (id, blob_ver, new, upd_at) -> bytes; держим пару последних архивов в памяти


def _blob(game_id, new):
    g = WorkshopGame.objects.filter(id=game_id).only('id', 'blob_ver', 'upd_at', 'kind', 'upd').first()
    if g is None:
        raise Http404
    key = (g.id, g.blob_ver, new, g.upd_at)
    if key in _cache:
        _cache.move_to_end(key)
        return g, _cache[key]
    field = 'upd_blob' if new else 'blob'
    data = WorkshopGame.objects.filter(id=game_id).values_list(field, flat=True).first()
    if new and not data:
        data = WorkshopGame.objects.filter(id=game_id).values_list('blob', flat=True).first()
    if not data:
        raise Http404
    data = bytes(data)
    _cache[key] = data
    while len(_cache) > 3:
        _cache.popitem(last=False)
    return g, data


def asset_csp(host):
    h = host
    return (f"sandbox allow-scripts allow-pointer-lock; default-src 'none'; "
            f"script-src {h} 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob: data:; "
            f"style-src {h} 'unsafe-inline' blob: data:; img-src {h} data: blob:; media-src {h} data: blob:; "
            f"font-src {h} data:; connect-src {h} data: blob:; worker-src {h} blob:; "
            f"frame-src 'none'; form-action 'none'; base-uri {h}; frame-ancestors 'self'")


def asset(request, token, path):
    """Файл игры из архива (zip) или проект .sb3 (scratch). Без входа — по подписанной ссылке."""
    game_id, new = read_token(token)
    g, data = _blob(game_id, new)
    kind = (g.upd or {}).get('kind', g.kind) if new else g.kind
    if kind == 'scratch':
        if path != 'project.sb3':
            raise Http404
        body, ctype = data, 'application/octet-stream'
    else:
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            names = z.namelist()
            root = _zip_root(names) or ''
            path = posixpath.normpath(path or 'index.html').lstrip('/')
            if path.startswith('..'):
                raise Http404
            body = z.read(root + path)
        except (KeyError, zipfile.BadZipFile):
            raise Http404
        ctype = mimetypes.guess_type(path)[0] or 'application/octet-stream'
        if path.endswith(('.js', '.mjs')):
            ctype = 'text/javascript'
        elif path.endswith('.wasm'):
            ctype = 'application/wasm'
        elif path.endswith('.json'):
            ctype = 'application/json'
        if ctype.startswith('text/') or ctype in ('text/javascript',):
            ctype += '; charset=utf-8'
    resp = HttpResponse(body, content_type=ctype)
    resp['Access-Control-Allow-Origin'] = '*'          # песочница = «чужой» источник: fetch/модули требуют CORS
    resp['Cross-Origin-Resource-Policy'] = 'cross-origin'
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Cache-Control'] = 'private, max-age=600'
    if ctype.startswith('text/html'):
        resp['Content-Security-Policy'] = asset_csp(request.get_host())
    return resp


# ---------- страницы-обёртки для iframe ----------
SCRATCH_CSP = ("sandbox allow-scripts allow-pointer-lock; default-src 'none'; "
               "script-src https://cdn.jsdelivr.net 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob: data:; "
               "style-src 'unsafe-inline' blob: data:; img-src data: blob:; media-src data: blob:; font-src data:; "
               "connect-src {host} data: blob:; worker-src blob:; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")
PYTHON_CSP = ("sandbox allow-scripts; default-src 'none'; "
              "script-src https://cdn.jsdelivr.net 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:; "
              "style-src 'unsafe-inline'; connect-src https://cdn.jsdelivr.net; worker-src blob:; img-src data:; "
              "form-action 'none'; base-uri 'none'; frame-ancestors 'self'")


def frame_response(request, game, kind, source, new):
    """Ответ для iframe игры не-HTML вида. None — если нужен обычный HTML."""
    if kind in ('zip', 'scratch'):
        token = make_token(game, new)
        if kind == 'zip':
            from django.shortcuts import redirect
            return redirect(reverse('workshop_asset', args=[token, 'index.html']))
        resp = render(request, 'workshop_scratch_frame.html', {
            'sb3_url': reverse('workshop_asset', args=[token, 'project.sb3']), 'scaffolding': SCAFFOLDING})
        resp['Content-Security-Policy'] = SCRATCH_CSP.format(host=request.get_host())
        return resp
    if kind == 'python':
        resp = render(request, 'workshop_python_frame.html', {'code': source, 'pyodide': PYODIDE})
        resp['Content-Security-Policy'] = PYTHON_CSP
        return resp
    if kind in ('scratchurl', 'link'):
        raise Http404          # эти виды показываются без нашего iframe
    return None
