# -*- coding: utf-8 -*-
"""СОР / СОЧ (БЖБ / ТЖБ).

Учитель создаёт экзамен: тип, название, класс, время начала, длительность, задачи.
Ученик своего класса в это время нажимает «Начать», решает задачи (каждая — до 10 баллов
по автотестам, сложность не важна), может «Завершить» досрочно. Пока экзамен у ученика
идёт, Курсы / Все задачи для него закрыты (см. contest/middleware.py).
Оценка за экзамен — средний балл по всем задачам экзамена (не сданная задача = 0).

Задачи — либо «определённые» (все ученики решают все выбранные задачи), либо «случайные»:
учитель задаёт количество задач и для каждой — тег и сложность, а при нажатии «Начать»
компьютер каждому ученику по каждому условию выбирает случайную задачу (без повторов).
Оценка — средний балл по выпавшим задачам.

Пересдача: после окончания экзамена учитель нажимает «Пересдача», выбирает конкретных
учеников и назначает время. Каждому из них при старте выпадают ДРУГИЕ случайные задачи
(не те, что были на экзамене). Оценка за экзамен остаётся как есть, а оценка за пересдачу
хранится отдельно — после пересдачи у ученика видны обе.
"""
import random
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import exam_guard
from . import quarters
from .names import sort_students
from .autotest import LANGUAGES, cpp_available, group_summary, olympiad_points, run_autotests
from .models import (Exam, ExamAnswer, ExamAttempt, ExamRetake, Student, Tag, Task, Teacher,
                     normalize_school_class)

EXAM_MAX_DURATION = 600          # минут
EXAM_SUBMIT_THROTTLE_SECONDS = 10  # повторная отправка одной задачи — не чаще (защита CPU)
EXAM_MAX_RANDOM_SLOTS = 20
EXAM_MAX_SUBMISSIONS = 3           # сколько раз можно отправить решение одной задачи на СОР/СОЧ
OLYMPIAD_MAX_SUBMISSIONS = 10      # на олимпиаде попыток больше


def max_submissions(exam):
    return OLYMPIAD_MAX_SUBMISSIONS if exam.is_olympiad else EXAM_MAX_SUBMISSIONS


def task_max(exam):
    """Максимум баллов за одну задачу: на олимпиаде 100 (по группам тестов), на СОР/СОЧ — 10."""
    return 100 if exam.is_olympiad else 10


def _slot_candidates(slot, exclude=()):
    """id задач с тестами, подходящих под условие {'tag': id|None, 'level': 'A'|'B'|'C'|''}.
    exclude — id задач, которые выбирать нельзя."""
    qs = Task.objects.exclude(test_cases=[]).filter(Q(hidden=False) | Q(exam_only=True))   # + банк СОР/СОЧ
    if exclude:
        qs = qs.exclude(id__in=list(exclude))
    if slot.get('tag'):
        qs = qs.filter(tags__id=slot['tag'])
    if slot.get('level'):
        qs = qs.filter(level=slot['level'])
    if slot.get('tasks'):   # учитель сам выбрал, какие задачи могут выпасть
        qs = qs.filter(id__in=slot['tasks'])
    return list(qs.values_list('id', flat=True).distinct())


def _random_match(candidates):
    """Каждому условию — своя случайная задача, без повторов (паросочетание Куна по
    перемешанным спискам). Возвращает список id (None — если задачи для условия не хватило)."""
    cands = [random.sample(c, len(c)) for c in candidates]
    owner = {}

    def place(i, seen):
        for t in cands[i]:
            if t in seen:
                continue
            seen.add(t)
            if t not in owner or place(owner[t], seen):
                owner[t] = i
                return True
        return False

    for i in range(len(cands)):
        place(i, set())
    result = [None] * len(cands)
    for t, i in owner.items():
        result[i] = t
    return result


MAX_RETAKES = 2  # сколько пересдач одного СОР/СОЧ можно назначить одному ученику


def _retake_slots(exam, prev_attempt):
    """Условия задач для пересдачи: те же, что у экзамена (тег + сложность). Если экзамен
    был с «определёнными» задачами — условие берётся от каждой его задачи (её сложность и тег)."""
    if exam.random_slots:
        return [dict(sl) for sl in exam.random_slots]
    if prev_attempt is not None and prev_attempt.task_ids:
        base = prev_attempt.task_list()
    else:
        base = list(exam.tasks.defer('test_cases'))[:max(exam.tasks_per_student(), 1)]
    slots = []
    for task in base:
        tag_id = task.tags.order_by('id').values_list('id', flat=True).first()
        slots.append({'tag': tag_id, 'level': task.level})
    return slots


def _retake_task_ids(exam, student):
    """Случайные задачи ученику на пересдачу — НЕ те, что были у него на экзамене.
    Если под условие (тег + сложность) не хватает других задач, условие ослабляется:
    сначала без тега, потом без сложности. В самом крайнем случае (в базе почти нет задач
    с тестами) допускаются повторы с экзамена, но внутри пересдачи задачи не повторяются."""
    prev = ExamAttempt.objects.filter(exam=exam, student=student, retake__isnull=True).first()
    if prev is not None:
        seen = {t.id for t in prev.task_list()}
    elif not exam.is_random:
        seen = set(exam.tasks.values_list('id', flat=True))
    else:
        seen = set()
    # Задачи из прежних пересдач этого же экзамена тоже не повторяем
    for other in ExamAttempt.objects.filter(exam=exam, student=student, retake__isnull=False):
        seen |= {t.id for t in other.task_list()}
    slots = _retake_slots(exam, prev)

    def relaxed(slot, level):
        return {'tag': slot.get('tag') if level < 1 else None,
                'level': slot.get('level') if level < 2 else '',
                'tasks': slot.get('tasks') if level < 2 else None}

    result = [None] * len(slots)
    taken = set(seen)
    for level in (0, 1, 2):
        todo = [i for i, t in enumerate(result) if t is None]
        if not todo:
            break
        picked = _random_match([_slot_candidates(relaxed(slots[i], level), taken) for i in todo])
        for i, task_id in zip(todo, picked):
            if task_id is not None:
                result[i] = task_id
                taken.add(task_id)
    todo = [i for i, t in enumerate(result) if t is None]
    if todo:   # крайний случай: разрешаем повторы с экзамена
        used = {t for t in result if t is not None}
        picked = _random_match([_slot_candidates(relaxed(slots[i], 2), used) for i in todo])
        for i, task_id in zip(todo, picked):
            result[i] = task_id
    return [t for t in result if t is not None]


def active_attempt_for(user, now=None):
    """Идущая сейчас попытка экзамена или пересдачи ученика (или None)."""
    now = now or timezone.now()
    qs = ExamAttempt.objects.filter(
        student__user=user, finished_at__isnull=True,
    ).filter(
        Q(retake__isnull=True, exam__start_at__lte=now) | Q(retake__start_at__lte=now),
    ).select_related('exam', 'retake')
    for attempt in qs:
        if attempt.is_active(now):
            return attempt
    return None


def _score(passed, total):
    return int(10 * passed / total + 0.5) if total else 0


# ---------------------------------------------------------------- общий список

def _to_detail(exam, retake=None):
    if retake is not None:
        return redirect('retake_detail', exam_id=exam.id, retake_id=retake.id)
    return redirect('exam_detail', exam_id=exam.id)


def olympiad_extra(exam, student):
    """Дополнительное время ученика на олимпиаде: (окно, попытка). Берём то, где он уже писал,
    иначе — последнее назначенное. Нет назначений — (None, None)."""
    windows = list(ExamRetake.objects.filter(exam=exam, students=student).order_by('start_at'))
    if not windows:
        return None, None
    attempts = {a.retake_id: a for a in ExamAttempt.objects.filter(exam=exam, student=student, retake__in=windows)
                .prefetch_related('answers')}
    for w in windows:
        if w.id in attempts:
            return w, attempts[w.id]
    return windows[-1], None


def _attempt_state(window, attempt, now):
    """'upcoming' / 'active' / 'finished' для экзамена или пересдачи с учётом досрочного завершения."""
    state = window.status(now)
    if attempt is not None and not attempt.is_active(now):
        state = 'finished'
    return state


@login_required
def exam_list(request):
    if request.user.is_staff:
        return _teacher_exam_list(request)
    student = get_object_or_404(Student, user=request.user)
    now = timezone.now()
    exams = list(Exam.objects.filter(school_class=student.school_class).exclude(kind='OLYM').prefetch_related('tasks'))
    attempts = {a.exam_id: a for a in ExamAttempt.objects.filter(student=student, exam__in=exams, retake__isnull=True)
                .prefetch_related('answers')}
    retakes = list(ExamRetake.objects.filter(students=student, exam__in=exams).select_related('exam'))
    retake_attempts = {a.retake_id: a for a in ExamAttempt.objects.filter(student=student, retake__in=retakes)
                       .prefetch_related('answers')}
    retake_by_exam = {}
    active_retakes, upcoming_retakes = [], []
    for retake in retakes:               # у ученика на экзамен — одна пересдача (берём последнюю)
        retake.my_attempt = retake_attempts.get(retake.id)
        retake.state = _attempt_state(retake, retake.my_attempt, now)
        if retake.state == 'finished':
            retake.my_grade = retake.my_attempt.grade() if retake.my_attempt else 0
        if retake.exam_id not in retake_by_exam or retake.start_at > retake_by_exam[retake.exam_id].start_at:
            retake_by_exam[retake.exam_id] = retake
        if retake.state == 'active':
            active_retakes.append(retake)
        elif retake.state == 'upcoming':
            upcoming_retakes.append(retake)
    upcoming_retakes.sort(key=lambda r: r.start_at)

    active, upcoming, finished = [], [], []
    for exam in exams:
        exam.my_attempt = attempts.get(exam.id)
        exam.state = _attempt_state(exam, exam.my_attempt, now)
        exam.my_retake = retake_by_exam.get(exam.id)
        if exam.state == 'finished':
            exam.my_grade = exam.my_attempt.grade() if exam.my_attempt else 0
            exam.can_upsolve = (not exam.is_olympiad and exam.my_attempt is not None
                                and exam.my_attempt.started_at is not None and upsolve_open(exam, now))
            finished.append(exam)
        elif exam.state == 'active':
            active.append(exam)
        else:
            upcoming.append(exam)
    upcoming.sort(key=lambda e: e.start_at)
    return render(request, 'exams_student.html', {
        'active': active, 'upcoming': upcoming, 'finished': finished,
        'active_retakes': active_retakes, 'upcoming_retakes': upcoming_retakes,
    })


# ---------------------------------------------------------------- ученик

def _student_exam_or_redirect(request, exam_id, retake_id=None):
    """(ученик, экзамен, пересдача, попытка). Для пересдачи ученик должен быть в её списке."""
    student = Student.objects.filter(user=request.user).first()
    exam = get_object_or_404(Exam, id=exam_id)
    if student is None:
        return None, None, None, None
    if exam.is_olympiad:
        if not exam.participants.filter(id=student.id).exists():
            messages.error(request, 'Вас не добавили в эту олимпиаду.')
            return None, None, None, None
    elif exam.school_class != student.school_class:
        messages.error(request, 'Этот СОР/СОЧ не для вашего класса.')
        return None, None, None, None
    retake = None
    if retake_id is not None:
        retake = get_object_or_404(ExamRetake, id=retake_id, exam=exam)
        if not retake.students.filter(id=student.id).exists():
            messages.error(request, 'Эта пересдача назначена не вам.')
            return None, None, None, None
    attempt = ExamAttempt.objects.filter(exam=exam, student=student, retake=retake).first()
    return student, exam, retake, attempt


def _grade_info(window, attempt, now):
    """(завершено, оценка) для экзамена или пересдачи; оценка None, пока не завершено."""
    done = window.status(now) == 'finished' or (attempt is not None and not attempt.is_active(now))
    if not done:
        return False, None
    return True, (attempt.grade() if attempt else 0)


@login_required
def exam_detail(request, exam_id, retake_id=None):
    if request.user.is_staff:
        return redirect('exam_results', exam_id=exam_id)
    student, exam, retake, attempt = _student_exam_or_redirect(request, exam_id, retake_id)
    if exam is None:
        return redirect('exam_list')
    if exam.is_olympiad and retake is None and attempt is None:
        extra, _ = olympiad_extra(exam, student)
        if extra is not None:
            return redirect('retake_detail', exam_id=exam.id, retake_id=extra.id)
    blocked = exam_guard.guard(request, attempt)
    if blocked is not None:
        return blocked
    now = timezone.now()
    window = retake or exam
    state = window.status(now)
    in_progress = attempt is not None and attempt.is_active(now)
    finished = state == 'finished' or (attempt is not None and not in_progress)

    if attempt is not None:
        tasks = attempt.task_list()
    else:
        # Набор для случайного выбора ученику не показываем — только его выпавшие задачи.
        tasks = [] if (exam.is_random or retake) else list(exam.tasks.defer('test_cases'))
    from .views import _apply_task_language, _get_content_lang
    _apply_task_language(tasks, _get_content_lang(request))
    answers = {a.task_id: a for a in attempt.answers.all()} if attempt else {}
    for task in tasks:
        task.answer = answers.get(task.id)

    # Обе оценки: за экзамен и за пересдачу (пересдача — только у тех, кому её назначили).
    main_attempt = attempt if retake is None else \
        ExamAttempt.objects.filter(exam=exam, student=student, retake__isnull=True).first()
    my_retake = retake or ExamRetake.objects.filter(exam=exam, students=student).order_by('-start_at').first()
    retake_attempt = None
    if my_retake is not None:
        retake_attempt = attempt if retake else \
            ExamAttempt.objects.filter(exam=exam, student=student, retake=my_retake).first()
    exam_done, exam_grade = _grade_info(exam, main_attempt, now)
    retake_done, retake_grade = _grade_info(my_retake, retake_attempt, now) if my_retake else (False, None)
    # Если пересдач две — оценки более ранних показываем отдельной строкой
    earlier_retakes = []
    if my_retake is not None:
        for rt in ExamRetake.objects.filter(exam=exam, students=student).exclude(id=my_retake.id).order_by('start_at'):
            ra = ExamAttempt.objects.filter(exam=exam, student=student, retake=rt).first()
            done, g = _grade_info(rt, ra, now)
            earlier_retakes.append({'retake': rt, 'done': done, 'grade': g})
    my_retake_state = _attempt_state(my_retake, retake_attempt, now) if my_retake else None
    if exam.is_olympiad:          # у олимпиады нет «двух оценок»: доп. время — это она же
        my_retake, earlier_retakes = None, []
    olymp = None
    if exam.is_olympiad and attempt is not None:
        olymp = {'total': sum(a.best_score for a in answers.values()), 'max': 100 * len(tasks)}
        # место ученику не показываем — таблица мест только у учителя

    return render(request, 'exam_detail.html', {
        'exam': exam, 'retake': retake, 'extra': bool(retake and exam.is_olympiad),
        'window': window, 'attempt': attempt, 'state': state, 'tasks': tasks,
        'in_progress': in_progress, 'finished': finished, 'task_count': exam.tasks_per_student(),
        'grade': (attempt.grade() if attempt else 0) if finished else None,
        'my_retake': my_retake, 'my_retake_state': my_retake_state,
        'exam_done': exam_done, 'exam_grade': exam_grade,
        'retake_done': retake_done, 'retake_grade': retake_grade, 'earlier_retakes': earlier_retakes,
        'run_url': exam_guard.run_url(attempt) if attempt else '',
        'max_exits': exam_guard.MAX_EXITS,
        'olymp': olymp, 'max_subs': max_submissions(exam), 'task_max': task_max(exam),
        'upsolve_open': finished and upsolve_open(exam, now),
    })


@login_required
def exam_start(request, exam_id, retake_id=None):
    if request.method != 'POST' or request.user.is_staff:
        return redirect('exam_list')
    student, exam, retake, attempt = _student_exam_or_redirect(request, exam_id, retake_id)
    if exam is None:
        return redirect('exam_list')
    if (retake or exam).status() != 'active':
        messages.warning(request, 'Сейчас олимпиада для вас не идёт.' if exam.is_olympiad else
                         'Сейчас эта пересдача не идёт.' if retake else 'Сейчас этот СОР/СОЧ не идёт.')
    elif attempt is None:
        task_ids = []
        if retake is not None and exam.is_olympiad:      # доп. время олимпиады — та же олимпиада, те же задачи
            task_ids = list(exam.tasks.values_list('id', flat=True))
        elif retake is not None:
            task_ids = _retake_task_ids(exam, student)
        elif exam.random_slots:
            picked = _random_match([_slot_candidates(sl) for sl in exam.random_slots])
            task_ids = [t for t in picked if t is not None]
        elif exam.is_random:   # старый вариант: N случайных из отмеченного набора
            pool = list(exam.tasks.values_list('id', flat=True))
            task_ids = random.sample(pool, min(exam.random_count, len(pool)))
        ExamAttempt.objects.get_or_create(exam=exam, student=student, retake=retake,
                                          defaults={'started_at': timezone.now(), 'task_ids': task_ids})
    return _to_detail(exam, retake)


@login_required
def exam_finish(request, exam_id, retake_id=None):
    if request.method != 'POST' or request.user.is_staff:
        return redirect('exam_list')
    student, exam, retake, attempt = _student_exam_or_redirect(request, exam_id, retake_id)
    if exam is None:
        return redirect('exam_list')
    if attempt is not None and attempt.is_active():
        attempt.finished_at = timezone.now()
        attempt.save(update_fields=['finished_at'])
        messages.success(request, 'Вы завершили олимпиаду.' if exam.is_olympiad else
                         'Вы завершили пересдачу.' if retake else 'Вы завершили СОР/СОЧ.')
    return _to_detail(exam, retake)


@login_required
def exam_task(request, exam_id, task_id, retake_id=None):
    if request.user.is_staff:
        return redirect('exam_results', exam_id=exam_id)
    student, exam, retake, attempt = _student_exam_or_redirect(request, exam_id, retake_id)
    if exam is None:
        return redirect('exam_list')
    # Тесты олимпиадных задач большие — грузим их из базы только при отправке решения.
    task = get_object_or_404(Task if request.method == 'POST' else Task.objects.defer('test_cases'), id=task_id)
    if attempt is None:
        return _to_detail(exam, retake)
    blocked = exam_guard.guard(request, attempt)
    if blocked is not None:
        return blocked
    if task.id not in {t.id for t in attempt.task_list()}:
        messages.warning(request, 'Эта задача вам не выпала.')
        return _to_detail(exam, retake)
    answer = ExamAnswer.objects.filter(attempt=attempt, task=task).first()
    active = attempt.is_active()

    def back_to_task():
        if retake is not None:
            return redirect('retake_task', exam_id=exam.id, retake_id=retake.id, task_id=task.id)
        return redirect('exam_task', exam_id=exam.id, task_id=task.id)

    max_subs = max_submissions(exam)
    if request.method == 'POST':
        if not active:
            messages.warning(request, 'Время СОР/СОЧ вышло — ответы больше не принимаются.')
            return _to_detail(exam, retake)
        if answer is not None and answer.submissions_count >= max_subs:
            messages.warning(request, f'По этой задаче уже использованы все {max_subs} отправки.')
            return back_to_task()
        if not (request.POST.get('code') or '').strip():
            messages.warning(request, 'Код пустой — напишите решение перед отправкой.')
            return back_to_task()
        throttle_key = f'exam_submit:{attempt.id}:{task.id}'
        if not cache.add(throttle_key, 1, EXAM_SUBMIT_THROTTLE_SECONDS):
            messages.warning(request, f'Подождите {EXAM_SUBMIT_THROTTLE_SECONDS} секунд перед повторной отправкой.')
            return back_to_task()
        code = (request.POST.get('code') or '').replace('\r\n', '\n')
        language = request.POST.get('language', 'python') if exam.is_olympiad else 'python'
        if language not in LANGUAGES:
            language = 'python'
        if language == 'cpp' and not cpp_available():
            messages.error(request, 'C++ на сервере сейчас недоступен — отправьте решение на Python.')
            return back_to_task()
        result = run_autotests(task, code, language)
        if not result.get('available') and result.get('compile_error'):    # сбой проверки на сервере — попытку не тратим
            cache.delete(throttle_key)
            messages.error(request, result['compile_error'])
            return back_to_task()
        passed, total = (result['passed'], result['total']) if result.get('available') else (0, len(task.test_cases or []))
        score = olympiad_points(task, result) if exam.is_olympiad else _score(passed, total)
        answer = answer or ExamAnswer(attempt=attempt, task=task)
        answer.code = code
        answer.submissions_count += 1
        answer.submitted_at = timezone.now()
        answer.tests_passed, answer.tests_total = passed, total
        answer.results = result.get('results', [])
        answer.language = language
        answer.compile_error = result.get('compile_error', '')
        if score >= answer.best_score:
            answer.best_score, answer.best_code, answer.best_language = score, code, language
        answer.save()
        left = max_subs - answer.submissions_count
        top = task_max(exam)
        detail = ''
        if exam.is_olympiad and task.test_groups and result.get('available'):
            groups = group_summary(task, answer.results)[0]
            detail = ' Группы: ' + ', '.join(f"{g['n']}) {'✓' if g['got'] else '✗'} {g['got']}/{g['points']}" for g in groups) + '.'
        if result.get('compile_error'):
            messages.error(request, 'Ошибка компиляции — программа не запустилась (подробности ниже). '
                                    f'Осталось отправок: {left} из {max_subs}.')
            return back_to_task()
        messages.success(request, f'Пройдено тестов {passed} из {total} — {score} баллов.{detail} '
                                  f'Лучший результат по задаче: {answer.best_score}/{top}. '
                                  f'Осталось отправок: {left} из {max_subs}.')
        return back_to_task()

    from .views import _apply_task_language, _get_content_lang
    _apply_task_language([task], _get_content_lang(request))
    return render(request, 'exam_task.html', {
        'exam': exam, 'retake': retake, 'window': retake or exam, 'task': task, 'answer': answer,
        'active': active, 'attempt': attempt, 'run_url': exam_guard.run_url(attempt),
        'task_max': task_max(exam),
        'languages': (LANGUAGES if cpp_available() else {'python': LANGUAGES['python']}) if exam.is_olympiad else None,
        'language': (answer.language if answer else 'python'),
        'groups': group_summary(task, answer.results)[0] if (answer and task.test_groups) else None,
        'max_submissions': max_subs,
        'submissions_left': max_subs - (answer.submissions_count if answer else 0),
    })


# ---------------------------------------------------------------- учитель

def _teacher(user):
    return None if user.is_superuser else Teacher.objects.filter(user=user).first()


def _teacher_classes(user):
    teacher = _teacher(user)
    return None if teacher is None else teacher.class_list()


def _can_manage(user, exam):
    classes = _teacher_classes(user)
    if classes is None or exam.is_olympiad:    # олимпиаду может вести любой учитель
        return True
    teacher = _teacher(user)
    return exam.school_class in classes or (teacher is not None and exam.created_by_id == teacher.id)


def exam_quarter(exam):
    """Четверть СОР/СОЧ: заданная учителем, а у старых записей — по дате проведения."""
    if exam.quarter:
        return exam.quarter
    q = quarters.current(exam.start_at) if exam.start_at else None
    return q['n'] if q else 4


def auto_title(kind, quarter, school_class, lang='ru', skip_id=None):
    """Название СОР/СОЧ составляется само: «СОР (2 четверть)»; второй СОР той же четверти — «СОР №2 (…)»."""
    same = Exam.objects.filter(kind=kind, quarter=quarter, school_class=school_class)
    if skip_id:
        same = same.exclude(id=skip_id)
    n = same.count() + 1
    if lang == 'kk':
        name, tail = ('БЖБ' if kind == 'SOR' else 'ТЖБ'), f'({quarter} тоқсан)'
    else:
        name, tail = ('СОР' if kind == 'SOR' else 'СОЧ'), f'({quarter} четверть)'
    return f'{name} №{n} {tail}' if n > 1 else f'{name} {tail}'


def _teacher_exam_list(request):
    """Учитель: сначала классы, внутри класса — четверти, в четверти — её СОР и СОЧ."""
    classes = _teacher_classes(request.user)
    exams = list(Exam.objects.prefetch_related('tasks').exclude(kind='OLYM'))   # олимпиады — в своём разделе
    if classes is not None:
        teacher = _teacher(request.user)
        exams = [e for e in exams if e.school_class in classes or e.created_by_id == teacher.id]
    now = timezone.now()
    for exam in exams:
        exam.state = exam.status(now)
        exam.q = exam_quarter(exam)
    names = sorted(set(classes or []) | {e.school_class for e in exams}, key=lambda c: (len(c), c))
    cls = normalize_school_class(request.GET.get('cls', ''))
    if cls and cls in names:
        mine = [e for e in exams if e.school_class == cls]
        for exam in mine:
            exam.retake_count = exam.retakes.count()
        cur = quarters.current(now)
        blocks = [{'n': q['n'], 'label': q['label'], 'current': bool(cur and cur['n'] == q['n']),
                   'exams': sorted([e for e in mine if e.q == q['n']], key=lambda e: e.start_at)}
                  for q in quarters.QUARTERS]
        return render(request, 'exams_class.html', {'cls': cls, 'blocks': blocks})
    cards = []
    for name in names:
        mine = [e for e in exams if e.school_class == name]
        cards.append({'name': name, 'sor': sum(e.kind == 'SOR' for e in mine), 'soch': sum(e.kind == 'SOCH' for e in mine),
                      'active': sum(e.state == 'active' for e in mine), 'upcoming': sum(e.state == 'upcoming' for e in mine),
                      'students': Student.objects.filter(school_class=name).count()})
    return render(request, 'exams_teacher.html', {'cards': cards})


def _exam_form(request, exam):
    is_new = exam.pk is None
    classes = _teacher_classes(request.user)
    tasks = Task.objects.exclude(test_cases=[]).filter(Q(hidden=False) | Q(exam_only=True)).defer('test_cases').prefetch_related('tags').order_by('level', 'title')

    if request.method == 'POST':
        errors = []
        kind = request.POST.get('kind', '')
        title = request.POST.get('title', '').strip()
        school_class = normalize_school_class(request.POST.get('school_class', ''))
        start_raw = request.POST.get('start_at', '')
        duration_raw = request.POST.get('duration_minutes', '')
        task_ids = [int(t) for t in request.POST.getlist('tasks') if t.isdigit()]
        mode = 'random' if request.POST.get('mode') == 'random' else 'fixed'
        slot_tags = request.POST.getlist('slot_tag')
        slot_levels = request.POST.getlist('slot_level')
        slot_pools = request.POST.getlist('slot_pool')

        if kind not in ('SOR', 'SOCH', 'OLYM'):
            errors.append('Выберите тип: СОР, СОЧ или олимпиада.')
        quarter_raw = request.POST.get('quarter', '')
        quarter = int(quarter_raw) if quarter_raw in ('1', '2', '3', '4') else None
        if kind == 'OLYM':
            quarter = None
            if not title:
                errors.append('Укажите название.')

        if kind == 'OLYM':
            school_class = ''          # у олимпиады нет класса — участников учитель добавляет сам
        elif not school_class:
            errors.append('Выберите класс.')
        elif classes is not None and school_class not in classes:
            errors.append('Можно создавать СОР/СОЧ только для своих классов.')
        start_at = None
        try:
            start_at = timezone.make_aware(datetime.strptime(start_raw, '%Y-%m-%dT%H:%M'))
        except (ValueError, TypeError):
            errors.append('Укажите дату и время начала.')
        try:
            duration = int(duration_raw)
            if not 1 <= duration <= EXAM_MAX_DURATION:
                raise ValueError
        except (ValueError, TypeError):
            duration = None
            errors.append(f'Длительность — от 1 до {EXAM_MAX_DURATION} минут.')
        chosen, slots = [], []
        if kind == 'OLYM':      # задачи олимпиады — только из JSON на её странице «Задачи»; форма их не трогает
            mode = 'fixed'
            chosen = list(exam.tasks.all()) if exam.pk else []
        elif mode == 'fixed':
            chosen = list(tasks.filter(id__in=task_ids))
            if not chosen:
                errors.append('Добавьте хотя бы одну задачу.')
        else:
            tag_ids = set(Tag.objects.values_list('id', flat=True))
            for i, (tag_raw, level) in enumerate(zip(slot_tags, slot_levels)):
                tag = int(tag_raw) if tag_raw.isdigit() and int(tag_raw) in tag_ids else None
                slot = {'tag': tag, 'level': level if level in ('A', 'B', 'C') else ''}
                raw_pool = slot_pools[i] if i < len(slot_pools) else ''
                wanted = {int(x) for x in raw_pool.split(',') if x.strip().isdigit()}
                if wanted:
                    matching = set(_slot_candidates(slot))
                    pool = sorted(wanted & matching)
                    if not pool:
                        errors.append(f'Задача №{i + 1}: выбранные задачи не подходят под тег и сложность.')
                    elif len(pool) < len(matching):   # выбраны не все — запоминаем набор
                        slot['tasks'] = pool
                slots.append(slot)
            if not 1 <= len(slots) <= EXAM_MAX_RANDOM_SLOTS:
                errors.append(f'Количество случайных задач — от 1 до {EXAM_MAX_RANDOM_SLOTS}.')
            elif not errors:
                candidates = [_slot_candidates(sl) for sl in slots]
                empty = [i for i, c in enumerate(candidates, 1) if not c]
                if empty:
                    errors.append('Нет задач с тестами под условие задачи №' + ', №'.join(map(str, empty))
                                  + ' — выберите другой тег или сложность.')
                elif None in _random_match(candidates):
                    errors.append('Под одинаковые условия не хватает разных задач — одному ученику '
                                  'задачи не повторяются. Измените тег, сложность или набор задач.')
        random_count = len(slots)

        if not errors:
            if kind != 'OLYM':
                from .views import _get_content_lang
                if quarter is None:           # четверть не выбрали — берём по дате проведения
                    quarter = (quarters.current(start_at) or {'n': 4})['n']
                changed = is_new or (exam.kind, exam.quarter, exam.school_class) != (kind, quarter, school_class)
                # название учитель не придумывает: оно составляется из типа и четверти
                title = title or (auto_title(kind, quarter, school_class, _get_content_lang(request), exam.pk)
                                  if changed else exam.title)
            exam.kind, exam.title, exam.school_class, exam.quarter = kind, title, school_class, quarter
            exam.start_at, exam.duration_minutes = start_at, duration
            exam.random_count = random_count
            exam.random_slots = slots
            if is_new:
                exam.created_by = _teacher(request.user)
            exam.save()
            exam.tasks.set(chosen)
            if kind == 'OLYM' and request.POST.get('hide_tasks'):
                Task.objects.filter(id__in=[t.id for t in chosen]).update(hidden=True)
            what = (f'каждому {random_count} случайных задач по тегу и сложности' if random_count
                    else f'{len(chosen)} задач')
            messages.success(request, f'{exam.get_kind_display()} «{exam.title}» сохранён: {what}, '
                                      f'{timezone.localtime(exam.start_at):%d.%m.%Y %H:%M}, {duration} мин.')
            if exam.is_olympiad:
                return redirect('olympiad_tasks' if is_new else 'olympiad_list', *([exam.id] if is_new else []))
            return redirect(reverse('exam_list') + f'?cls={exam.school_class}')
        for e in errors:
            messages.error(request, e)
        values = {'kind': kind, 'title': title, 'school_class': school_class, 'start_at': start_raw, 'quarter': quarter,
                  'duration_minutes': duration_raw, 'mode': mode, 'hide_tasks': bool(request.POST.get('hide_tasks'))}
        slot_values = [{'tag': sl['tag'], 'level': sl['level'], 'pool': ','.join(map(str, sl.get('tasks', [])))} for sl in slots] if mode == 'random' else None
        selected = set(task_ids)
    else:
        values = {
            'kind': (request.GET.get('kind') if is_new and request.GET.get('kind') in ('SOR', 'SOCH') else exam.kind) or 'SOR',
            'title': exam.title,
            'school_class': exam.school_class or normalize_school_class(request.GET.get('cls', '')),
            'quarter': (exam_quarter(exam) if exam.pk else
                        int(request.GET['quarter']) if request.GET.get('quarter') in ('1', '2', '3', '4') else
                        (quarters.current() or {'n': 4})['n']),
            'start_at': timezone.localtime(exam.start_at).strftime('%Y-%m-%dT%H:%M') if exam.start_at else '',
            'duration_minutes': exam.duration_minutes or 40,
            'mode': 'random' if exam.random_count else 'fixed',
            'hide_tasks': True,
        }
        slot_values = [{'tag': sl.get('tag'), 'level': sl.get('level') or '', 'pool': ','.join(map(str, sl.get('tasks') or []))} for sl in exam.random_slots] or None
        selected = set(exam.tasks.values_list('id', flat=True)) if not is_new else set()

    return render(request, 'exam_form.html', {
        'exam': exam, 'is_new': is_new, 'v': values, 'tasks': tasks, 'selected': selected,
        'class_choices': sorted(set(classes)) if classes is not None else None,
        'all_tags': Tag.for_exams(), 'max_duration': EXAM_MAX_DURATION, 'olym_subs': OLYMPIAD_MAX_SUBMISSIONS,
        'levels': Task.LEVEL_CHOICES, 'max_slots': EXAM_MAX_RANDOM_SLOTS,
        'slots': slot_values or [{'tag': None, 'level': '', 'pool': ''} for _ in range(3)],
    })


@staff_member_required
def exam_create(request):
    olymp = (request.POST.get('kind') or request.GET.get('kind')) == 'OLYM'
    if _teacher_classes(request.user) == [] and not olymp:
        messages.error(request, 'Вам пока не назначены классы — обратитесь к администратору.')
        return redirect('exam_list')
    return _exam_form(request, Exam(kind='OLYM' if olymp else 'SOR'))


@staff_member_required
def exam_edit(request, exam_id):
    exam = get_object_or_404(Exam, id=exam_id)
    if not _can_manage(request.user, exam):
        messages.error(request, 'Это СОР/СОЧ не вашего класса.')
        return redirect('exam_list')
    if exam.status() != 'upcoming':
        messages.warning(request, ('Олимпиада' if exam.is_olympiad else 'СОР/СОЧ') + ' уже началась — изменить нельзя.')
        return redirect('exam_results', exam_id=exam.id)
    return _exam_form(request, exam)


@staff_member_required
def exam_delete(request, exam_id):
    exam = get_object_or_404(Exam, id=exam_id)
    if request.method == 'POST' and _can_manage(request.user, exam):
        name, olymp, cls = str(exam), exam.is_olympiad, exam.school_class
        exam.delete()
        messages.success(request, f'{name} удалён.')
        if olymp:
            return redirect('olympiad_list')
        return redirect(reverse('exam_list') + f'?cls={cls}')
    return redirect('exam_list')


def _result_rows(exam, students, attempts, now, per_student):
    """Строки таблицы результатов. per_student — у каждого ученика свои задачи (случайный
    экзамен или пересдача): колонки «№1..№N», в каждой выпавшая задача и балл."""
    tasks = list(exam.tasks.defer('test_cases'))
    count = exam.tasks_per_student()
    rows = []
    for st in students:
        attempt = attempts.get(st.id)
        answers = {a.task_id: a for a in attempt.answers.all()} if attempt else {}
        if attempt is None:
            status = 'not_started'
        elif attempt.is_active(now):
            status = 'in_progress'
        else:
            status = 'finished'
        if per_student:
            mine = attempt.task_list() if attempt else []
            cells = [{'task': t, 'answer': answers.get(t.id)} for t in mine]
            cells += [{'task': None, 'answer': None}] * (count - len(cells))
        else:
            cells = [{'task': t, 'answer': answers.get(t.id)} for t in tasks]
        rows.append({'student': st, 'attempt': attempt, 'status': status, 'cells': cells,
                     'grade': attempt.grade() if attempt else 0,
                     'exit_rows': exam_guard.exit_rows(attempt) if attempt else [],
                     'can_restore': attempt is not None and now < attempt.window.end_at
                                    and (not attempt.is_active(now) or bool(attempt.client))})
    return rows


def _olympiad_places(rows):
    """Олимпиада: сумма баллов по задачам, места (при равной сумме — кто раньше набрал последний балл)."""
    for row in rows:
        answers = [c['answer'] for c in row['cells'] if c['answer']]
        row['total'] = sum(a.best_score for a in answers)
        scored = [a.submitted_at for a in answers if a.best_score and a.submitted_at]
        row['last_at'] = max(scored) if scored else None
    rows.sort(key=lambda r: (-r['total'], r['last_at'] or timezone.now(), r['student'].full_name))
    place, prev = 0, None
    for i, row in enumerate(rows, 1):
        if row['total'] != prev:
            place, prev = i, row['total']
        row['place'] = place if row['attempt'] is not None else None


def _result_columns(exam, per_student):
    labels = [sl['label'] for sl in exam.slot_list()]
    if per_student:
        return [f'№{i}' + (f' {labels[i - 1]}' if i <= len(labels) else '')
                for i in range(1, exam.tasks_per_student() + 1)], labels
    return [f'{i}. {t.title}' for i, t in enumerate(exam.tasks.defer('test_cases'), 1)], labels


@staff_member_required
def exam_results(request, exam_id, retake_id=None):
    exam = get_object_or_404(Exam, id=exam_id)
    if not _can_manage(request.user, exam):
        messages.error(request, 'Это СОР/СОЧ не вашего класса.')
        return redirect('exam_list')
    now = timezone.now()
    tasks = list(exam.tasks.defer('test_cases'))
    class_students = sort_students(Student.objects.filter(school_class=exam.school_class).select_related('user'))
    retake = get_object_or_404(ExamRetake, id=retake_id, exam=exam) if retake_id is not None else None

    exam_attempts = {a.student_id: a for a in exam.attempts.filter(retake__isnull=True).prefetch_related('answers')}
    if retake is not None:
        students = sort_students(retake.students.select_related('user'))
        attempts = {a.student_id: a for a in retake.attempts.prefetch_related('answers')}
        rows = _result_rows(exam, students, attempts, now, per_student=True)
        for row in rows:    # рядом — оценка того же ученика за сам экзамен
            ea = exam_attempts.get(row['student'].id)
            row['exam_grade'] = ea.grade() if ea else 0
        state = retake.status(now)
        per_student = True
    elif exam.is_olympiad:
        students = sort_students(exam.participants.select_related('user'))
        merged, extra_of, pending = dict(exam_attempts), {}, {}
        for rt in exam.retakes.prefetch_related('students', 'attempts__answers'):
            by_student = {a.student_id: a for a in rt.attempts.all()}
            for st in rt.students.all():
                if st.id in exam_attempts:
                    continue
                if st.id in by_student:
                    merged.setdefault(st.id, by_student[st.id])
                    extra_of.setdefault(st.id, rt)
                elif rt.status(now) != 'finished':
                    pending[st.id] = rt
        rows = _result_rows(exam, students, merged, now, per_student=False)
        for row in rows:
            row['extra'] = extra_of.get(row['student'].id)
            row['extra_pending'] = None if row['attempt'] else pending.get(row['student'].id)
        _olympiad_places(rows)
        from .models import UpsolveAnswer
        ups = {}
        for u in UpsolveAnswer.objects.filter(exam=exam).only('student_id', 'task_id', 'best_score'):
            ups.setdefault(u.student_id, {})[u.task_id] = u.best_score
        for row in rows:     # дорешивание: лучший балл по задаче — олимпиада или дорешивание
            mine = ups.get(row['student'].id)
            if mine:
                olymp = {c['answer'].task_id: c['answer'].best_score for c in row['cells'] if c['answer']}
                row['upsolve_total'] = sum(max(olymp.get(t, 0), mine.get(t, 0)) for t in set(olymp) | set(mine))
                row['upsolve_solved'] = sum(1 for v in mine.values() if v == 100)
        state = exam.status(now)
        per_student = exam.is_random
    else:
        rows = _result_rows(exam, class_students, exam_attempts, now, per_student=exam.is_random)
        state = exam.status(now)
        per_student = exam.is_random

    retakes = list(exam.retakes.prefetch_related('students').all())
    if retake is None and retakes and not exam.is_olympiad:
        # Ученикам, назначенным на пересдачу, — вторая оценка (после окончания пересдачи).
        retake_attempts = {(a.retake_id, a.student_id): a
                           for a in ExamAttempt.objects.filter(exam=exam, retake__in=retakes)}
        assigned = {}
        for rt in retakes:       # retakes отсортированы по началу: у ученика список по порядку
            for st in rt.students.all():
                assigned.setdefault(st.id, []).append(rt)
        for row in rows:
            items = []
            for rt in assigned.get(row['student'].id, []):
                ra = retake_attempts.get((rt.id, row['student'].id))
                rstate = _attempt_state(rt, ra, now)
                items.append({'retake': rt, 'state': rstate,
                              'grade': (ra.grade() if ra else 0) if rstate == 'finished' else None})
            row['retake_items'] = items
            row['retake'] = items[-1]['retake'] if items else None
            if items:    # «последняя» пересдача — для совместимости и краткого показа
                row['retake_state'] = items[-1]['state']
                row['retake_grade'] = items[-1]['grade']
    for rt in retakes:
        rt.state = rt.status(now)
        rt.student_names = ', '.join(s.full_name for s in rt.students.all())
        rt.attempt_count = rt.attempts.count()

    columns, labels = _result_columns(exam, per_student)
    return render(request, 'exam_results.html', {
        'exam': exam, 'tasks': tasks, 'rows': rows, 'state': state, 'columns': columns,
        'slot_labels': labels, 'retake': retake, 'retakes': retakes,
        'has_retakes': bool(retakes) and not exam.is_olympiad, 'per_student': per_student,
        'max_total': task_max(exam) * exam.tasks_per_student(), 'task_max': task_max(exam),
        'exam_finished': exam.status(now) == 'finished',
        'upsolve_open': upsolve_open(exam, now), 'has_upsolve': exam.is_olympiad and any('upsolve_total' in r for r in rows),
    })


@staff_member_required
def retake_create(request, exam_id):
    exam = get_object_or_404(Exam, id=exam_id)
    if not _can_manage(request.user, exam):
        messages.error(request, 'Это СОР/СОЧ не вашего класса.')
        return redirect('exam_list')
    now = timezone.now()
    if exam.is_olympiad:
        return _olympiad_extra_create(request, exam, now)
    if exam.status(now) != 'finished':
        messages.warning(request, 'Пересдачу можно назначить только после окончания СОР/СОЧ.')
        return redirect('exam_results', exam_id=exam.id)

    exam_attempts = {a.student_id: a for a in exam.attempts.filter(retake__isnull=True).prefetch_related('answers')}
    in_retake = {}
    for rt in exam.retakes.prefetch_related('students'):
        for st in rt.students.all():
            in_retake.setdefault(st.id, []).append(rt)
    students = sort_students(Student.objects.filter(school_class=exam.school_class))
    for st in students:
        attempt = exam_attempts.get(st.id)
        st.exam_grade = attempt.grade() if attempt else 0
        st.took_part = attempt is not None
        mine = in_retake.get(st.id, [])
        st.retake_count = len(mine)
        st.max_retakes = MAX_RETAKES
        st.existing_retake = mine[-1] if mine else None
        st.retakes_full = len(mine) >= MAX_RETAKES
    allowed = {st.id for st in students if not st.retakes_full}

    if request.method == 'POST':
        errors = []
        chosen_ids = {int(x) for x in request.POST.getlist('students') if x.isdigit()} & allowed
        start_raw = request.POST.get('start_at', '')
        duration_raw = request.POST.get('duration_minutes', '')
        if not chosen_ids:
            errors.append('Выберите хотя бы одного ученика для пересдачи.')
        start_at = None
        try:
            start_at = timezone.make_aware(datetime.strptime(start_raw, '%Y-%m-%dT%H:%M'))
        except (ValueError, TypeError):
            errors.append('Укажите дату и время начала пересдачи.')
        try:
            duration = int(duration_raw)
            if not 1 <= duration <= EXAM_MAX_DURATION:
                raise ValueError
        except (ValueError, TypeError):
            duration = None
            errors.append(f'Длительность — от 1 до {EXAM_MAX_DURATION} минут.')
        if start_at and duration and start_at + timedelta(minutes=duration) <= now:
            errors.append('Время пересдачи уже прошло — укажите время в будущем.')
        if not errors:
            retake = ExamRetake.objects.create(exam=exam, start_at=start_at, duration_minutes=duration,
                                               created_by=_teacher(request.user))
            retake.students.set(Student.objects.filter(id__in=chosen_ids))
            messages.success(request, f'Пересдача назначена: {len(chosen_ids)} уч., '
                                      f'{timezone.localtime(start_at):%d.%m.%Y %H:%M}, {duration} мин. '
                                      f'Каждому выпадут другие случайные задачи.')
            return redirect('exam_results', exam_id=exam.id)
        for e in errors:
            messages.error(request, e)
        values = {'start_at': start_raw, 'duration_minutes': duration_raw}
        selected = chosen_ids
    else:
        soon = timezone.localtime(now + timedelta(minutes=30)).replace(second=0, microsecond=0)
        soon = soon.replace(minute=soon.minute - soon.minute % 5)
        values = {'start_at': soon.strftime('%Y-%m-%dT%H:%M'), 'duration_minutes': exam.duration_minutes}
        selected = set()
    return render(request, 'retake_form.html', {
        'exam': exam, 'students': students, 'selected': selected, 'v': values,
        'max_duration': EXAM_MAX_DURATION, 'task_count': exam.tasks_per_student(),
    })


def _olympiad_extra_create(request, exam, now):
    """Олимпиада: участникам, которые её не писали, назначается своё время на ту же олимпиаду
    (те же задачи, результат идёт в общую таблицу)."""
    if exam.status(now) != 'finished':
        messages.warning(request, 'Дополнительное время можно назначить после окончания олимпиады.')
        return redirect('exam_results', exam_id=exam.id)
    wrote = set(exam.attempts.values_list('student_id', flat=True))        # писали — в своё время или в дополнительное
    waiting = {}
    for rt in exam.retakes.prefetch_related('students'):
        if rt.status(now) != 'finished':
            for st in rt.students.all():
                waiting[st.id] = rt
    students = [st for st in sort_students(exam.participants.all()) if st.id not in wrote]
    for st in students:
        st.waiting = waiting.get(st.id)
    allowed = {st.id for st in students if not st.waiting}
    if request.method == 'POST':
        errors = []
        chosen_ids = {int(x) for x in request.POST.getlist('students') if x.isdigit()} & allowed
        start_raw, duration_raw = request.POST.get('start_at', ''), request.POST.get('duration_minutes', '')
        if not chosen_ids:
            errors.append('Выберите хотя бы одного ученика.')
        start_at = duration = None
        try:
            start_at = timezone.make_aware(datetime.strptime(start_raw, '%Y-%m-%dT%H:%M'))
        except (ValueError, TypeError):
            errors.append('Укажите дату и время начала.')
        try:
            duration = int(duration_raw)
            if not 1 <= duration <= EXAM_MAX_DURATION:
                raise ValueError
        except (ValueError, TypeError):
            duration = None
            errors.append(f'Длительность — от 1 до {EXAM_MAX_DURATION} минут.')
        if start_at and duration and start_at + timedelta(minutes=duration) <= now:
            errors.append('Это время уже прошло — укажите время в будущем.')
        if not errors:
            rt = ExamRetake.objects.create(exam=exam, start_at=start_at, duration_minutes=duration,
                                           created_by=_teacher(request.user))
            rt.students.set(Student.objects.filter(id__in=chosen_ids))
            messages.success(request, f'Назначено: {len(chosen_ids)} уч., {timezone.localtime(start_at):%d.%m.%Y %H:%M}, '
                                      f'{duration} мин. Они увидят олимпиаду в своём разделе «Олимпиада».')
            return redirect('exam_results', exam_id=exam.id)
        for e in errors:
            messages.error(request, e)
        values, selected = {'start_at': start_raw, 'duration_minutes': duration_raw}, chosen_ids
    else:
        soon = timezone.localtime(now + timedelta(minutes=30)).replace(second=0, microsecond=0)
        soon = soon.replace(minute=soon.minute - soon.minute % 5)
        values, selected = {'start_at': soon.strftime('%Y-%m-%dT%H:%M'), 'duration_minutes': exam.duration_minutes}, set()
    return render(request, 'olympiad_extra_form.html', {
        'exam': exam, 'students': students, 'selected': selected, 'v': values, 'max_duration': EXAM_MAX_DURATION,
        'task_count': exam.tasks.count(),
    })


@staff_member_required
def retake_delete(request, exam_id, retake_id):
    exam = get_object_or_404(Exam, id=exam_id)
    retake = get_object_or_404(ExamRetake, id=retake_id, exam=exam)
    if request.method == 'POST' and _can_manage(request.user, exam):
        if retake.attempts.exists():
            messages.warning(request, 'Ученики уже начали писать — удалить нельзя, чтобы не потерять результаты.')
        else:
            retake.delete()
            messages.success(request, 'Дополнительное время удалено.' if exam.is_olympiad else 'Пересдача удалена.')
    return redirect('exam_results', exam_id=exam.id)


# ---------------------------------------------------------------- олимпиада: участники

@staff_member_required
def olympiad_participants(request, exam_id):
    """Кто видит олимпиаду: учитель выбирает класс, затем ученика из этого класса и добавляет."""
    exam = get_object_or_404(Exam, id=exam_id, kind='OLYM')
    if request.method == 'POST':
        action = request.POST.get('action')
        ids = [int(x) for x in request.POST.getlist('student') if x.isdigit()]
        students = list(Student.objects.filter(id__in=ids))
        if action == 'add' and students:
            exam.participants.add(*students)
            messages.success(request, 'Добавлены: ' + ', '.join(s.full_name for s in students) + '.')
        elif action == 'add_class':
            cls = normalize_school_class(request.POST.get('school_class', ''))
            whole = list(Student.objects.filter(school_class=cls))
            if whole:
                exam.participants.add(*whole)
                messages.success(request, f'Добавлен весь класс {cls}: {len(whole)} учеников.')
        elif action == 'remove' and students:
            started = set(exam.attempts.filter(student__in=students).values_list('student_id', flat=True))
            keep = [s for s in students if s.id in started]
            exam.participants.remove(*[s for s in students if s.id not in started])
            if keep:
                messages.warning(request, 'Уже начали олимпиаду — убрать нельзя: ' + ', '.join(s.full_name for s in keep) + '.')
            else:
                messages.success(request, 'Убраны: ' + ', '.join(s.full_name for s in students) + '.')
        return redirect('olympiad_participants', exam_id=exam.id)

    participants = sort_students(exam.participants.all())
    chosen = {s.id for s in participants}
    by_class = {}
    for st in sort_students(Student.objects.exclude(school_class='')):
        by_class.setdefault(st.school_class, []).append(
            {'id': st.id, 'name': st.full_name, 'in': st.id in chosen})
    classes = sorted(by_class, key=lambda c: (len(c), c))
    started = set(exam.attempts.values_list('student_id', flat=True))
    for st in participants:
        st.started = st.id in started
    return render(request, 'olympiad_participants.html', {
        'exam': exam, 'participants': participants, 'classes': classes, 'by_class': by_class,
    })


# ---------------------------------------------------------------- раздел «Олимпиада» (отдельно от СОР/СОЧ)

@login_required
def olympiad_list(request):
    now = timezone.now()
    if request.user.is_staff:
        olymps = list(Exam.objects.filter(kind='OLYM').prefetch_related('tasks'))
        for o in olymps:
            o.state = o.status(now)
            o.participant_count = o.participants.count()
            o.task_count = len(o.tasks.all())
            o.upsolve_open = upsolve_open(o, now)
        return render(request, 'olympiads_teacher.html', {'olympiads': olymps})
    student = get_object_or_404(Student, user=request.user)
    olymps = list(Exam.objects.filter(kind='OLYM', participants=student).prefetch_related('tasks'))
    attempts = {a.exam_id: a for a in ExamAttempt.objects.filter(student=student, exam__in=olymps, retake__isnull=True)
                .prefetch_related('answers')}
    active, upcoming, finished = [], [], []
    for o in olymps:
        o.my_attempt = attempts.get(o.id)
        o.extra = None
        o.window = o
        if o.my_attempt is None:              # не писал в общее время — смотрим назначенное дополнительное
            o.extra, extra_attempt = olympiad_extra(o, student)
            if o.extra is not None:
                o.window, o.my_attempt = o.extra, extra_attempt
        o.state = _attempt_state(o.window, o.my_attempt, now)
        o.my_total = sum(a.best_score for a in o.my_attempt.answers.all()) if o.my_attempt else 0
        o.max_total = 100 * len(o.tasks.all())
        o.upsolve_open = o.state == 'finished' and upsolve_open(o, now)
        {'active': active, 'upcoming': upcoming}.get(o.state, finished).append(o)
    upcoming.sort(key=lambda e: e.window.start_at)
    return render(request, 'olympiads_student.html', {'active': active, 'upcoming': upcoming, 'finished': finished})


@staff_member_required
def olympiad_tasks(request, exam_id):
    """Задачи олимпиады: загрузка из JSON (как импорт задач) и удаление из олимпиады.
    Загруженные задачи скрыты из каталога — их видят только участники."""
    from .views import TASK_IMPORT_MAX_BYTES, _parse_tasks_json
    import json
    from django.db import transaction
    exam = get_object_or_404(Exam, id=exam_id, kind='OLYM')
    started = exam.status() != 'upcoming'
    pasted = ''
    if request.method == 'POST':
        action = request.POST.get('action', 'import')
        if action == 'remove':
            if started:
                messages.warning(request, 'Олимпиада уже началась — убирать задачи нельзя.')
            else:
                exam.tasks.remove(*Task.objects.filter(id__in=[int(x) for x in request.POST.getlist('task') if x.isdigit()]))
                messages.success(request, 'Задача убрана из олимпиады (на сайте она осталась скрытой).')
            return redirect('olympiad_tasks', exam_id=exam.id)
        upload = request.FILES.get('json_file')
        pasted = request.POST.get('json_text', '')
        raw = None
        if started:
            messages.warning(request, 'Олимпиада уже началась — добавлять задачи нельзя.')
        elif upload:
            if upload.size > TASK_IMPORT_MAX_BYTES:
                messages.error(request, f'Файл слишком большой (максимум {TASK_IMPORT_MAX_BYTES // 1024 // 1024} МБ).')
            else:
                raw = upload.read()
        elif pasted.strip():
            raw = pasted.encode('utf-8')
        else:
            messages.error(request, 'Выберите JSON-файл или вставьте JSON в поле.')
        if raw is not None:
            try:
                data = json.loads(raw.decode('utf-8-sig'))
            except (UnicodeDecodeError, ValueError) as exc:
                messages.error(request, f'Это не похоже на правильный JSON: {exc}')
            else:
                items, errors, existing = _parse_tasks_json(data, reuse_existing=True)
                if errors:
                    for e in errors[:30]:
                        messages.error(request, e)
                    messages.warning(request, 'Ничего не добавлено — исправьте ошибки и загрузите снова.')
                else:
                    added, updated = [], 0
                    with transaction.atomic():
                        for item in items:
                            tags = item.pop('tags')
                            item['hidden'] = True
                            update_id = item.pop('_update_id', None)
                            if update_id:
                                Task.objects.filter(id=update_id).update(**item)
                                task = Task.objects.get(id=update_id)
                                updated += 1
                            else:
                                task = Task.objects.create(**item)
                            for name in tags:
                                tag, _ = Tag.objects.get_or_create(name=name)
                                task.tags.add(tag)
                            added.append(task)
                        if request.POST.get('replace'):      # заменить задачи олимпиады задачами из файла
                            exam.tasks.set([*added, *existing])
                        else:
                            exam.tasks.add(*added, *existing)
                    msg = f'Добавлено задач: {len(added) + len(existing)}'
                    if updated:
                        msg += f', из них обновлено из файла: {updated}'
                    if existing:
                        msg += f' (уже были на сайте, взяты оттуда: {len(existing)})'
                    messages.success(request, msg + '.')
                    return redirect('olympiad_tasks', exam_id=exam.id)
    tasks = list(exam.tasks.defer('test_cases').prefetch_related('tags'))
    counts = dict(exam.tasks.values_list('id', 'test_cases'))
    for t in tasks:
        t.test_count = len(counts.get(t.id) or [])
    return render(request, 'olympiad_tasks.html', {
        'exam': exam, 'tasks': tasks, 'started': started, 'pasted': pasted,
        'max_mb': TASK_IMPORT_MAX_BYTES // 1024 // 1024,
    })


# ---------------------------------------------------------------- «▶ Запустить» для C++ (на сервере)

CPP_RUN_THROTTLE_SECONDS = 5
CPP_RUN_MAX_CODE = 64 * 1024
CPP_RUN_MAX_INPUT = 1024 * 1024


@login_required
def run_cpp(request):
    """Запуск C++ без проверки тестами: браузер сам C++ не умеет, поэтому компилируем на сервере.
    Не чаще раза в CPP_RUN_THROTTLE_SECONDS секунд на ученика, 2 секунды на запуск."""
    from django.http import JsonResponse
    from .autotest import run_cpp_once
    if request.method != 'POST':
        return JsonResponse({'error': 'POST'}, status=405)
    if not cpp_available():
        return JsonResponse({'compile_error': 'C++ на сервере недоступен (нет компилятора g++).'})
    code = (request.POST.get('code') or '').replace('\r\n', '\n')
    stdin = (request.POST.get('stdin') or '').replace('\r\n', '\n')
    if not code.strip():
        return JsonResponse({'compile_error': 'Код пустой.'})
    if len(code) > CPP_RUN_MAX_CODE or len(stdin) > CPP_RUN_MAX_INPUT:
        return JsonResponse({'compile_error': 'Слишком большой код или ввод.'})
    if not cache.add(f'cpp_run:{request.user.id}', 1, CPP_RUN_THROTTLE_SECONDS):
        return JsonResponse({'wait': CPP_RUN_THROTTLE_SECONDS})
    return JsonResponse(run_cpp_once(code, stdin, time_limit=2))


# ---------------------------------------------------------------- предпросмотр для учителя

PREVIEW_THROTTLE_SECONDS = 5


def _preview_task_ids(request, exam, reshuffle=False):
    """Задачи, как их увидит ученик. У случайных СОР у каждого свой набор — показываем один пример
    (запоминаем в сессии, чтобы вкладки не менялись; «Другой вариант» — новый набор)."""
    key = f'exam_preview:{exam.id}'
    if exam.random_slots or exam.is_random:
        ids = request.session.get(key)
        if reshuffle or not ids:
            if exam.random_slots:
                ids = [t for t in _random_match([_slot_candidates(sl) for sl in exam.random_slots]) if t is not None]
            else:
                pool = list(exam.tasks.values_list('id', flat=True))
                ids = random.sample(pool, min(exam.random_count, len(pool)))
            request.session[key] = ids
        by_id = {t.id: t for t in Task.objects.defer('test_cases').filter(id__in=ids)}
        return [by_id[i] for i in ids if i in by_id]
    return list(exam.tasks.defer('test_cases'))


@staff_member_required
def exam_preview(request, exam_id, task_id=None):
    """Учитель смотрит СОР/СОЧ или олимпиаду глазами ученика: вкладки задач, условия, поле для кода.
    Решение можно проверить тестами — результат только показывается, ничего не сохраняется."""
    from .views import _apply_task_language, _get_content_lang
    exam = get_object_or_404(Exam, id=exam_id)
    if not _can_manage(request.user, exam):
        messages.error(request, 'Это СОР/СОЧ не вашего класса.')
        return redirect('exam_list')
    tasks = _preview_task_ids(request, exam, reshuffle=request.GET.get('shuffle') == '1')
    if request.GET.get('shuffle') == '1':
        return redirect('exam_preview', exam_id=exam.id)
    letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    for i, t in enumerate(tasks):
        t.letter = letters[i] if i < len(letters) else str(i + 1)
    lang = _get_content_lang(request)
    _apply_task_language(tasks, lang)
    task = next((t for t in tasks if t.id == task_id), None) if task_id else None
    if task_id and task is None:
        return redirect('exam_preview', exam_id=exam.id)

    check, code, language = None, '', 'python'
    if task is not None and request.method == 'POST':
        code = (request.POST.get('code') or '').replace('\r\n', '\n')
        language = request.POST.get('language', 'python') if exam.is_olympiad else 'python'
        if language not in LANGUAGES:
            language = 'python'
        if not code.strip():
            messages.warning(request, 'Код пустой.')
        elif not cache.add(f'exam_preview_run:{request.user.id}', 1, PREVIEW_THROTTLE_SECONDS):
            messages.warning(request, f'Проверять можно не чаще раза в {PREVIEW_THROTTLE_SECONDS} секунд.')
        elif language == 'cpp' and not cpp_available():
            messages.error(request, 'C++ на сервере недоступен.')
        else:
            full = Task.objects.get(id=task.id)
            result = run_autotests(full, code, language)
            if not result.get('available'):
                messages.error(request, 'У задачи нет тестов — проверить нельзя.')
            else:
                score = olympiad_points(full, result) if exam.is_olympiad else _score(result['passed'], result['total'])
                check = {'score': score, 'passed': result['passed'], 'total': result['total'],
                         'results': result['results'], 'compile_error': result.get('compile_error', ''),
                         'groups': group_summary(full, result['results'])[0] if full.test_groups else None}
    return render(request, 'exam_preview.html', {
        'exam': exam, 'tasks': tasks, 'task': task, 'check': check, 'code': code, 'language': language,
        'task_max': task_max(exam), 'max_subs': max_submissions(exam),
        'languages': (LANGUAGES if cpp_available() else {'python': LANGUAGES['python']}) if exam.is_olympiad else None,
        'randomized': bool(exam.random_slots or exam.is_random),
    })


# ---------------------------------------------------------------- дорешивание олимпиады

UPSOLVE_MAX_SUBMISSIONS = 50       # на задачу — чтобы не грузить сервер бесконечными отправками


def upsolve_open(exam, now=None):
    """Дорешивание открыто: олимпиада и всё доп. время закончились, и учитель его не выключил.
    Пока у кого-то идёт или впереди доп. время — закрыто (чтобы решения не утекли)."""
    if not exam.upsolve:
        return False
    now = now or timezone.now()
    if exam.status(now) != 'finished':
        return False
    return all(rt.status(now) == 'finished' for rt in exam.retakes.all())


def _upsolve_student(request, exam_id):
    """(ученик, работа) или (None, работа) с сообщением, если дорешивать нельзя.
    Олимпиада — участники; СОР/СОЧ — те, кто писал работу (свой вариант задач)."""
    exam = get_object_or_404(Exam, id=exam_id)
    student = Student.objects.filter(user=request.user).first()
    if exam.is_olympiad:
        if student is None or not exam.participants.filter(id=student.id).exists():
            messages.error(request, 'Вас не добавили в эту олимпиаду.')
            return None, exam
    elif student is None or not ExamAttempt.objects.filter(exam=exam, student=student, started_at__isnull=False).exists():
        messages.error(request, 'Дорешивать могут только те, кто писал эту работу.')
        return None, exam
    if not upsolve_open(exam):
        messages.warning(request, 'Дорешивание этой работы сейчас закрыто.')
        return None, exam
    return student, exam


def _upsolve_back(exam):
    return redirect('olympiad_list' if exam.is_olympiad else 'exam_list')


def _upsolve_task_ids(exam, student):
    """Задачи для дорешивания: олимпиада — все; СОР/СОЧ — задачи своего варианта (и пересдачи)."""
    if exam.is_olympiad:
        return list(exam.tasks.order_by('id').values_list('id', flat=True))
    ids = []
    for a in ExamAttempt.objects.filter(exam=exam, student=student, started_at__isnull=False).order_by('started_at'):
        for t in a.task_list():
            if t.id not in ids:
                ids.append(t.id)
    return ids


def _olympiad_best(exam, student):
    """Лучшие баллы ученика на самой олимпиаде (общее время или доп. время): {task_id: балл}."""
    best = {}
    for ans in ExamAnswer.objects.filter(attempt__exam=exam, attempt__student=student):
        best[ans.task_id] = max(best.get(ans.task_id, 0), ans.best_score)
    return best


@login_required
def olympiad_upsolve(request, exam_id):
    """Дорешивание: список задач олимпиады с баллами на олимпиаде и в дорешивании."""
    from .models import UpsolveAnswer
    if request.user.is_staff:
        return redirect('exam_results', exam_id=exam_id)
    student, exam = _upsolve_student(request, exam_id)
    if student is None:
        return _upsolve_back(exam)
    ids = _upsolve_task_ids(exam, student)
    order = {tid: i for i, tid in enumerate(ids)}
    tasks = sorted(Task.objects.filter(id__in=ids).defer('test_cases'), key=lambda t: order[t.id])
    from .views import _apply_task_language, _get_content_lang
    _apply_task_language(tasks, _get_content_lang(request))
    olymp = _olympiad_best(exam, student)
    ups = {u.task_id: u for u in UpsolveAnswer.objects.filter(exam=exam, student=student)}
    for t in tasks:
        t.olymp_score = olymp.get(t.id)
        t.upsolve = ups.get(t.id)
        t.best_now = max(olymp.get(t.id) or 0, t.upsolve.best_score if t.upsolve else 0)
    return render(request, 'olympiad_upsolve.html', {
        'exam': exam, 'tasks': tasks, 'max_total': task_max(exam) * len(tasks), 'task_max': task_max(exam),
        'olymp_total': sum(v for v in olymp.values()), 'now_total': sum(t.best_now for t in tasks),
        'took_part': ExamAttempt.objects.filter(exam=exam, student=student).exists(),
    })


@login_required
def olympiad_upsolve_task(request, exam_id, task_id):
    from .models import UpsolveAnswer
    if request.user.is_staff:
        return redirect('exam_results', exam_id=exam_id)
    student, exam = _upsolve_student(request, exam_id)
    if student is None:
        return _upsolve_back(exam)
    if task_id not in _upsolve_task_ids(exam, student):
        raise Http404
    task = get_object_or_404(Task if request.method == 'POST' else Task.objects.defer('test_cases'), id=task_id)
    answer = UpsolveAnswer.objects.filter(exam=exam, student=student, task=task).first()
    back = redirect('olympiad_upsolve_task', exam_id=exam.id, task_id=task.id)
    if request.method == 'POST':
        if answer is not None and answer.submissions_count >= UPSOLVE_MAX_SUBMISSIONS:
            messages.warning(request, f'По этой задаче уже {UPSOLVE_MAX_SUBMISSIONS} отправок — это максимум.')
            return back
        code = (request.POST.get('code') or '').replace('\r\n', '\n')
        if not code.strip():
            messages.warning(request, 'Код пустой — напишите решение перед отправкой.')
            return back
        if not cache.add(f'upsolve_submit:{student.id}', 1, EXAM_SUBMIT_THROTTLE_SECONDS):
            messages.warning(request, f'Подождите {EXAM_SUBMIT_THROTTLE_SECONDS} секунд перед повторной отправкой.')
            return back
        language = request.POST.get('language', 'python')
        if language not in LANGUAGES:
            language = 'python'
        if language == 'cpp' and not cpp_available():
            messages.error(request, 'C++ на сервере сейчас недоступен — отправьте решение на Python.')
            return back
        result = run_autotests(task, code, language)
        passed, total = (result['passed'], result['total']) if result.get('available') else (0, len(task.test_cases or []))
        score = olympiad_points(task, result) if exam.is_olympiad else _score(passed, total)
        answer = answer or UpsolveAnswer(exam=exam, student=student, task=task)
        answer.code, answer.language = code, language
        answer.submissions_count += 1
        answer.submitted_at = timezone.now()
        answer.tests_passed, answer.tests_total = passed, total
        answer.results = result.get('results', [])
        answer.compile_error = result.get('compile_error', '')
        if score >= answer.best_score:
            answer.best_score, answer.best_code, answer.best_language = score, code, language
        answer.save()
        if result.get('compile_error'):
            messages.error(request, 'Ошибка компиляции — программа не запустилась (подробности ниже).')
        else:
            detail = ''
            if task.test_groups and result.get('available'):
                groups = group_summary(task, answer.results)[0]
                detail = ' Группы: ' + ', '.join(f"{g['n']}) {'✓' if g['got'] else '✗'} {g['got']}/{g['points']}" for g in groups) + '.'
            messages.success(request, f'Пройдено тестов {passed} из {total} — {score} баллов.{detail} '
                                      f'Лучший результат в дорешивании: {answer.best_score}/{task_max(exam)}.')
        return back
    from .views import _apply_task_language, _get_content_lang
    _apply_task_language([task], _get_content_lang(request))
    return render(request, 'olympiad_upsolve_task.html', {
        'exam': exam, 'task': task, 'answer': answer, 'task_max': task_max(exam),
        'olymp_score': _olympiad_best(exam, student).get(task.id),
        'languages': LANGUAGES if cpp_available() else {'python': LANGUAGES['python']},
        'language': answer.language if answer else 'python',
        'groups': group_summary(task, answer.results)[0] if (answer and task.test_groups) else None,
        'submissions_left': UPSOLVE_MAX_SUBMISSIONS - (answer.submissions_count if answer else 0),
    })


@staff_member_required
def olympiad_upsolve_toggle(request, exam_id):
    """Учитель включает/выключает дорешивание олимпиады или СОР/СОЧ."""
    exam = get_object_or_404(Exam, id=exam_id)
    if not _can_manage(request.user, exam):
        raise Http404
    if request.method == 'POST':
        exam.upsolve = not exam.upsolve
        exam.save(update_fields=['upsolve'])
        messages.success(request, ('Дорешивание включено' if exam.upsolve else 'Дорешивание выключено') + f': «{exam.title}».')
    nxt = request.POST.get('next', '')
    return redirect(nxt if nxt.startswith('/') and not nxt.startswith('//') else 'olympiad_list')
