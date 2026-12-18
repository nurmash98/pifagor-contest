"""Подготовка к СОР/СОЧ: насколько ученики класса активны в дни перед работой.

Окно — N дней перед началом (3 / 7 / 14). Сравниваем с такими же N днями до окна (обычная активность).
Активность — отправки кода по задачам (Attempt). «По теме» — задачи с тегами заданий этого СОР/СОЧ
(или темы, которые выбрал учитель). После работы рядом показываем оценку — видно, помогла ли подготовка.
"""
from collections import Counter, defaultdict
from datetime import timedelta

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from .exam_views import _can_manage, _teacher_classes, _teacher
from .models import Attempt, Exam, Student, Tag, Task

WINDOWS = (1, 2, 3, 7, 14)
# Банк СОР/СОЧ скрыт от учеников — готовятся они по обычным задачам этой темы
BANK_TOPICS = {'СОР/СОЧ: цикл FOR': 'for'}
READY_ON_TOPIC, READY_DAYS = 3, 2


def _staff(user):
    return user.is_active and (user.is_superuser or user.is_staff)


def exam_tags(exam):
    ids = set(Task.objects.filter(exams=exam).values_list('tags', flat=True))
    slot_tasks = []
    for slot in exam.random_slots or []:
        if str(slot.get('tag') or '').isdigit():
            ids.add(int(slot['tag']))
        slot_tasks += [int(t) for t in slot.get('tasks') or [] if str(t).isdigit()]
    if slot_tasks:
        ids.update(Task.objects.filter(id__in=slot_tasks).values_list('tags', flat=True))
    ids.discard(None)
    tags = list(Tag.objects.filter(id__in=ids))
    extra = [BANK_TOPICS[t.name] for t in tags if t.name in BANK_TOPICS]
    if extra:
        tags += list(Tag.objects.filter(name__in=extra))
    return [t for t in tags if t.name not in BANK_TOPICS]


def analyse(exam, days=7, tag_ids=None, now=None, with_grades=True):
    now = now or timezone.now()
    start = exam.start_at
    w_from, w_to = start - timedelta(days=days), min(start, now)
    b_from = w_from - timedelta(days=days)
    students = list(Student.objects.filter(school_class=exam.school_class).order_by('full_name'))
    tags = list(Tag.objects.filter(id__in=tag_ids)) if tag_ids else exam_tags(exam)
    topic_tasks = set(Task.objects.filter(tags__in=tags).values_list('id', flat=True)) if tags else set()

    rows = (Attempt.objects.filter(submission__student__in=students, submitted_at__gte=b_from, submitted_at__lt=w_to)
            .values_list('submission__student_id', 'submission__task_id', 'submitted_at', 'score'))
    per = defaultdict(lambda: dict(win=0, base=0, topic=0, days=set(), solved=set(), topic_solved=set(), last=None))
    daily = Counter()
    daily_people = defaultdict(set)
    for sid, tid, at, score in rows:
        p = per[sid]
        if at < w_from:
            p['base'] += 1
            continue
        p['win'] += 1
        day = timezone.localtime(at).date()
        p['days'].add(day)
        daily[day] += 1
        daily_people[day].add(sid)
        p['last'] = max(p['last'], at) if p['last'] else at
        if tid in topic_tasks:
            p['topic'] += 1
        if score is not None and score >= 10:
            p['solved'].add(tid)
            if tid in topic_tasks:
                p['topic_solved'].add(tid)

    grades = {}
    if now >= start and with_grades:
        from .exam_report import analyse as exam_analyse
        for r in exam_analyse(exam)['rows']:
            grades[r['name']] = r['grade']

    out = []
    for s in students:
        p = per[s.id]
        on_topic_ok = p['topic'] >= min(READY_ON_TOPIC, days + 1) or len(p['topic_solved']) >= 2 if topic_tasks else p['win'] >= 5
        if p['win'] and on_topic_ok and len(p['days']) >= min(READY_DAYS, days):   # окно 1 день — хватит одного
            state = 'ready'
        elif p['win']:
            state = 'some'
        else:
            state = 'none'
        if p['win'] > p['base'] * 1.3 + 1:
            trend = 'up'
        elif p['win'] < p['base'] * 0.7:
            trend = 'down'
        else:
            trend = 'same'
        out.append(dict(student=s, state=state, trend=trend, win=p['win'], base=p['base'], topic=p['topic'],
                        days=len(p['days']), solved=len(p['solved']), topic_solved=len(p['topic_solved']),
                        last=p['last'], grade=grades.get(s.full_name)))
    order = {'none': 0, 'some': 1, 'ready': 2}
    out.sort(key=lambda r: (order[r['state']], r['win'], r['student'].full_name))

    n = len(out) or 1
    count = Counter(r['state'] for r in out)
    chart, top = [], max(daily.values() or [1])
    for i in range(days):
        d = timezone.localtime(w_from).date() + timedelta(days=i + 1)
        if d > timezone.localtime(start).date():
            break
        chart.append(dict(day=d, n=daily[d], people=len(daily_people[d]), pct=round(daily[d] * 100 / top) if top else 0,
                          future=d > timezone.localtime(now).date()))

    def avg_grade(state):
        g = [r['grade'] for r in out if r['state'] == state and r['grade'] is not None]
        return round(sum(g) / len(g), 1) if g else None

    win_total, base_total = sum(r['win'] for r in out), sum(r['base'] for r in out)
    return dict(
        exam=exam, days=days, rows=out, tags=tags, w_from=w_from, w_to=w_to, started=now >= start,
        ready=count['ready'], some=count['some'], none=count['none'], total=len(out),
        ready_pct=round(count['ready'] * 100 / n), active_pct=round((count['ready'] + count['some']) * 100 / n),
        win_total=win_total, base_total=base_total,
        change=(round((win_total - base_total) * 100 / base_total) if base_total else None),
        chart=chart, grade_ready=avg_grade('ready'), grade_some=avg_grade('some'), grade_none=avg_grade('none'),
    )


def _my_exams(user):
    qs = Exam.objects.exclude(kind='OLYM')
    classes = _teacher_classes(user)
    if classes is not None:
        teacher = _teacher(user)
        qs = [e for e in qs if e.school_class in classes or (teacher and e.created_by_id == teacher.id)]
    return list(qs)


@login_required
@user_passes_test(_staff, login_url='/')
def exam_prep_list(request):
    now = timezone.now()
    exams = [e for e in _my_exams(request.user) if now - timedelta(days=45) <= e.start_at <= now + timedelta(days=30)]
    upcoming = sorted([e for e in exams if e.start_at > now], key=lambda e: e.start_at)
    past = sorted([e for e in exams if e.start_at <= now], key=lambda e: e.start_at, reverse=True)
    cards = []
    for e in upcoming + past:
        a = analyse(e, 7, now=now, with_grades=False)
        cards.append(dict(exam=e, a=a, upcoming=e.start_at > now, left=(e.start_at - now)))
    return render(request, 'exam_prep_list.html', {'cards': cards})


@login_required
@user_passes_test(_staff, login_url='/')
def exam_prep_detail(request, exam_id):
    exam = get_object_or_404(Exam, id=exam_id)
    if exam.kind == 'OLYM' or not _can_manage(request.user, exam):
        raise Http404
    try:
        days = int(request.GET.get('days', 7))
    except ValueError:
        days = 7
    days = days if days in WINDOWS else 7
    tag_ids = [int(t) for t in request.GET.getlist('tag') if t.isdigit()]
    a = analyse(exam, days, tag_ids or None)
    return render(request, 'exam_prep_detail.html', {
        'a': a, 'windows': WINDOWS, 'all_tags': Tag.visible().order_by('name'),
        'tag_ids': {t.id for t in a['tags']}, 'custom_tags': bool(tag_ids)})
