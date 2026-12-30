"""Подозрительные аккаунты: список для учителя и блокировка/разблокировка ученика.

Решение считается «слишком быстрым», если первая отправка по задаче пришла не позже
FAST_SOLVE_SECONDS после открытия задачи и прошла ВСЕ автотесты (10/10). Ученик попадает в
список, когда таких задач у него не меньше FAST_SOLVE_MIN_TASKS. Система только помечает —
блокирует (is_active=False) всегда учитель."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .models import Attempt, LoginEvent, Student
from .views import _managed_classes, _managed_student_or_none

BLOCK_HOURS = 72               # срок временной блокировки
FAST_SOLVE_SECONDS = 15
FAST_SOLVE_MIN_TASKS = 3


def fast_solves(students_qs):
    """{student_id: [(задача, секунд, попытка), ...]} — быстрые первые решения (10/10)."""
    result = {}
    attempts = (Attempt.objects.filter(number=1, score=10, submission__student__in=students_qs)
                .select_related('submission__task', 'submission__student')
                .order_by('submission__student_id', 'submitted_at'))
    for a in attempts:
        sub = a.submission
        seconds = (a.submitted_at - sub.created_at).total_seconds()
        if 0 <= seconds <= FAST_SOLVE_SECONDS:
            result.setdefault(sub.student_id, []).append((sub.task, round(seconds), a))
    return result


AUTOMATION_MARKERS = ('headless', 'selenium', 'playwright', 'puppeteer', 'phantomjs',
                      'webdriver', 'python-requests', 'curl/', 'httpx', 'aiohttp')
PASTE_SINCE = (2026, 12, 1)    # вставленный код смотрим с этого дня
PASTE_MIN_CHARS = 60           # короткий код не судим
PASTE_SHARE = 0.25             # нажатий меньше четверти длины кода — код вставлен, а не набран
PASTE_SHOWN = 10               # сколько решений показываем у ученика
PASTE_MIN_TASKS, PASTE_MIN_PCT = 5, 50   # вставка бывает у всех (~35 %), поэтому в список — с 5 задач и от половины решённых
NO_ACTIVITY_MIN_ATTEMPTS = 2   # отправок, при которых страницу «никто не трогал»


def pasted_solves(students_qs):
    """{student_id: {'solved': решено с PASTE_SINCE, 'items': [(id попытки, знаков, нажатий)]}} — новые сверху.
    Смотрим первое решение задачи на 10/10. Нажатия складываем по всем попыткам этой задачи: кто набрал код,
    ошибся и поправил одну букву, тот не вставлял. Где браузер нажатия не прислал — не судим."""
    from datetime import datetime
    from django.utils import timezone
    since = timezone.make_aware(datetime(*PASTE_SINCE))
    solved_subs = Attempt.objects.filter(submission__student__in=students_qs, score=10, submitted_at__gte=since).values('submission_id')
    out, keys, done = {}, {}, set()
    for a in (Attempt.objects.filter(submission_id__in=solved_subs)
              .values_list('id', 'submission_id', 'submission__student_id', 'score', 'submitted_at', 'key_count', 'code')
              .order_by('submitted_at', 'number').iterator()):
        aid, sub, sid, score, at, k, code = a
        if sub in done:
            continue
        keys[sub] = None if k is None or keys.get(sub, 0) is None else keys.get(sub, 0) + k
        if score != 10:
            continue
        done.add(sub)
        if at < since:
            continue                                  # решена раньше декабря, сейчас только повтор
        row = out.setdefault(sid, {'solved': 0, 'items': []})
        row['solved'] += 1
        n = len(''.join((code or '').split()))
        if keys[sub] is not None and n >= PASTE_MIN_CHARS and keys[sub] < PASTE_SHARE * n:
            row['items'].insert(0, (aid, n, keys[sub]))
    return {sid: r for sid, r in out.items() if r['items']}


def pasted_cached(students_qs, seconds=600):
    import hashlib
    from django.core.cache import cache
    ids = sorted(students_qs.values_list('id', flat=True))
    key = 'pasted:' + hashlib.md5(','.join(map(str, ids)).encode()).hexdigest()
    data = cache.get(key)
    if data is None:
        data = pasted_solves(students_qs)
        cache.set(key, data, seconds)
    return data


def _reasons(students_qs, fast_out=None):
    """{student_id: [текст причины, ...]} — всё, что показывает «заходит не сам».
    fast_out (dict) — сюда кладутся быстрые решения с кодом: {student_id: [(задача, секунд, попытка)]}."""
    from datetime import timedelta
    from django.utils import timezone
    reasons = {}

    def add(student_id, text):
        reasons.setdefault(student_id, []).append(text)

    for sid, items in fast_solves(students_qs).items():
        if len(items) >= FAST_SOLVE_MIN_TASKS:
            if fast_out is not None:
                fast_out[sid] = items
            add(sid, f'Быстрые решения: {len(items)} задач решены на 10/10 за {FAST_SOLVE_SECONDS} с или быстрее — ' +
                '; '.join(f'{t.title} ({sec} с)' for t, sec, _ in items[:5]))

    idle = {}
    for a in (Attempt.objects.filter(key_count=0, pointer_count=0, submission__student__in=students_qs)
              .select_related('submission')):
        idle[a.submission.student_id] = idle.get(a.submission.student_id, 0) + 1
    for sid, n in idle.items():
        if n >= NO_ACTIVITY_MIN_ATTEMPTS:
            add(sid, f'Страница задачи не трогалась: {n} отправок без единого нажатия клавиш и движения мыши')

    users = {st.user_id: st.id for st in students_qs}
    now = timezone.now()
    auto = {}
    for ev in LoginEvent.objects.filter(user_id__in=list(users), at__gte=now - timedelta(days=30)):
        sid = users[ev.user_id]
        ua = ev.user_agent or ''
        if any(m in ua.lower() for m in AUTOMATION_MARKERS):
            auto[sid] = ua[:80]
    for sid, ua in auto.items():
        add(sid, f'Вход из автоматизированного браузера или скрипта ({ua})')
    return reasons


@staff_member_required
def suspicious_students(request):
    release_expired_blocks()
    classes = _managed_classes(request.user)
    students = Student.objects.select_related('user')
    if classes is not None:
        students = students.filter(school_class__in=classes)
    fast = {}
    reasons = _reasons(students, fast)
    from .ai_signals import analyse_cached
    ai = analyse_cached(students)
    # ИИ: в список попадает тот, у кого 2+ решения с признаками или хотя бы одно с явной «подписью» ИИ
    strong = ('__main__', 'аннотации', 'docstring', 'английском')
    ai = {sid: items for sid, items in ai.items()
          if len(items) >= 2 or any(w in r for it in items for r in it['reasons'] for w in strong)}
    pasted, show_all = pasted_cached(students), request.GET.get('paste') == 'all'
    for r in pasted.values():
        r['pct'] = round(100 * len(r['items']) / r['solved'])
        r['flag'] = len(r['items']) >= PASTE_MIN_TASKS and r['pct'] >= PASTE_MIN_PCT
    ids = set(reasons) | set(ai) | {sid for sid, r in pasted.items() if show_all or r['flag']}
    shown = [aid for sid in ids if sid in pasted for aid, _, _ in pasted[sid]['items'][:PASTE_SHOWN]]
    atts = Attempt.objects.select_related('submission__task').in_bulk(shown)
    rows = []
    for st in students.filter(id__in=list(ids)).order_by('school_class', 'full_name'):
        own, p = reasons.get(st.id, []), pasted.get(st.id)
        if p:
            p = {**p, 'n': len(p['items']), 'more': max(0, len(p['items']) - PASTE_SHOWN),
                 'list': [(atts[aid], n, k) for aid, n, k in p['items'][:PASTE_SHOWN] if aid in atts]}
        rows.append({'student': st, 'reasons': own, 'ai': ai.get(st.id, []), 'fast': fast.get(st.id, []), 'pasted': p,
                     'count': len(own) + (1 if st.id in ai else 0) + (1 if p and p['flag'] else 0),
                     'blocked': not st.user.is_active, 'until': st.blocked_until})
    rows.sort(key=lambda r: (-r['count'], -(r['pasted'] or {}).get('n', 0)))
    return render(request, 'suspicious_students.html', {'rows': rows, 'show_all': show_all})


def release_expired_blocks():
    """Снимает блокировки, срок которых вышел (аккаунт снова становится активным)."""
    from django.contrib.auth.models import User
    from django.utils import timezone
    expired = Student.objects.filter(user__is_active=False, blocked_until__isnull=False,
                                     blocked_until__lte=timezone.now())
    user_ids = list(expired.values_list('user_id', flat=True))
    if user_ids:
        User.objects.filter(id__in=user_ids).update(is_active=True)
        expired.update(blocked_until=None)


@staff_member_required
@require_POST
def student_toggle_block(request, student_id):
    """Блокировка: duration=temp — на BLOCK_HOURS часов, forever — бессрочно; если ученик
    уже заблокирован — разблокировка."""
    from datetime import timedelta
    from django.utils import timezone
    student = _managed_student_or_none(request, student_id)
    if student is None:
        messages.error(request, 'Это ученик не вашего класса.')
        return redirect('student_list')
    release_expired_blocks()
    user = student.user
    user.refresh_from_db()
    if user.is_active:
        user.is_active = False
        if request.POST.get('duration') == 'forever':
            student.blocked_until = None
            note = 'заблокирован без срока — войти он не сможет, пока вы его не разблокируете.'
        else:
            student.blocked_until = timezone.now() + timedelta(hours=BLOCK_HOURS)
            note = f'заблокирован на {BLOCK_HOURS} часов.'
    else:
        user.is_active = True
        student.blocked_until = None
        note = 'разблокирован.'
    user.save(update_fields=['is_active'])
    student.save(update_fields=['blocked_until'])
    messages.success(request, f'Ученик «{student.full_name}» {note}')
    nxt = request.POST.get('next')
    return redirect('suspicious_students' if nxt == 'suspicious' else 'student_list')

