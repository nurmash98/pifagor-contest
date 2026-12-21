"""MCP-сервер Pifagor: учитель подключает его в Claude как «коннектор» и спрашивает про своих учеников,
отправки, СОР/СОЧ и списывание прямо в чате.

Протокол: MCP Streamable HTTP (JSON-RPC 2.0 через POST, ответ — application/json).
Адрес: https://<сайт>/mcp/<секретный ключ>/ — ключ у каждого учителя свой (страница /teacher/mcp/).
Учитель видит только свои классы, админ — всю школу. Все инструменты только читают данные.
"""
import json
import re
import secrets
from collections import Counter, defaultdict
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .models import Attempt, Exam, McpToken, Student, Submission, Tag, Task, Teacher

PROTOCOLS = ('2025-06-18', '2025-03-26', '2024-11-05')
SERVER_INFO = {'name': 'pifagor-contest', 'title': 'Pifagor Contest', 'version': '1.0'}
INSTRUCTIONS = ('Школьная платформа по информатике Pifagor Contest. Инструменты читают данные учеников классов '
                'этого учителя: задачи, отправки кода, СОР/СОЧ, подготовку к ним и признаки списывания. '
                'Сначала вызови list_classes или find_students, чтобы узнать id учеников. Отвечай учителю по-русски.')


# ---------------------------------------------------------------- доступ
def _classes(user):
    if user.is_superuser:
        return None
    t = Teacher.objects.filter(user=user).first()
    return t.class_list() if t else []


def _students(user):
    cls = _classes(user)
    qs = Student.objects.all()
    return qs if cls is None else qs.filter(school_class__in=cls)


def _student(user, sid):
    s = _students(user).filter(id=sid).first()
    if s is None:
        raise ToolError(f'Ученик {sid} не найден среди ваших классов.')
    return s


class ToolError(Exception):
    pass


def _loc(dt):
    return timezone.localtime(dt).strftime('%d.%m.%Y %H:%M') if dt else None


def _int(args, key, default, lo, hi):
    try:
        v = int(args.get(key, default))
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v))


def _quarter_start():
    from . import quarters
    q = quarters.current()
    return q['start'] if q and q.get('start') else timezone.now() - timedelta(days=60)


# ---------------------------------------------------------------- инструменты
def t_list_classes(user, args):
    cls = _classes(user)
    qs = _students(user).values('school_class').annotate(n=Count('id')).order_by('school_class')
    return {'classes': [{'class': r['school_class'], 'students': r['n']} for r in qs if r['school_class']],
            'scope': 'вся школа' if cls is None else 'классы учителя'}


def t_find_students(user, args):
    qs = _students(user)
    if args.get('school_class'):
        qs = qs.filter(school_class__iexact=args['school_class'].strip())
    if args.get('name'):
        for w in str(args['name']).split():
            qs = qs.filter(full_name__icontains=w)
    limit = _int(args, 'limit', 60, 1, 300)
    start = _quarter_start()
    qs = qs.annotate(
        solved=Count('submissions', filter=Q(submissions__score=10, submissions__is_graded=True), distinct=True),
        solved_q=Count('submissions', filter=Q(submissions__score=10, submissions__is_graded=True,
                                               submissions__updated_at__gte=start), distinct=True),
    ).order_by('school_class', 'full_name')[:limit]
    return {'students': [{'id': s.id, 'name': s.full_name, 'class': s.school_class, 'solved_total': s.solved,
                          'solved_this_quarter': s.solved_q, 'last_seen': _loc(s.last_seen)} for s in qs]}


def _paste(a):
    n = len(re.sub(r'\s', '', a.code or ''))
    return a.key_count is not None and n >= 60 and a.key_count < 0.25 * n


def _integrity(student, since):
    atts = list(Attempt.objects.filter(submission__student=student, submitted_at__gte=since)
                .select_related('submission__task').order_by('submitted_at'))
    seen, solved, conveyor, prev = set(), [], [], None
    for a in atts:
        if a.score == 10 and a.submission.task_id not in seen:
            seen.add(a.submission.task_id)
            gap = (a.submitted_at - prev).total_seconds() if prev else 1e9
            if gap <= 45 and (a.key_count or 0) < 10:
                conveyor.append(a)
            solved.append(a)
        prev = a.submitted_at
    pasted = [a for a in solved if _paste(a)]
    times = [a.submitted_at for a in solved]
    burst, burst_at = 0, None
    for i in range(len(times)):
        j = i
        while j + 1 < len(times) and times[j + 1] - times[i] <= timedelta(minutes=10):
            j += 1
        if j - i + 1 > burst:
            burst, burst_at = j - i + 1, times[i]
    n = len(solved) or 1
    return dict(attempts=len(atts), solved=len(solved), pasted=len(pasted), pasted_pct=round(len(pasted) * 100 / n),
                conveyor=len(conveyor), conveyor_pct=round(len(conveyor) * 100 / n),
                conveyor_days=sorted({timezone.localtime(a.submitted_at).strftime('%d.%m') for a in conveyor}),
                max_in_10_min=burst, max_burst_at=_loc(burst_at),
                levels=dict(Counter(a.submission.task.level for a in solved)))


def t_student_activity(user, args):
    s = _student(user, args.get('student_id'))
    days = args.get('days')
    since = timezone.now() - timedelta(days=_int(args, 'days', 30, 1, 365)) if days else _quarter_start()
    info = _integrity(s, since)
    per_day = Counter(timezone.localtime(t).strftime('%d.%m') for t in
                      Attempt.objects.filter(submission__student=s, submitted_at__gte=since).values_list('submitted_at', flat=True))
    return {'student': {'id': s.id, 'name': s.full_name, 'class': s.school_class, 'last_seen': _loc(s.last_seen)},
            'since': _loc(since), **info, 'attempts_per_day': dict(sorted(per_day.items(), key=lambda x: x[0][3:] + x[0][:2]))}


def t_student_submissions(user, args):
    s = _student(user, args.get('student_id'))
    qs = Attempt.objects.filter(submission__student=s).select_related('submission__task').order_by('-submitted_at')
    if args.get('task_id'):
        qs = qs.filter(submission__task_id=args['task_id'])
    if args.get('only_solved'):
        qs = qs.filter(score=10)
    limit = _int(args, 'limit', 20, 1, 100)
    out = []
    for a in qs[:limit]:
        n = len(re.sub(r'\s', '', a.code or ''))
        out.append({'time': _loc(a.submitted_at), 'task_id': a.submission.task_id, 'task': a.submission.task.title,
                    'level': a.submission.task.level, 'attempt_no': a.number, 'score': a.score,
                    'tests': f'{a.tests_passed}/{a.tests_total}' if a.tests_total else None,
                    'code_chars': n, 'keys_typed': a.key_count, 'looks_pasted': _paste(a),
                    'code': (a.code or '')[:3000] if args.get('with_code', True) else None})
    return {'student': s.full_name, 'class': s.school_class, 'submissions': out}


def t_cheating_check(user, args):
    if args.get('student_ids'):
        students = [_student(user, i) for i in args['student_ids'][:40]]
    elif args.get('school_class'):
        students = list(_students(user).filter(school_class__iexact=args['school_class'].strip()))
    else:
        raise ToolError('Укажите school_class или student_ids.')
    since = timezone.now() - timedelta(days=_int(args, 'days', 30, 1, 365)) if args.get('days') else _quarter_start()
    rows = []
    for s in students:
        r = _integrity(s, since)
        risk = 'high' if (r['conveyor_pct'] >= 20 or r['pasted_pct'] >= 60) and r['solved'] >= 10 else \
               'medium' if r['conveyor'] >= 5 or r['pasted_pct'] >= 45 else 'low'
        rows.append({'id': s.id, 'name': s.full_name, 'class': s.school_class, 'risk': risk, **r})
    rows.sort(key=lambda r: ({'high': 0, 'medium': 1, 'low': 2}[r['risk']], -r['conveyor_pct']))
    return {'since': _loc(since), 'students': rows,
            'legend': 'pasted — решение вставлено (нажатий клавиш < 25% длины кода); conveyor — задача решена '
                      '≤45 с после предыдущей почти без набора; обычно по школе: вставка ~35%, конвейер ~7%.'}


def t_search_tasks(user, args):
    qs = Task.objects.filter(hidden=False) | Task.objects.filter(exam_only=True)
    if args.get('query'):
        for w in str(args['query']).split():
            qs = qs.filter(Q(title__icontains=w) | Q(description__icontains=w))
    if args.get('tag'):
        qs = qs.filter(tags__name__iexact=args['tag'])
    if args.get('level'):
        qs = qs.filter(level=str(args['level']).upper()[:1])
    qs = qs.distinct().prefetch_related('tags').order_by('level', 'title')[:_int(args, 'limit', 30, 1, 100)]
    return {'tasks': [{'id': t.id, 'title': t.title, 'level': t.level, 'tags': [g.name for g in t.tags.all()],
                       'exam_only': t.exam_only} for t in qs]}


def t_get_task(user, args):
    t = Task.objects.filter(id=args.get('task_id')).prefetch_related('tags').first()
    if t is None:
        raise ToolError('Задача не найдена.')
    stats = Submission.objects.filter(task=t, student__in=_students(user)).aggregate(
        tried=Count('id'), solved=Count('id', filter=Q(score=10)))
    return {'id': t.id, 'title': t.title, 'level': t.level, 'tags': [g.name for g in t.tags.all()],
            'description': t.description, 'input_example': t.input_example, 'output_example': t.output_example,
            'tests': len(t.test_cases or []), 'hidden': t.hidden, 'exam_only': t.exam_only,
            'my_students_tried': stats['tried'], 'my_students_solved': stats['solved']}


def t_list_exams(user, args):
    cls = _classes(user)
    qs = Exam.objects.exclude(kind='OLYM').order_by('-start_at')
    if cls is not None:
        qs = qs.filter(school_class__in=cls)
    if args.get('school_class'):
        qs = qs.filter(school_class__iexact=args['school_class'].strip())
    now = timezone.now()
    return {'exams': [{'id': e.id, 'kind': e.kind, 'title': e.title, 'class': e.school_class, 'start': _loc(e.start_at),
                       'minutes': e.duration_minutes, 'status': 'прошёл' if e.start_at <= now else 'впереди'}
                      for e in qs[:_int(args, 'limit', 30, 1, 200)]]}


def _exam(user, eid):
    e = Exam.objects.filter(id=eid).exclude(kind='OLYM').first()
    cls = _classes(user)
    if e is None or (cls is not None and e.school_class not in cls):
        raise ToolError('СОР/СОЧ не найден среди ваших классов.')
    return e


def t_exam_results(user, args):
    from .exam_report import analyse
    a = analyse(_exam(user, args.get('exam_id')))
    return {'exam': a['exam'].title, 'class': a['exam'].school_class, 'start': _loc(a['exam'].start_at),
            'students_total': a['total'], 'wrote': a['wrote'], 'avg': a['avg'], 'max': a['max'], 'min': a['min'],
            'high': a['high'], 'mid': a['mid'], 'low': a['low'], 'absent': a['absent'],
            'grades': [{'name': r['name'], 'grade': r['grade']} for r in a['rows']],
            'per_task': [{'task': t['letter'], 'avg': t['avg'], 'full': t['full'], 'zero': t['zero'], 'titles': t['titles']}
                         for t in a['tasks']]}


def t_exam_prep(user, args):
    from .exam_prep import WINDOWS, analyse
    days = _int(args, 'days', 7, 1, 14)
    days = days if days in WINDOWS else 7
    a = analyse(_exam(user, args.get('exam_id')), days)
    return {'exam': a['exam'].title, 'class': a['exam'].school_class, 'days_before': days,
            'topics': [t.name for t in a['tags']], 'ready': a['ready'], 'some': a['some'], 'none': a['none'],
            'activity_change_pct': a['change'], 'avg_grade_by_group': {'ready': a['grade_ready'], 'some': a['grade_some'], 'none': a['grade_none']},
            'per_day': [{'day': d['day'].strftime('%d.%m'), 'submissions': d['n'], 'students': d['people']} for d in a['chart']],
            'students': [{'name': r['student'].full_name, 'state': r['state'], 'submissions': r['win'], 'on_topic': r['topic'],
                          'solved': r['solved'], 'days_active': r['days'], 'usual': r['base'], 'grade': r['grade']} for r in a['rows']]}


def t_task_stats(user, args):
    """Какие задачи хуже всего решают ученики класса."""
    qs = Submission.objects.filter(student__in=_students(user))
    if args.get('school_class'):
        qs = qs.filter(student__school_class__iexact=args['school_class'].strip())
    if args.get('tag'):
        qs = qs.filter(task__tags__name__iexact=args['tag'])
    rows = (qs.values('task_id', 'task__title', 'task__level')
            .annotate(tried=Count('id', distinct=True), solved=Count('id', filter=Q(score=10), distinct=True), last=Max('updated_at'))
            .filter(tried__gte=_int(args, 'min_tried', 3, 1, 100)))
    out = [{'task_id': r['task_id'], 'title': r['task__title'], 'level': r['task__level'], 'tried': r['tried'],
            'solved': r['solved'], 'solved_pct': round(r['solved'] * 100 / r['tried'])} for r in rows]
    out.sort(key=lambda r: (r['solved_pct'], -r['tried']))
    return {'hardest': out[:_int(args, 'limit', 20, 1, 100)]}


STR, INT = {'type': 'string'}, {'type': 'integer'}
TOOLS = {
    'list_classes': (t_list_classes, 'Список классов учителя и число учеников в каждом.', {}, []),
    'find_students': (t_find_students, 'Найти учеников по классу и/или имени. Даёт id, число решённых задач (всего и в этой четверти), когда был на сайте.',
                      {'school_class': STR, 'name': STR, 'limit': INT}, []),
    'student_activity': (t_student_activity, 'Активность ученика: попытки, решённые задачи по уровням, сколько решений вставлено, «конвейер» (быстрые решения без набора), отправки по дням. По умолчанию — с начала четверти.',
                         {'student_id': INT, 'days': INT}, ['student_id']),
    'student_submissions': (t_student_submissions, 'Последние отправки ученика с кодом, баллом, временем и числом нажатий клавиш (видно, набран код или вставлен).',
                            {'student_id': INT, 'task_id': INT, 'only_solved': {'type': 'boolean'}, 'with_code': {'type': 'boolean'}, 'limit': INT}, ['student_id']),
    'cheating_check': (t_cheating_check, 'Проверка на списывание для класса или списка учеников: доля вставленных решений, «конвейер», максимум задач за 10 минут, оценка риска.',
                       {'school_class': STR, 'student_ids': {'type': 'array', 'items': INT}, 'days': INT}, []),
    'search_tasks': (t_search_tasks, 'Поиск задач по словам, тегу (например for, if, while) и уровню A/B/C.',
                     {'query': STR, 'tag': STR, 'level': STR, 'limit': INT}, []),
    'get_task': (t_get_task, 'Условие задачи, примеры, число тестов и сколько ваших учеников её пробовали/решили.', {'task_id': INT}, ['task_id']),
    'task_stats': (t_task_stats, 'Самые трудные задачи для ваших учеников (меньше всего решивших), можно по классу и тегу.',
                   {'school_class': STR, 'tag': STR, 'min_tried': INT, 'limit': INT}, []),
    'list_exams': (t_list_exams, 'Список СОР/СОЧ ваших классов (id, класс, дата).', {'school_class': STR, 'limit': INT}, []),
    'exam_results': (t_exam_results, 'Результаты СОР/СОЧ: оценки учеников, средний балл, уровни, разбор по заданиям.', {'exam_id': INT}, ['exam_id']),
    'exam_prep': (t_exam_prep, 'Готовились ли ученики к СОР/СОЧ: активность за N дней (1,2,3,7,14) до работы, по теме, статус каждого и оценки после.',
                  {'exam_id': INT, 'days': INT}, ['exam_id']),
}


def _tool_list():
    return [{'name': n, 'description': d, 'inputSchema': {'type': 'object', 'properties': p, 'required': r},
             'annotations': {'readOnlyHint': True}} for n, (_, d, p, r) in TOOLS.items()]


def _handle(msg, user):
    method, mid, params = msg.get('method'), msg.get('id'), msg.get('params') or {}
    if mid is None:                                  # уведомление — ответ не нужен
        return None
    ok = lambda result: {'jsonrpc': '2.0', 'id': mid, 'result': result}
    if method == 'initialize':
        v = params.get('protocolVersion')
        return ok({'protocolVersion': v if v in PROTOCOLS else PROTOCOLS[0], 'serverInfo': SERVER_INFO,
                   'capabilities': {'tools': {'listChanged': False}}, 'instructions': INSTRUCTIONS})
    if method == 'ping':
        return ok({})
    if method == 'tools/list':
        return ok({'tools': _tool_list()})
    if method == 'tools/call':
        name, args = params.get('name'), params.get('arguments') or {}
        if name not in TOOLS:
            return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32602, 'message': f'Нет инструмента {name}'}}
        try:
            data = TOOLS[name][0](user, args)
            return ok({'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False, default=str)}],
                       'structuredContent': data, 'isError': False})
        except ToolError as e:
            return ok({'content': [{'type': 'text', 'text': str(e)}], 'isError': True})
    if method in ('resources/list', 'prompts/list'):
        return ok({method.split('/')[0]: []})
    return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': f'Метод {method} не поддерживается'}}


def _log(request, note):
    """Короткий журнал MCP-запросов (~/pifagor-data/mcp.log) — видно, доходит ли Claude до сайта."""
    import os
    path = os.path.join(os.path.expanduser('~'), 'pifagor-data', 'mcp.log')
    try:
        if os.path.isdir(os.path.dirname(path)) and (not os.path.exists(path) or os.path.getsize(path) < 2_000_000):
            with open(path, 'a', encoding='utf-8') as f:
                f.write('%s %s %s ua=%s accept=%s %s\n' % (
                    timezone.localtime().strftime('%d.%m %H:%M:%S'), request.method, request.path[:12] + '…',
                    request.META.get('HTTP_USER_AGENT', '')[:60], request.META.get('HTTP_ACCEPT', '')[:60], note))
    except OSError:
        pass


@csrf_exempt
def mcp_endpoint(request, key):
    tok = McpToken.objects.select_related('user').filter(key=key, active=True).first()
    try:
        peek = json.loads(request.body or b'{}').get('method', '') if request.method == 'POST' else ''
    except (ValueError, AttributeError):
        peek = '?'
    _log(request, ('ok ' if tok else 'BAD-KEY ') + str(peek))
    if tok is None or not tok.user.is_active or not tok.user.is_staff:
        raise Http404
    if request.method == 'GET':
        return HttpResponse(status=405, headers={'Allow': 'POST'})
    if request.method == 'DELETE':
        return HttpResponse(status=204)
    if request.method != 'POST':
        return HttpResponse(status=405)
    try:
        body = json.loads(request.body or b'null')
    except ValueError:
        return JsonResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}, status=400)
    McpToken.objects.filter(id=tok.id).update(last_used=timezone.now())
    if isinstance(body, list):
        out = [r for r in (_handle(m, tok.user) for m in body if isinstance(m, dict)) if r]
        return JsonResponse(out, safe=False) if out else HttpResponse(status=202)
    if not isinstance(body, dict):
        return JsonResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}, status=400)
    r = _handle(body, tok.user)
    resp = JsonResponse(r, json_dumps_params={'ensure_ascii': False}) if r else HttpResponse(status=202)
    if body.get('method') == 'initialize':
        resp['Mcp-Session-Id'] = secrets.token_hex(16)
    return resp


@login_required
def mcp_settings(request):
    """Страница учителя: свой адрес MCP-сервера для Claude, создать / сменить / выключить."""
    if not request.user.is_staff:
        raise Http404
    tok = McpToken.objects.filter(user=request.user).first()
    if request.method == 'POST':
        action = request.POST.get('action')
        if action in ('create', 'rotate'):
            if tok is None:
                tok = McpToken(user=request.user)
            tok.key, tok.active = secrets.token_urlsafe(24), True
            tok.save()
        elif action == 'off' and tok:
            tok.active = False
            tok.save()
        return redirect('mcp_settings')
    url = request.build_absolute_uri(f'/mcp/{tok.key}/') if tok and tok.active else None
    if url and url.startswith('http://') and not request.get_host().startswith(('127.', 'localhost')):
        url = 'https://' + url[7:]
    return render(request, 'mcp_settings.html', {'tok': tok, 'url': url, 'tools': _tool_list()})


def well_known(request, rest):
    """Claude сначала ищет OAuth (/.well-known/oauth-…). Отвечаем 404 JSON — значит, вход не нужен."""
    _log(request, 'well-known ' + rest[:60])
    return JsonResponse({'error': 'not_found'}, status=404)
