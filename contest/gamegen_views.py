# -*- coding: utf-8 -*-
"""Game Generator: уроки, готовые игры, свои игры ученика, просмотр работ учителем. Данные и движок — contest/gamegen/."""
import json
import uuid

from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import gamegen
from .gamegen.ggruntime import spec
from .gamegen.ggruntime.ast_checks import run_ast_checks
from .guest import guest_ok
from .models import GameGenWork, Student

MAX_CODE = 60_000
MAX_GAMES = 30                                          # своих игр у одного ученика
HELP_TRIES = {'hints': 1, 'plan': 2, 'full': 3}         # после скольких проверок открывается помощь


# презентации к урокам: (файл в static/gamegen/pres/, (русское название, казахское)); язык переключается и внутри самой презентации
PRES = [('lesson-1-pygame.html', ('Введение в Pygame: окно, цвета, фигуры', 'Pygame-ге кіріспе: терезе, түстер, фигуралар')),
        ('lesson-1-first-window.html', ('Первое окно в Pygame', 'Pygame-дегі алғашқы терезе')),
        ('lesson-start-game.html', ('Первые игры', 'Алғашқы ойындар'))]


def _tr(d, key, lang):
    return (d.get(key + '_kk') if lang == 'kk' else None) or d.get(key) or ''


def _lang(request):
    from .views import _get_content_lang
    return _get_content_lang(request)


def _works(request):
    """{ключ: работа} без кода — для статусов."""
    if not request.user.is_authenticated:
        return {}
    return {w.key: w for w in GameGenWork.objects.filter(user=request.user).defer('code')}


def _work(request, key):
    return GameGenWork.objects.filter(user=request.user, key=key).first() if request.user.is_authenticated else None


def _page(request, lang, mode, **extra):
    """Данные для редактора (static/gamegen/ide.js)."""
    ui = gamegen.data('ui')[lang]
    v = gamegen.version()
    return {'lang': lang, 'mode': mode, 'checks': [], 'assets': [], 'pyodideUrl': gamegen.PYODIDE, 'strings': ui['strings'],
            'functions': ui['functions'], 'runtime': [{'name': n, 'url': reverse('gamegen_runtime', args=[n]) + '?v=' + v} for n in gamegen.RUNTIME], **extra}


def _editor(request, lang, page, **ctx):
    ui = gamegen.data('ui')[lang]
    return render(request, 'gamegen_ide.html', {'page': page, 's': {k[4:]: v for k, v in ui['strings'].items()}, 'snippets': ui['snippets'], **ctx})


@guest_ok
def home(request):
    lang, works = _lang(request), _works(request)
    groups = []
    for g in gamegen.data('lessons'):
        tasks = []
        for t in g['tasks']:
            done = sum(1 for i in range(1, len(t['steps']) + 1) if (w := works.get(f'{t["slug"]}:{i}')) and w.solved_at)
            n = len(t['steps'])
            tasks.append({'slug': t['slug'], 'level': t['level'], 'title': t['title'][lang], 'about': t['about'][lang], 'n': n, 'done': done,
                          'full': done == n, 'pct': round(100 * done / n), 'pos': min(done + 1, n), 'img': next((s['preview'] for s in reversed(t['steps']) if s['preview']), '')})
        groups.append({'title': g['title'][lang], 'tasks': tasks})
    chapters = [{'slug': c['slug'], 'title': c['title'][lang], 'about': c['about'][lang],
                 'games': [{'key': f'{c["slug"]}-{g["n"]}', 'title': g['title'][lang], 'mine': f'game:{c["slug"]}-{g["n"]}' in works} for g in c['games']]}
                for c in gamegen.data('book')]
    chapters.sort(key=lambda c: c['slug'] in ('window-and-loop', 'pong', 'catch-the-coin'))        # короткие примеры — в конце
    mine = sorted((w for k, w in works.items() if k.startswith('my:')), key=lambda w: w.updated_at, reverse=True)
    ctx = {'groups': groups, 'chapters': chapters, 'mine': mine, 'n_games': len(gamegen.games()),
           'n_done': sum(t['full'] for g in groups for t in g['tasks']), 'n_lessons': len(gamegen.lessons())}
    ctx['pres'] = [(f'gamegen/pres/{f}', t[lang == 'kk']) for f, t in PRES]
    if request.user.is_staff:
        ctx['pupils'] = _pupils(request.user)
        ctx['plans'] = [{'slug': p['slug'], 'n': p['lesson'], 'topic': _tr(p, 'topic', lang)} for p in gamegen.data('plans')['plans']]
    return render(request, 'gamegen.html', ctx)


def _pupil_works(user):
    """Работы учеников, которых видит этот учитель (админ видит всех)."""
    from .views import _managed_classes
    classes = _managed_classes(user)
    qs = Student.objects.filter(user__is_active=True)
    st = {s.user_id: s for s in (qs if classes is None else qs.filter(school_class__in=classes)).only('user_id', 'full_name', 'school_class')}
    return st, GameGenWork.objects.filter(user_id__in=st)


def _title(key, title, lang='ru'):
    if key.startswith('game:'):
        c = gamegen.games().get(key[5:])
        return c[1]['title'][lang] if c else key
    if key.startswith('my:'):
        return title or 'Моя игра'
    slug, _, pos = key.partition(':')
    t = gamegen.lessons().get(slug)
    return t['title'][lang] + (f' · {pos}/{len(t["steps"])}' if len(t['steps']) > 1 else '') if t else key


def _pupils(user):
    st, works = _pupil_works(user)
    rows = {}
    for w in works.defer('code').order_by('-updated_at')[:3000]:
        r = rows.setdefault(w.user_id, {'st': st[w.user_id], 'solved': 0, 'mine': 0, 'at': w.updated_at, 'last': []})
        r['solved'] += bool(w.solved_at)
        r['mine'] += w.key.startswith('my:')
        if len(r['last']) < 4:
            r['last'].append({'id': w.id, 'title': _title(w.key, w.title), 'ok': bool(w.solved_at)})
    return sorted(rows.values(), key=lambda r: (r['st'].school_class, r['st'].full_name))


def _open_step(request, slug, pos):
    t = gamegen.lessons().get(slug)
    if t is None or not 1 <= pos <= len(t['steps']):
        raise Http404
    if pos > 1 and not request.user.is_staff:
        prev = _work(request, f'{slug}:{pos - 1}')
        if prev is None or not prev.solved_at:
            return t, None
    return t, t['steps'][pos - 1]


def _start(request, t, pos):
    s = t['steps'][pos - 1]
    if pos == 1 or (s['starter'] and not s['carry']):
        return s['starter']
    prev = _work(request, f'{t["slug"]}:{pos - 1}')
    return (prev.code if prev else '') or t['steps'][pos - 2]['solution'] or s['starter']


def _help(request, t, s, w):
    tries, free = (w.attempts if w else 0), bool(w and w.solved_at) or request.user.is_staff
    out = {}
    for k, n in HELP_TRIES.items():
        is_open = free or tries >= n or (k == 'plan' and t['open_plan'])
        out[k] = {'open': is_open, 'earned': is_open, 'left': max(n - tries, 0), 'cost': 0}
    return out


@guest_ok
def lesson(request, slug, pos=1):
    lang = _lang(request)
    t, s = _open_step(request, slug, pos)
    if s is None:
        return redirect('gamegen_lesson', slug=slug, pos=1)
    key, works = f'{slug}:{pos}', _works(request)
    w = _work(request, key)
    start, user = _start(request, t, pos), request.user.is_authenticated
    help_state = _help(request, t, s, w)
    slugs = list(gamegen.lessons())
    after = slugs[slugs.index(slug) + 1] if slugs.index(slug) + 1 < len(slugs) else None
    states, prev = [], True
    for i, x in enumerate(t['steps'], 1):
        done = bool((q := works.get(f'{slug}:{i}')) and q.solved_at)
        states.append({'pos': i, 'title': x['title'][lang], 'done': done, 'locked': not (done or prev or request.user.is_staff)})
        prev = done
    page = _page(request, lang, 'task', stepId=key, position=pos, code=(w.code if w else '') or start, startCode=start, checks=s['checks'],
                 plan=s['marks'] if help_state['plan']['open'] else [], help=help_state, filename=f'{slug}_{pos}.py', hasManual=False,
                 passed=bool(w and w.solved_at), listUrl=reverse('gamegen'),
                 helpUrl=reverse('gamegen_help', args=[slug, pos]) if user else '',
                 saveUrl=reverse('gamegen_save') + '?key=' + key if user else '', submitUrl=reverse('gamegen_submit', args=[slug, pos]) if user else '')
    funcs = {f['name']: f for f in gamegen.data('ui')[lang]['functions']}
    return _editor(request, lang, page, kind='lesson', title=t['title'][lang], level=t['level'], step=s, step_title=s['title'][lang], html=s['html'][lang],
                   plan=s['plan'][lang] if s['plan'] and help_state['plan']['open'] else None, has_plan=bool(s['plan']), hints=[h[lang] for h in s['hints']],
                   help=help_state, funcs=[n for n in s['funcs'] if n in funcs], states=states, pos=pos, solved=bool(w and w.solved_at),
                   after=after, full=s['full'] if help_state['full']['open'] else '', has_full=bool(s['full']))


@guest_ok
def ready_game(request, key):
    lang = _lang(request)
    if key not in gamegen.games():
        raise Http404
    chapter, g = gamegen.games()[key]
    w = _work(request, 'game:' + key)
    page = _page(request, lang, 'sandbox', stepId='game:' + key, code=(w.code if w else '') or g['code'], startCode=g['code'], filename=key.replace('-', '_') + '.py',
                 saveUrl=reverse('gamegen_save') + '?key=game:' + key if request.user.is_authenticated else '')
    return _editor(request, lang, page, kind='game', title=g['title'][lang], step_title=g['title'][lang], html=g['html'][lang], chapter=chapter['title'][lang], game_key=key)


@login_required
@require_POST
def my_new(request):
    """Новая своя игра: пустой каркас или копия готовой игры / своей работы."""
    qs = GameGenWork.objects.filter(user=request.user, key__startswith='my:')
    if qs.count() >= MAX_GAMES:
        from django.contrib import messages
        messages.warning(request, f'Можно хранить до {MAX_GAMES} своих игр. Удалите ненужную.')
        return redirect('gamegen')
    src, code = request.POST.get('from', ''), gamegen.start_code()
    title = 'Менің ойыным' if _lang(request) == 'kk' else 'Моя игра'
    if src in gamegen.games():
        old = _work(request, 'game:' + src)
        code, title = (old.code if old else '') or gamegen.games()[src][1]['code'], gamegen.games()[src][1]['title'][_lang(request)]
    w = GameGenWork.objects.create(user=request.user, key='my:' + uuid.uuid4().hex[:12], title=title, code=code)
    return redirect('gamegen_my', wid=w.id)


@login_required
def my_game(request, wid):
    w = get_object_or_404(GameGenWork, id=wid, user=request.user, key__startswith='my:')
    if request.method == 'POST':
        if request.POST.get('action') == 'delete':
            w.delete()
            return redirect('gamegen')
        w.title = (request.POST.get('title') or '').strip()[:80] or w.title
        w.save(update_fields=['title'])
        return redirect('gamegen_my', wid=w.id)
    lang = _lang(request)
    page = _page(request, lang, 'sandbox', stepId=w.key, code=w.code, startCode=gamegen.start_code(), filename='my_game.py', saveUrl=reverse('gamegen_save') + '?key=' + w.key)
    return _editor(request, lang, page, kind='my', title=w.title, work=w)


@login_required
def lesson_plan(request, slug):
    """План урока — только учителю. Данные: contest/gamegen/plans.json."""
    p = next((x for x in gamegen.data('plans')['plans'] if x['slug'] == slug), None)
    if p is None or not request.user.is_staff:
        raise Http404
    lang = _lang(request)
    out = {k: _tr(p, k, lang) for k in ('topic', 'section', 'grade', 'objectives', 'aims')}
    out['stages'] = [{**{k: _tr(s, k, lang) for k in ('name', 'time', 'teacher', 'student', 'assessment', 'resources')},
                      'photos': [{'url': 'gamegen/plan/' + _tr(f, 'src', lang), 'caption': _tr(f, 'caption', lang)} for f in s.get('photos', [])]} for s in p['stages']]
    for s in out['stages']:                          # в данных автора это то строка, то список
        s['assessment'] = '. '.join(s['assessment']) if isinstance(s['assessment'], list) else s['assessment']
    pres = [(f'gamegen/pres/{f}', t[lang == 'kk']) for f, t in PRES if f == p.get('presentation', '') + '.html']
    return render(request, 'gamegen_lessonplan.html', {'p': out, 'pres': pres, 'kk': lang == 'kk'})


@login_required
def pupil_work(request, wid):
    """Учитель смотрит игру ученика: код только для чтения, игру можно запустить."""
    if not request.user.is_staff:
        raise Http404
    st, works = _pupil_works(request.user)
    w = get_object_or_404(works, id=wid)
    lang = _lang(request)
    page = _page(request, lang, 'play', stepId='view', code=w.code, startCode=w.code, filename='game.py', autoRun=False)
    return _editor(request, lang, page, kind='view', title=_title(w.key, w.title, lang), pupil=st[w.user_id], work=w)


def runtime(request, name):
    if name not in gamegen.RUNTIME:
        raise Http404
    r = HttpResponse((gamegen.DIR / 'ggruntime' / name).read_text(encoding='utf-8'), content_type='text/x-python; charset=utf-8')
    r['Cache-Control'] = 'public, max-age=604800'
    return r


def _body(request):
    try:
        d = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return d if isinstance(d, dict) else None


def _code(d):
    c = d.get('code') if d else None
    return c if isinstance(c, str) and len(c) <= MAX_CODE and '\x00' not in c else None


def _valid_key(request, key):
    if key.startswith('game:'):
        return key[5:] in gamegen.games()
    if key.startswith('my:'):
        return GameGenWork.objects.filter(user=request.user, key=key).exists()
    slug, _, pos = key.partition(':')
    return pos.isascii() and pos.isdigit() and len(pos) < 3 and slug in gamegen.lessons() and _open_step(request, slug, int(pos))[1] is not None


@login_required
@require_POST
def save(request):
    key, code = request.GET.get('key', '')[:60], _code(_body(request))
    if code is None or not _valid_key(request, key):
        return JsonResponse({'ok': False}, status=400)
    GameGenWork.objects.update_or_create(user=request.user, key=key, defaults={'code': code})
    return JsonResponse({'ok': True})


@login_required
@require_POST
def submit(request, slug, pos):
    """Проверка шага. Проверки кода сервер делает сам, проверки самой игры (она идёт в браузере) приходят оттуда."""
    lang = _lang(request)
    t, s = _open_step(request, slug, pos)
    d = _body(request)
    code = _code(d)
    if s is None or code is None:
        return JsonResponse({'ok': False, 'error': 'bad request'}, status=400)
    try:
        server = run_ast_checks(code, s['checks'], lang)
    except (RecursionError, MemoryError, ValueError):
        return JsonResponse({'ok': False, 'error': 'bad code'}, status=400)
    raw = d.get('results') if isinstance(d.get('results'), list) else []
    client = {r['index']: r for r in raw if isinstance(r, dict) and isinstance(r.get('index'), int)}
    results = []
    for i, c in enumerate(s['checks']):
        if spec.check_kind(c) == 'ast':
            ok, msg = server[i]['ok'], server[i]['msg']
        else:
            ok, msg = (client.get(i) or {}).get('ok') is True, str((client.get(i) or {}).get('msg', ''))[:500]
        results.append({'index': i, 'type': c.get('type'), 'ok': ok, 'msg': msg})
    passed = bool(results) and all(r['ok'] for r in results)
    w, _ = GameGenWork.objects.get_or_create(user=request.user, key=f'{slug}:{pos}')
    # одинаковый код два раза подряд за попытку не считаем — помощь открывается за разные попытки
    fresh = w.checked != (mark := str(hash_code(code)))
    GameGenWork.objects.filter(id=w.id).update(code=code, checked=mark, attempts=F('attempts') + (1 if fresh else 0), updated_at=timezone.now(),
                                               **({'solved_at': timezone.now()} if passed and not w.solved_at else {}))
    w.refresh_from_db()
    last = pos == len(t['steps'])
    return JsonResponse({'ok': True, 'passed': passed, 'results': results, 'status': 'solved', 'coins_awarded': 0, 'free_help': bool(w.solved_at),
                         'help': _help(request, t, s, w), 'task_complete': passed and last,
                         'next_url': reverse('gamegen_lesson', args=[slug, pos + 1]) if passed and not last else None})


def hash_code(code):
    import hashlib
    return hashlib.sha1(code.strip().encode()).hexdigest()[:16]


@login_required
@require_POST
def help_open(request, slug, pos):
    """План и полный код: открываются бесплатно после попыток."""
    from django.template.loader import render_to_string
    lang = _lang(request)
    t, s = _open_step(request, slug, pos)
    kind = (_body(request) or {}).get('kind')
    if s is None or kind not in ('plan', 'full'):
        return JsonResponse({'ok': False, 'error': 'bad request'}, status=400)
    st = _help(request, t, s, _work(request, f'{slug}:{pos}'))[kind]
    if not st['open']:
        n = st['left']
        return JsonResponse({'ok': False, 'error': f'Алдымен өзің байқап көр: тағы {n} тексеруден кейін ашылады.' if lang == 'kk'
                             else f'Сначала попробуй сам: откроется после {n} проверок.'.replace('после 1 проверок', 'после ещё одной проверки')}, status=400)
    if kind == 'full':
        return JsonResponse({'ok': True, 'html': s['full']})
    ui = gamegen.data('ui')[lang]['strings']
    html = render_to_string('gamegen_plan.html', {'plan': s['plan'][lang] if s['plan'] else [], 's': {k[4:]: v for k, v in ui.items()}}, request=request)
    return JsonResponse({'ok': True, 'html': html, 'plan': s['marks']})
