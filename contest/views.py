from django.conf import settings
import json
import logging
import re
from datetime import timedelta
from urllib.parse import quote, urlencode

from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.utils.http import url_has_allowed_host_and_scheme
from django.contrib.auth.decorators import login_required
from django.db.models import Sum, Count, Q, Case, When, Value, IntegerField, F, Prefetch
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth.models import User
from django.contrib import messages
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from .names import sort_students
from .guest import guest_ok, me
from .models import LoginEvent, Task, Submission, Attempt, Student, Course, Teacher, Topic, Subtopic, Tag, ClassBonus, normalize_school_class
from .forms import StudentRegistrationForm
from .autotest import run_autotests, MAX_TEST_CASES
from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.clickjacking import xframe_options_sameorigin

logger = logging.getLogger(__name__)

SUBMISSION_COOLDOWN = timedelta(minutes=1)  # пауза между отправками одной задачи


# Вход: после стольких неверных попыток подряд логин блокируется на LOGIN_LOCKOUT_SECONDS
# (без проверки пароля — чтобы многократные нажатия "Войти" не грузили CPU).
LOGIN_MAX_FAILED = 5
LOGIN_LOCKOUT_SECONDS = 60
LOGIN_LONG_MAX_FAILED, LOGIN_LONG_LOCKOUT_SECONDS = 20, 15 * 60   # 20 неверных за 15 минут — блок на 15 минут
# Регистрация: повторные нажатия с тем же логином в течение этого времени не создают
# аккаунт заново, а отправляют на страницу входа.
REGISTER_LOCK_SECONDS = 30

# Баллы, которыми учитель может поощрить/наказать целый класс за атмосферу на уроке —
# без какой-либо строгой методики, просто когда учителю хочется. Обычные значения ±1/±2;
# +7 и -6 — крайние оценки для по-настоящему запомнившегося (в любую сторону) урока,
# ставятся редко (это объясняется в критериях на странице лидерборда, не в самой кнопке).
# Оценка атмосферы на уроке: шкала от −10 (совсем не понравилось) через 0 (нейтрально) до +10 (всё классно).
CLASS_BONUS_MIN, CLASS_BONUS_MAX = -10, 10


def _bonus_color(p):
    """Цвет кнопки шкалы: красный (−10) → серый (0) → зелёный (+10)."""
    k = abs(p) / CLASS_BONUS_MAX
    if p < 0:
        rgb = (int(108 + (220 - 108) * k), int(117 + (53 - 117) * k), int(125 + (69 - 125) * k))
    else:
        rgb = (int(108 + (25 - 108) * k), int(117 + (135 - 117) * k), int(125 + (84 - 125) * k))
    return '#%02x%02x%02x' % rgb


CLASS_BONUS_PRESETS = [(p, _bonus_color(p)) for p in range(CLASS_BONUS_MIN, CLASS_BONUS_MAX + 1)]
CLASS_BONUS_ALLOWED_VALUES = {points for points, _ in CLASS_BONUS_PRESETS}


def _grade_of(school_class):
    """Параллель ученика — числовая часть класса без буквы: '7А' -> '7', '10Б' -> '10'."""
    match = re.match(r'\d+', (school_class or '').strip())
    return match.group() if match else (school_class or '').strip()


# Общий балл в лидерборде = сумма (коэффициент сложности задачи * оценка учителя за неё).
# Коэффициент зависит от уровня задачи: лёгкая — 1, средняя — 2, сложная — 3.
LEADERBOARD_COEFFICIENT_BY_LEVEL = {'A': 1, 'B': 2, 'C': 3}

LEADERBOARD_COEFFICIENT_CASE = Case(
    When(submissions__task__level='A', then=Value(LEADERBOARD_COEFFICIENT_BY_LEVEL['A'])),
    When(submissions__task__level='B', then=Value(LEADERBOARD_COEFFICIENT_BY_LEVEL['B'])),
    When(submissions__task__level='C', then=Value(LEADERBOARD_COEFFICIENT_BY_LEVEL['C'])),
    default=Value(0),
    output_field=IntegerField(),
)

# score * коэффициент — очки за одну решённую задачу.
LEADERBOARD_SCORE_EXPR = F('submissions__score') * LEADERBOARD_COEFFICIENT_CASE


def _class_leaderboard_rows(school_classes):
    """Рейтинг классов: средний балл (округлённый до целого) по ВСЕМ ученикам класса
    + бонусные баллы, которые классу вручную поставил учитель за атмосферу на уроке.
    school_classes — классы, которые нужно включить в таблицу (одной параллели)."""
    rows = []
    for cls in school_classes:
        students_in_class = Student.objects.filter(school_class=cls).annotate(
            total_score=Sum(LEADERBOARD_SCORE_EXPR, filter=Q(submissions__is_graded=True)),
        )
        scores = [student.total_score or 0 for student in students_in_class]
        avg_score = round(sum(scores) / len(scores)) if scores else 0
        bonus = ClassBonus.objects.filter(school_class=cls).aggregate(total=Sum('points'))['total'] or 0
        rows.append({
            'school_class': cls,
            'student_count': len(scores),
            'avg_score': avg_score,
            'bonus': bonus,
            'total': avg_score + bonus,
        })
    rows.sort(key=lambda row: row['total'], reverse=True)
    return rows


def _tasks_by_level_and_solved(qs=None):
    """Задачи с числом учеников, решивших их на 10/10 (task.solved_count), в порядке:
    уровень A→B→C, внутри уровня — сначала самые решаемые, затем по названию.
    Подсчёт и сортировка — одним SQL-запросом в базе (COUNT + ORDER BY), без
    перебора в Python."""
    qs = Task.objects.all() if qs is None else qs
    return qs.annotate(
        solved_count=Count('submission', filter=Q(submission__is_graded=True, submission__score=10)),
    ).order_by('level', '-solved_count', 'title')


def _minutes_left(delta):
    """Сколько минут ждать (с округлением вверх, минимум 1)."""
    return max(1, -(-int(delta.total_seconds()) // 60))


def _cooldown_remaining(submission):
    """Сколько ещё осталось ждать до повторной отправки этой задачи (или None, если можно отправлять)."""
    if not submission.last_submitted_at:
        return None
    elapsed = timezone.now() - submission.last_submitted_at
    if elapsed >= SUBMISSION_COOLDOWN:
        return None
    return SUBMISSION_COOLDOWN - elapsed


def _autotest_is_stale(submission):
    """Нужно ли (пере)запускать автотесты: ещё не пробовали ни разу, либо ученик
    отправил код заново после последнего прогона (last_submitted_at обновился)."""
    if submission.autotest_checked_at is None:
        return True
    if submission.last_submitted_at and submission.last_submitted_at > submission.autotest_checked_at:
        return True
    return False


def _record_attempt(submission, key_count=None, pointer_count=None):
    """Сохраняет только что отправленный код как новую попытку (история попыток по задаче)."""
    last = submission.attempts.order_by('-number').first()
    return Attempt.objects.create(
        submission=submission,
        number=(last.number + 1) if last else 1,
        code=submission.code or '',
        submitted_at=submission.last_submitted_at or timezone.now(),
        key_count=key_count,
        pointer_count=pointer_count,
    )


def _count_param(request, name):
    """Число из скрытого поля формы (нажатия/движения) или None, если поля нет/оно не число."""
    raw = request.POST.get(name, '')
    return min(int(raw), 10 ** 6) if raw.isdigit() else None


def _refresh_autotests(submission):
    """Прогоняет код ученика через тест-кейсы задачи (contest/autotest.py) и сохраняет
    результат прямо в отправке. Возвращает результат прогона (dict из run_autotests).
    Никогда не бросает исключение наружу — не должно мешать ученику отправить решение,
    даже если сам прогон тестов почему-то упал."""
    try:
        result = run_autotests(submission.task, submission.code or '')
    except Exception:
        logger.exception('Непредвиденная ошибка автотестов решения #%s', submission.pk)
        result = {'available': False}

    submission.autotest_checked_at = timezone.now()
    update_fields = ['autotest_checked_at']
    if result.get('available'):
        submission.autotest_passed = result.get('passed')
        submission.autotest_total = result.get('total')
        submission.autotest_results = result.get('results', [])
        update_fields += ['autotest_passed', 'autotest_total', 'autotest_results']
    submission.save(update_fields=update_fields)
    return result


def autotest_score(passed, total):
    """Балл по автотестам: доля пройденных тестов из 10 (для 5 тестов — по 2 балла за тест:
    5/5 → 10, 4/5 → 8, 3/5 → 6, 2/5 → 4, 1/5 → 2, 0/5 → 0)."""
    if not total:
        return 0
    return int(10 * passed / total + 0.5)


def _submit_attempt(submission, key_count=None, pointer_count=None):
    """Всё, что происходит после сохранения нового кода: попытка в истории, автотесты и —
    если у задачи есть тесты — сразу оценка по ним. Итоговая оценка по задаче остаётся
    лучшей из всех попыток; учитель может потом исправить автоматическую оценку.
    Возвращает текст сообщения для ученика."""
    attempt = _record_attempt(submission, key_count, pointer_count)
    if not submission.task.test_cases:
        return 'Код отправлен! Преподаватель проверит ваше решение и выставит балл.'

    result = _refresh_autotests(submission)
    if not result.get('available'):
        # Тесты не смогли запуститься — оставляем решение на ручную проверку учителем.
        return 'Код отправлен! Преподаватель проверит ваше решение и выставит балл.'

    passed, total = result['passed'], result['total']
    attempt.score = autotest_score(passed, total)
    attempt.auto_graded = True
    attempt.tests_passed, attempt.tests_total = passed, total
    attempt.graded_at = timezone.now()
    attempt.save()

    final_score = submission.recalc_final_score()
    from . import quarters as _quarters
    _quarters.invalidate()
    submission.teacher_comment = ''
    submission.status = 'DONE'
    submission.save()
    return (f'Код проверен автоматически: пройдено тестов {passed} из {total} — '
            f'{attempt.score} баллов. Итоговая оценка по задаче (лучшая из попыток): {final_score}/10.')


def _safe_back_url(request):
    """Достаём ?back=... из запроса и проверяем, что это безопасная локальная ссылка,
    чтобы кнопка 'Назад' вела туда, откуда пользователь пришёл (каталог, курс)."""
    raw_back = request.GET.get('back') or request.POST.get('back')
    if raw_back and url_has_allowed_host_and_scheme(
        raw_back, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return raw_back
    return None


def _restore_filters(request, key):
    """Запоминаем фильтры списка (класс, уровень, тег…) в сессии. Если страницу открыли без
    параметров (после сохранения ученика, по кнопке «Назад», из меню) — возвращаем последние
    выбранные фильтры. Ссылка «Все» передаёт ?all=1, чтобы явно сбросить фильтр."""
    skey = f'filters:{key}'
    if request.method != 'GET' or not request.user.is_authenticated:      # гостям сессию не заводим
        return None
    if request.GET:
        params = request.GET.copy()
        for junk in ('back',):
            params.pop(junk, None)
        request.session[skey] = params.urlencode()
        return None
    saved = request.session.get(skey)
    if saved:
        return redirect(f'{request.path}?{saved}')
    return None


def _get_content_lang(request):
    """Текущий выбранный язык условий задач ('ru' или 'kk'), из сессии пользователя."""
    lang = request.session.get('content_lang', 'ru')
    return lang if lang in ('ru', 'kk') else 'ru'


def _apply_task_language(tasks, lang):
    """Проставляет task.display_title/description/input_example/output_example
    с учётом выбранного языка — если казахского перевода нет, используем русский."""
    for task in tasks:
        task.display_title = task.get_display_title(lang)
        task.display_description = task.get_display_description(lang)
        # В старых примерах перенос строки записан текстом "\\n" — показываем как настоящий перенос.
        task.display_input_example = task.get_display_input_example(lang).replace('\\n', '\n')
        task.display_output_example = task.get_display_output_example(lang).replace('\\n', '\n')
        kk = lang == 'kk'
        task.display_examples = [
            {'input': ex.get('input', ''), 'output': ex.get('output', ''),
             'note': (ex.get('note_kk') if kk and ex.get('note_kk') else ex.get('note', ''))}
            for ex in (getattr(task, 'examples', None) or [])]
        task.examples_have_notes = any(ex['note'] for ex in task.display_examples)
        notes = (task.group_notes_kk if kk and getattr(task, 'group_notes_kk', None) else getattr(task, 'group_notes', None)) or []
        task.display_groups = [{'n': i, 'points': p, 'note': notes[i - 1] if i - 1 < len(notes) else ''}
                               for i, p in enumerate(getattr(task, 'test_groups', None) or [], 1)]
    return tasks


def set_content_lang(request, lang):
    """Переключатель языка условий задач (RU/KZ) в шапке сайта — сохраняем в сессии
    и возвращаем пользователя туда, откуда он переключил язык."""
    if lang in ('ru', 'kk'):
        request.session['content_lang'] = lang
    back_url = _safe_back_url(request)
    return redirect(back_url or 'all_tasks')


@guest_ok
def all_tasks_view(request):
    """Главная страница: каталог всех задач в виде таблицы.
    Ученику показываем его статус по каждой задаче; преподавателю — тот же каталог
    в режиме просмотра (без статусов решения, которых у него просто нет)."""
    restored = _restore_filters(request, 'all_tasks')
    if restored:
        return restored
    student = me(request)
    lang = _get_content_lang(request)

    level_filter = request.GET.get('level', '')
    tasks = Task.objects.prefetch_related('tags').filter(hidden=False)   # олимпиадные — только на олимпиаде
    if request.user.is_staff:               # учитель видит и банк СОР/СОЧ (ученикам он закрыт)
        tasks = Task.objects.prefetch_related('tags').filter(Q(hidden=False) | Q(exam_only=True))
    if level_filter in ['A', 'B', 'C']:
        tasks = tasks.filter(level=level_filter)

    # Фильтр по тегу — доступен и ученикам, и преподавателям (общий каталог задач).
    tag_id_raw = request.GET.get('tag', '')
    selected_tag_id = None
    if tag_id_raw:
        try:
            selected_tag_id = int(tag_id_raw)
        except (TypeError, ValueError):
            selected_tag_id = None
    if selected_tag_id:
        tasks = tasks.filter(tags__id=selected_tag_id)

    tasks = list(_tasks_by_level_and_solved(tasks))
    _apply_task_language(tasks, lang)

    status_filter = request.GET.get('status', '')
    if status_filter not in ('done', 'unsolved', 'progress') or student is None:
        status_filter = ''

    if student is not None:
        # Привязываем существующие решения ученика к задачам
        user_submissions = {
            sub.task_id: sub
            for sub in Submission.objects.filter(student=student)
        }
        for task in tasks:
            task.user_sub = user_submissions.get(task.id)
        if status_filter:
            def _keep(task):
                sub = task.user_sub
                done = bool(sub and sub.status == 'DONE' and sub.score == 10)  # решено = ровно 10/10
                if status_filter == 'done':
                    return done
                if status_filter == 'unsolved':
                    return not done
                return bool(sub) and not done  # progress: начата, но не 10/10 (в т.ч. 0/10, 9/10)
            tasks = [t for t in tasks if _keep(t)]
    else:
        for task in tasks:
            task.user_sub = None

    def _url(level=None, tag=None, status=None):
        params = {}
        if (level if level is not None else level_filter) in ('A', 'B', 'C'):
            params['level'] = level if level is not None else level_filter
        tag_value = tag if tag is not None else selected_tag_id
        if tag_value:
            params['tag'] = tag_value
        status_value = status if status is not None else status_filter
        if status_value:
            params['status'] = status_value
        base = reverse('all_tasks')
        return f'{base}?{urlencode(params)}' if params else f'{base}?all=1'

    all_tags = list(Tag.for_exams() if request.user.is_staff else Tag.visible())
    context = {
        'tasks': tasks,
        'current_level': level_filter,
        'current_tag': selected_tag_id,
        'current_status': status_filter,
        'all_tags': all_tags,
        'readonly': student is None,
        'level_urls': {(k or 'all'): _url(level=k) for k in ('', 'A', 'B', 'C')},
        'status_urls': {(k or 'all'): _url(status=k) for k in ('', 'done', 'unsolved', 'progress')},
        'all_tags_url': _url(tag=0),
        'tag_urls': [(tag, _url(tag=tag.id)) for tag in all_tags],
    }
    return render(request, 'all_tasks.html', context)


def _input_kind(task):
    """'lines' — ввод на нескольких строках, 'one_line' — несколько значений в одной строке,
    '' — не определить (одно значение или пример пуст)."""
    raw = (task.input_example or '').replace('\\n', '\n').strip()
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if len(lines) > 1:
        return 'lines'
    if len(lines) == 1 and len(lines[0].split()) > 1:
        return 'one_line'
    return ''


def _open_input_help(failed):
    err = (failed or {}).get('error') or ''
    return err.startswith(('ValueError', 'EOFError'))


def _first_failed(results, task):
    """Первый упавший тест (dict с полем number) или None. Для старых отправок без
    сохранённого ввода берём ввод из тест-кейса задачи."""
    for i, r in enumerate(results or [], 1):
        if not r.get('ok'):
            failed = dict(r, number=i)
            if 'input' not in failed:
                cases = task.test_cases or []
                if i <= len(cases):
                    failed['input'] = str(cases[i - 1].get('input', ''))
            return failed
    return None


def _task_neighbours(request, task, student, back_url):
    """Предыдущая и следующая задача в том списке, откуда ученик пришёл: курс, челлендж или каталог
    с выбранными фильтрами. Возвращает {'prev', 'next', 'pos', 'total'} или None, если задачи в списке нет."""
    from urllib.parse import parse_qs, urlparse
    path, query = '', {}
    if back_url:
        u = urlparse(back_url)
        path, query = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
    elif request.user.is_authenticated:
        query = {k: v[0] for k, v in parse_qs(request.session.get('filters:all_tasks', '')).items()}
    fields = ('id', 'title', 'title_kk')
    m = re.fullmatch(r'/courses/(\d+)/', path)
    course = Course.objects.filter(id=m[1]).first() if m else None
    if course is not None and _course_open_for(request.user, course):
        qs = lambda rel: _tasks_by_level_and_solved(rel.filter(hidden=False)).only(*fields)
        rows = []
        for topic in course.topics.defer('theory_html').prefetch_related(Prefetch('subtopics', queryset=Subtopic.objects.defer('theory_html'))):
            subs = list(topic.subtopics.all())
            for holder in (subs or [topic]):
                rows += list(qs(holder.tasks))
        rows = list({t.id: t for t in rows}.values())
        query = {}
    else:
        from .banners import CHALLENGES
        m = re.fullmatch(r'/challenge/([\w-]+)/', path)
        if m and m[1] in CHALLENGES:
            rows, query = Task.objects.filter(tags__name=CHALLENGES[m[1]]['tag']).order_by('level', 'id'), {}
        else:
            rows = Task.objects.filter(hidden=False)
            if request.user.is_staff:
                rows = Task.objects.filter(Q(hidden=False) | Q(exam_only=True))
            if query.get('level') in ('A', 'B', 'C'):
                rows = rows.filter(level=query['level'])
            if re.fullmatch(r'[0-9]{1,9}', query.get('tag') or ''):
                rows = rows.filter(tags__id=int(query['tag']))
            rows = _tasks_by_level_and_solved(rows)
        rows = list(rows.only(*fields))
    ids = [t.id for t in rows]
    if task.id not in ids:
        return None
    pos, skip = ids.index(task.id), set()
    if student is not None and query.get('status') in ('unsolved', 'progress', 'done'):   # фильтр «Не решённые» и т. п.
        solved = set(Submission.objects.filter(student=student, status='DONE', score=10).values_list('task_id', flat=True))
        begun = set(Submission.objects.filter(student=student).values_list('task_id', flat=True))
        keep = {'unsolved': set(ids) - solved, 'progress': begun - solved, 'done': solved}[query['status']]
        skip = set(ids) - keep
    pick = lambda seq: next((t for t in seq if t.id not in skip), None)
    out = {'prev': pick(reversed(rows[:pos])), 'next': pick(rows[pos + 1:]), 'pos': pos + 1, 'total': len(rows)}
    _apply_task_language([t for t in (out['prev'], out['next']) if t], _get_content_lang(request))
    return out


@guest_ok
def task_detail(request, task_id):
    """Детальная страница задачи и ручная отправка на проверку преподавателю.
    Преподаватель тоже может открыть любую задачу — но только для просмотра,
    без формы отправки решения (у него нет своих посылок)."""
    from .aihint_views import state as aihint_state
    task = get_object_or_404(Task, id=task_id)
    student = me(request)
    if task.hidden and student is not None:
        from . import advent
        if advent.day_of(task) is not None:
            if not advent.task_allowed(task):
                messages.info(request, 'Это окошко адвент-календаря ещё не открылось.')
                return redirect('advent')
        else:
            messages.info(request, 'Эта задача доступна только на олимпиаде.')
            return redirect('all_tasks')
    if task.hidden and not request.user.is_authenticated:      # гость: банк СОР, олимпиады и адвент закрыты
        raise Http404
    back_url = _safe_back_url(request)
    lang = _get_content_lang(request)
    _apply_task_language([task], lang)

    if student is None:
        # Преподаватель/админ — только просмотр условия задачи
        teacher_code, teacher_result, teacher_failed = '', None, None
        if request.method == 'POST':
            # Преподаватель решает задачу «для себя»: прогон тестов без сохранения
            # (нет ни посылки, ни баллов, ни значков, ни места в лидерборде).
            teacher_code = request.POST.get('code', '')
            run = run_autotests(task, teacher_code) if teacher_code.strip() else {'available': False, 'empty': True}
            if run.get('empty'):
                messages.info(request, 'Вставьте код решения — поле пустое.')
            elif run.get('available'):
                from types import SimpleNamespace
                teacher_result = SimpleNamespace(
                    autotest_checked_at=timezone.now(), autotest_total=run['total'],
                    autotest_passed=run['passed'], autotest_results=run['results'])
                teacher_failed = _first_failed(run['results'], task)
            else:
                messages.info(request, 'У этой задачи нет автотестов, проверить код нечем.')
        context = {
            'task': task,
            'submission': None,
            'cooldown_minutes': None,
            'back_url': back_url or reverse('all_tasks'),
            'readonly': True,
            'nav': _task_neighbours(request, task, None, back_url), 'nav_back': back_url or '',
            'teacher_code': teacher_code,
            'teacher_result': teacher_result,
            'teacher_failed': teacher_failed,
            'input_kind': _input_kind(task),
            'open_help': _open_input_help(teacher_failed),
        }
        return render(request, 'task_detail.html', context)

    task_url = reverse('task_detail', args=[task.id])
    task_url_with_back = f'{task_url}?back={quote(back_url, safe="")}' if back_url else task_url

    submission = Submission.objects.filter(student=student, task=task).first()

    # Если задача еще не взята в работу
    if not submission:
        submission = Submission.objects.create(student=student, task=task, status='IN_PROGRESS')

    cooldown = _cooldown_remaining(submission)

    # ОБРАБОТКА ОТПРАВКИ КОДА — не чаще одного раза в минуту (SUBMISSION_COOLDOWN)
    if request.method == 'POST':
        if cooldown:
            messages.warning(request, f'Эту задачу можно отправлять раз в минуту. Попробуйте снова через {int(cooldown.total_seconds()) + 1} сек.')
            return redirect(task_url_with_back)

        code = request.POST.get('code', '')
        if not code.strip():
            messages.warning(request, 'Вставьте код решения — поле пустое.')
            return redirect(task_url_with_back)
        submission.code = code
        submission.status = 'TESTING'  # Отправляем на проверку преподавателю
        submission.last_submitted_at = timezone.now()
        submission.draft_code, submission.draft_at = None, None  # отправлено — черновик больше не нужен
        submission.save()
        messages.success(request, _submit_attempt(
            submission, _count_param(request, 'key_count'), _count_param(request, 'pointer_count')))
        from . import banners as banner_module
        from . import coins as coin_module
        got = coin_module.sync(student)
        if got:
            messages.success(request, f'+{got} {"тиын" if _get_content_lang(request) == "kk" else "монет"}', extra_tags='coin')
        if banner_module.sync(student):
            messages.success(request, 'Тәуелсіз Қазақстанның тарихын білесіз! Сізге «Қазақстан туы» баннері берілді 🇰🇿'
                             if _get_content_lang(request) == 'kk' else
                             'Вы знаете историю Казахстана! Вам вручён баннер «Флаг Казахстана» под вашим именем 🇰🇿')
        return redirect(task_url_with_back)

    first_failed = _first_failed(submission.autotest_results, task)

    context = {
        'task': task,
        'submission': submission,
        'first_failed': first_failed,
        'ai_hint': aihint_state(student, task, submission.code, _get_content_lang(request)) if (submission and first_failed and not getattr(request, 'active_exam_attempt', None)) else None,
        'input_kind': _input_kind(task),
        'open_help': _open_input_help(first_failed),
        'attempts': submission.attempts.all(),
        'has_comment': submission.attempts.exclude(teacher_comment='').exclude(teacher_comment=None).exists(),
        'cooldown_minutes': _minutes_left(cooldown) if cooldown else None,
        'cooldown_seconds': int(cooldown.total_seconds()) + 1 if cooldown else 0,
        'back_url': back_url or reverse('all_tasks'),
        'readonly': False,
        'nav': _task_neighbours(request, task, student, back_url), 'nav_back': back_url or '',
        # в редакторе — последний набранный код: черновик, если он новее отправленного
        'editor_code': submission.draft_code if (
            submission.draft_code is not None and submission.draft_at and
            (not submission.last_submitted_at or submission.draft_at > submission.last_submitted_at)
        ) else (submission.code or ''),
    }
    return render(request, 'task_detail.html', context)


@login_required
def task_draft(request, task_id):
    """Автосохранение черновика кода (POST code=...). Вызывается редактором, пока ученик пишет,
    и при закрытии/уходе со страницы — чтобы набранный код не терялся."""
    from django.http import HttpResponseNotAllowed, JsonResponse
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    student = Student.objects.filter(user=request.user).first()
    if student is None:
        return JsonResponse({'ok': False}, status=403)
    code = request.POST.get('code', '')[:100000]
    sub = Submission.objects.filter(student=student, task_id=task_id).first()
    if sub is None:
        task = get_object_or_404(Task, id=task_id, hidden=False)
        sub = Submission.objects.create(student=student, task=task, status='IN_PROGRESS')
    if sub.draft_code != code:
        Submission.objects.filter(pk=sub.pk).update(draft_code=code, draft_at=timezone.now())
    return JsonResponse({'ok': True})


@login_required
def profile_view(request):
    """Профиль ученика: общий балл (как в лидерборде — коэффициент сложности * оценка за
    КАЖДУЮ проверенную задачу) и количество РЕШЁННЫХ задач — тех, где оценка 10/10
    (а не любых проверенных). Средний балл здесь не показывается."""
    student = get_object_or_404(Student, user=request.user)

    # Вся история проверенных задач (для списка "История решений" — с любой оценкой).
    solved_submissions = Submission.objects.filter(
        student=student, is_graded=True
    ).select_related('task').order_by('-updated_at')

    # "Решено" — только задачи, где оценка максимальная (10/10).
    solved_count = solved_submissions.filter(score=10).count()
    total_score = sum(
        sub.score * LEADERBOARD_COEFFICIENT_BY_LEVEL.get(sub.task.level, 0)
        for sub in solved_submissions
    )
    # Название задачи на выбранном языке (иначе в «Истории решений» строка без названия)

    from . import badges as badge_module
    groups, new_badges = badge_module.profile_badges(student, _get_content_lang(request))
    badge_groups = [
        ('Значки за задачи', {'items': groups['tasks'], 'earned_count': sum(1 for b in groups['tasks'] if b['earned'])}, '🏅'),
        ('Значки за СОР/СОЧ', {'items': groups['exam'], 'earned_count': sum(1 for b in groups['exam'] if b['earned'])}, '⭐'),
    ]
    badge_module.mark_seen(student)

    from . import avatars as avatar_module
    from django.templatetags.static import static
    lang = _get_content_lang(request)
    avatar_options = [{'key': '', 'img': '', 'title': 'Әдепкі' if lang == 'kk' else 'По умолчанию',
                       'on': not student.avatar}]
    for a in avatar_module.available_for(student):
        avatar_options.append({'key': a['key'], 'img': avatar_module.img_url(a), 'title': a['kk'] if lang == 'kk' else a['ru'],
                               'on': student.avatar == a['key']})
    if avatar_module.has_own(student) and avatar_module.custom_key(student):
        ck = avatar_module.custom_key(student)
        avatar_options.append({'key': ck, 'img': avatar_module.custom_url(ck), 'title': 'Өз аватарың' if lang == 'kk' else 'Свой аватар',
                               'on': student.avatar == ck})

    from . import banners as banner_module
    from . import coins as coin_module
    banner_module.sync(student)
    coin_module.sync(student)
    owned_banners = banner_module.owned(student)
    banner_options = [{'key': '', 'title': 'Жоқ' if lang == 'kk' else 'Без баннера', 'on': not student.name_banner, 'owned': True}]
    for key in owned_banners:
        b = banner_module.catalog()[key]
        banner_options.append({'key': key, 'title': b['kk'] if lang == 'kk' else b['ru'], 'owned': True,
                               'on': student.name_banner == key})

    context = {
        'banner_options': banner_options,
        'republic_progress': min(banner_module.holiday_progress(student), banner_module.REPUBLIC_NEED),
        'republic_need': banner_module.REPUBLIC_NEED,
        'avatar_options': avatar_options,
        'student': student,
        'solved_submissions': solved_submissions,
        'solved_count': solved_count,
        'total_score': total_score,
        'groups': badge_groups,
        'new_badges': new_badges,
    }
    return render(request, 'profile.html', context)


@login_required
@require_POST
def profile_password(request):
    """Ученик сам меняет пароль: нужен старый пароль; логин менять нельзя (его меняет только учитель)."""
    from django.contrib.auth import update_session_auth_hash
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError
    student = get_object_or_404(Student, user=request.user)
    fail_key = f'pwchange_fail:{request.user.id}'
    old = request.POST.get('old_password') or ''
    new1, new2 = request.POST.get('new_password1') or '', request.POST.get('new_password2') or ''
    if cache.get(fail_key, 0) >= 5:
        messages.error(request, 'Слишком много неверных попыток. Попробуйте через 10 минут.')
    elif not request.user.check_password(old):
        cache.set(fail_key, cache.get(fail_key, 0) + 1, 600)
        messages.error(request, 'Текущий пароль введён неверно.')
    elif new1 != new2:
        messages.error(request, 'Новые пароли не совпадают.')
    elif new1 == old:
        messages.error(request, 'Новый пароль должен отличаться от старого.')
    else:
        try:
            validate_password(new1, request.user)
        except ValidationError as e:
            ru = {'password_too_short': 'Пароль слишком короткий — нужно не меньше 8 символов.',
                  'password_too_common': 'Этот пароль слишком простой и популярный — придумайте другой.',
                  'password_entirely_numeric': 'Пароль не может состоять только из цифр — добавьте буквы.',
                  'password_too_similar': 'Пароль слишком похож на ваш логин или имя.'}
            messages.error(request, ' '.join(ru.get(x.code, x.messages[0]) for x in e.error_list))
        else:
            request.user.set_password(new1)
            request.user.save(update_fields=['password'])
            update_session_auth_hash(request, request.user)      # остаться в системе на этом устройстве
            cache.delete(fail_key)
            messages.success(request, 'Пароль изменён. Запомните его — логин остаётся прежним: ' + request.user.username)
    return redirect(reverse('profile') + '#password')


@login_required
def profile_avatar(request):
    """Ученик выбирает аватар (пусто — аватар по умолчанию 🎓)."""
    from . import avatars as avatar_module
    student = get_object_or_404(Student, user=request.user)
    if request.method == 'POST':
        key = request.POST.get('avatar', '')
        allowed = {a['key'] for a in avatar_module.available_for(student)}
        if avatar_module.has_own(student) and avatar_module.custom_key(student):
            allowed.add(avatar_module.custom_key(student))
        if key == '' or key in allowed:
            student.avatar = key
            student.save(update_fields=['avatar'])
    return redirect('shop' if request.POST.get('next') == 'shop' else 'profile')


@login_required
def profile_banner(request):
    """Ученик ставит под имя один из полученных баннеров (или убирает баннер)."""
    from . import banners as banner_module
    student = get_object_or_404(Student, user=request.user)
    if request.method == 'POST':
        key = request.POST.get('banner', '')
        if key == '' or key in banner_module.owned(student):
            student.name_banner = key
            student.save(update_fields=['name_banner'])
    return redirect('shop' if request.POST.get('next') == 'shop' else 'profile')


@guest_ok
def shop(request):
    """Магазин: баннеры под именем (3 бесплатных, подарок, 7 за монеты), аватары, история монет."""
    from django.templatetags.static import static
    from . import quarters
    from . import avatars as avatar_module
    from . import banners as banner_module
    from . import coins as coin_module
    from .models import CoinTransaction
    student = me(request)
    lang = _get_content_lang(request)
    if student is not None:
        banner_module.sync(student)
        coin_module.sync(student)
    mine = banner_module.owned(student) if student else banner_module.FREE
    bal = coin_module.balance(student)
    banners = []
    for key, b in banner_module.catalog().items():
        if b['hidden'] and key not in mine:
            continue
        banners.append({'key': key, 'kind': b['kind'], 'price': b.get('price', 0), 'title': b['kk'] if lang == 'kk' else b['ru'],
                        'custom_style': banner_module.custom_style(student.custom_banner if student else {}) if key == 'custom' else '',
                        'custom': banner_module.clean_custom(student.custom_banner if student else {}) if key == 'custom' else None,
                        'owned': key in mine, 'on': bool(student and student.name_banner == key),
                        'short': max(b.get('price', 0) - bal, 0), 'challenge': b.get('challenge', ''),
                        'progress': min(banner_module.progress(student, b['tag']), b['need']) if b.get('challenge') else 0,
                        'need': b.get('need', 0)})
    avatar_list = [{'key': '', 'img': '', 'kind': 'free', 'owned': True, 'title': 'Әдепкі' if lang == 'kk' else 'По умолчанию',
                    'on': bool(student and not student.avatar)}]
    my_avatars = avatar_module.owned(student) if student else set()
    for a in avatar_module.catalog():
        if a['hidden'] and a['key'] not in my_avatars:
            continue
        if a.get('challenge') and a['key'] not in my_avatars and student and banner_module.picked(student, a['challenge']):
            continue                     # аватар челленджа уже выбран — остальных персонажей не показываем
        avatar_list.append({'key': a['key'], 'img': avatar_module.img_url(a), 'kind': a['kind'],
                            'price': a.get('price', 0), 'owned': a['kind'] == 'free' or a['key'] in my_avatars,
                            'short': max(a.get('price', 0) - bal, 0),
                            'title': a['kk'] if lang == 'kk' else a['ru'], 'on': bool(student and student.avatar == a['key']),
                            'challenge': a.get('challenge', '')})
    own_ck = avatar_module.custom_key(student) if student else ''
    own = {'price': avatar_module.own_price(), 'owned': avatar_module.has_own(student), 'short': max(avatar_module.own_price() - bal, 0),
           'img': avatar_module.custom_url(own_ck) or '', 'key': own_ck, 'on': bool(student and own_ck and student.avatar == own_ck),
           'title': avatar_module.OWN_TITLE['kk' if lang == 'kk' else 'ru']}
    history = list(CoinTransaction.objects.filter(student=student)[:15]) if student else []
    from . import home, walls
    wall_rows = walls.shop_rows(student, bal, lang) if student and home.enabled(request.user) else []
    return render(request, 'shop.html', {'own_avatar': own, 'walls': wall_rows, 'walls_free': not walls.on_sale(),
        'student': student, 'balance': bal, 'banners': banners, 'avatars': avatar_list, 'history': history,
        'rules': coin_module, 'awards': quarters.AWARD_COINS, 'award_rest': quarters.AWARD_COINS_REST, 'award_tail': quarters.AWARD_COINS_TAIL, 'republic_progress': min(banner_module.holiday_progress(student), banner_module.REPUBLIC_NEED),
        'republic_need': banner_module.REPUBLIC_NEED,
    })


@login_required
def shop_buy(request):
    """Покупка баннера за монеты; купленный баннер сразу ставится под имя."""
    from . import banners as banner_module
    from . import coins as coin_module
    student = get_object_or_404(Student, user=request.user)
    kk = _get_content_lang(request) == 'kk'
    if request.method == 'POST' and request.POST.get('avatar'):
        from . import avatars as avatar_module
        key = request.POST.get('avatar', '')
        if key == avatar_module.OWN:
            if avatar_module.has_own(student):
                return redirect('avatar_upload')
            if coin_module.spend(student, 'buy:avatar:own', avatar_module.own_price(), 'Свой аватар'):
                avatar_module.give(student, avatar_module.OWN)
                messages.success(request, 'Енді өз суретіңді жүкте!' if kk else 'Куплено! Теперь загрузите своё фото.')
                return redirect('avatar_upload')
            messages.warning(request, 'Тиын жетпейді.' if kk else 'Не хватает монет.')
            return redirect('shop')
        item = avatar_module.by_key().get(key)
        if item is None or item['kind'] != 'paid' or (item['hidden'] and key not in avatar_module.owned(student)):
            messages.error(request, 'Бұл аватарды сатып алуға болмайды.' if kk else 'Этот аватар нельзя купить.')
        elif key in avatar_module.owned(student):
            messages.info(request, 'Бұл аватар сізде бар.' if kk else 'Этот аватар у вас уже есть.')
        elif coin_module.spend(student, f'buy:avatar:{key}', item['price'], f'Аватар «{item["ru"]}»'):
            avatar_module.give(student, key)
            student.avatar = key
            student.save(update_fields=['avatar'])
            messages.success(request, f'«{item["kk"]}» аватары сатып алынды!' if kk else f'Аватар «{item["ru"]}» куплен и уже стоит в профиле!')
        else:
            messages.warning(request, 'Тиын жетпейді.' if kk else 'Не хватает монет.')
        return redirect('shop')
    if request.method == 'POST':
        key = request.POST.get('banner', '')
        item = banner_module.catalog().get(key)
        if item is None or item['kind'] != 'paid' or (item['hidden'] and key not in banner_module.owned(student)):
            messages.error(request, 'Бұл баннерді сатып алуға болмайды.' if kk else 'Этот баннер нельзя купить.')
        elif key in banner_module.owned(student):
            messages.info(request, 'Бұл баннер сізде бар.' if kk else 'Этот баннер у вас уже есть.')
        elif coin_module.spend(student, f'buy:banner:{key}', item['price'], item['ru']):
            banner_module.give(student, key)
            student.name_banner = key
            student.save(update_fields=['name_banner'])
            if key == 'custom':
                student.custom_banner = banner_module.clean_custom(student.custom_banner)
                student.save(update_fields=['custom_banner'])
                messages.success(request, 'Өз баннеріңізді жасаңыз!' if kk else 'Теперь настройте свой баннер!')
                return redirect('shop_custom')
            messages.success(request, (f'«{item["kk"]}» баннері сатып алынды!' if kk else f'Баннер «{item["ru"]}» куплен и стоит под вашим именем!'))
        else:
            messages.warning(request, 'Тиын жетпейді.' if kk else 'Не хватает монет.')
    return redirect('shop')


@login_required
def shop_custom(request):
    """Редактор «своего баннера»: два цвета фона, цвет текста, значок и эффект."""
    from . import banners as banner_module
    student = get_object_or_404(Student, user=request.user)
    if 'custom' not in banner_module.owned(student):
        return redirect('shop')
    if request.method == 'POST':
        student.custom_banner = banner_module.clean_custom({
            'c1': request.POST.get('c1'), 'c2': request.POST.get('c2'), 'fg': request.POST.get('fg'),
            'icon': request.POST.get('icon', ''), 'fx': request.POST.get('fx')})
        student.name_banner = 'custom'
        student.save(update_fields=['custom_banner', 'name_banner'])
        messages.success(request, 'Баннер сақталды!' if _get_content_lang(request) == 'kk' else 'Баннер сохранён!')
        return redirect('shop')
    return render(request, 'shop_custom.html', {
        'student': student, 'c': banner_module.clean_custom(student.custom_banner),
        'icons': banner_module.CUSTOM_ICONS, 'fxs': banner_module.CUSTOM_FX,
    })


@login_required
def hall_of_fame(request):
    """Зал славы: зафиксированные топ-10 учеников и рейтинг классов каждой параллели по четвертям,
    плюс текущие итоги учебного года."""
    from . import quarters
    from .models import HallEntry
    quarters.freeze_due()
    student = Student.objects.filter(user=request.user).first()
    frozen = set(HallEntry.objects.filter(year=quarters.YEAR).values_list('quarter', flat=True))
    tabs = [{'key': str(q['n']), 'n': q['n'], 'label': q['label'], 'ready': q['n'] in frozen} for q in quarters.QUARTERS]
    tabs.append({'key': 'year', 'n': 0, 'label': quarters.YEAR_WINDOW['label'], 'ready': True})
    sel = request.GET.get('q', '')
    if sel not in [t['key'] for t in tabs if t['ready']]:
        ready = [t['key'] for t in tabs if t['ready'] and t['key'] != 'year']
        sel = ready[-1] if ready else 'year'
    all_classes = sorted({c for c in Student.objects.values_list('school_class', flat=True) if c})
    if student is not None:
        # ученик видит только свою параллель
        grades = [quarters.grade_of(student.school_class)]
    else:
        managed = _managed_classes(request.user)      # учитель — параллели своих классов, админ — все
        source = all_classes if managed is None else managed
        grades = sorted({quarters.grade_of(c) for c in source}, key=lambda g: (len(g), g))
    grade = request.GET.get('g') or (grades[0] if grades else '')
    if grade not in grades:
        grade = grades[0] if grades else ''
    if sel == 'year':
        studs = [s for s in Student.objects.all() if quarters.grade_of(s.school_class) == grade]
        top = quarters.student_ranking(studs, None, quarters.YEAR_WINDOW['end'], quarter_n=0)[:quarters.TOP]
        rows = [{'place': i, 'st': s, 'name': s.full_name, 'school_class': s.school_class,
                 'score': s.calc_total_score, 'solved': s.calc_solved_count} for i, s in enumerate(top, 1)]
        cls_rows = [{'place': i, 'name': r['school_class'], 'score': r['total'], 'solved': r['student_count']}
                    for i, r in enumerate(quarters.class_rows([c for c in all_classes if quarters.grade_of(c) == grade],
                                                              None, quarters.YEAR_WINDOW['end']), 1)]
        frozen_q = None
    else:
        qs = HallEntry.objects.filter(year=quarters.YEAR, quarter=int(sel), grade=grade).select_related('student')
        rows = [{'place': e.place, 'st': e.student, 'name': e.name, 'school_class': e.school_class, 'score': e.score,
                 'solved': e.solved} for e in qs if e.kind == 'student']
        cls_rows = [{'place': e.place, 'name': e.name, 'score': e.score, 'solved': e.solved} for e in qs if e.kind == 'class'][:quarters.TOP]
        frozen_q = quarters.BY_N[int(sel)]
    from .badge_art import solved_counts
    counts = solved_counts([r['st'].id for r in rows if r['st']])
    for r in rows:
        r['all_solved'] = counts.get(r['st'].id, 0) if r['st'] else 0
    return render(request, 'hall_of_fame.html', {
        'can_disqualify': request.user.is_staff and frozen_q is not None,
        'tabs': tabs, 'sel': sel, 'grades': grades, 'grade': grade, 'podium': rows[:3], 'rest': rows[3:],
        'class_rows': cls_rows, 'frozen_q': frozen_q, 'awards': quarters.award_table(frozen_q and frozen_q['n'])[0],
        'award_rest': quarters.award_table(frozen_q and frozen_q['n'])[1], 'award_tail': quarters.award_table(frozen_q and frozen_q['n'])[2],
    })


@login_required
def republic_day(request):
    """Страница подарка ко Дню Республики: 5 задач по истории Казахстана → баннер «Флаг»."""
    from . import banners as banner_module
    student = Student.objects.filter(user=request.user).first()
    lang = _get_content_lang(request)
    tasks = list(Task.objects.filter(tags__name=banner_module.REPUBLIC_TAG).order_by('level', 'id'))
    _apply_task_language(tasks, lang)
    new = banner_module.sync(student) if student else []
    if student is not None:
        best = {s.task_id: s for s in Submission.objects.filter(student=student, task__in=tasks)}
        for t in tasks:
            t.user_sub = best.get(t.id)
    done = banner_module.holiday_progress(student) if student else 0
    need = banner_module.REPUBLIC_NEED
    return render(request, 'republic_day.html', {
        'tasks': tasks, 'student': student, 'done': min(done, need), 'need': need,
        'percent': int(100 * min(done, need) / need), 'has_banner': bool(student and 'kz_flag' in banner_module.owned(student)),
        'just_got': bool(new),
    })


@login_required
def challenge(request, key):
    """Челлендж (например, GTA VI): решил нужное число задач темы на 10/10 — баннер и аватар."""
    from . import avatars as avatar_module
    from . import banners as banner_module
    ch = banner_module.CHALLENGES.get(key)
    if ch is None or (not ch.get('live', True) and not request.user.is_staff):
        raise Http404
    student = Student.objects.filter(user=request.user).first()
    lang = _get_content_lang(request)
    tasks = list(Task.objects.filter(tags__name=ch['tag']).order_by('level', 'id'))
    if ch.get('milestones'):
        return _challenge_gifts(request, key, ch, student, lang, tasks)
    if ch.get('case'):
        return _challenge_case(request, key, ch, student, lang, tasks)
    _apply_task_language(tasks, lang)
    new = banner_module.sync(student) if student else []
    if student is not None:
        best = {s.task_id: s for s in Submission.objects.filter(student=student, task__in=tasks)}
        for t in tasks:
            t.user_sub = best.get(t.id)
    done = min(banner_module.progress(student, ch['tag']), ch['need']) if student else 0
    chosen = banner_module.picked(student, key) if student else None
    picks = [{'key': k, 'img': avatar_module.img_url(avatar_module.BY_KEY[k]), 'on': k == chosen}
             for k in ch['pick'] if k in avatar_module.BY_KEY]
    return render(request, f'challenge_{key}.html', {
        'tasks': tasks, 'student': student, 'done': done, 'need': ch['need'], 'total': len(tasks),
        'percent': int(100 * done / ch['need']), 'just_got': bool(new),
        'has_prize': bool(student and ch['banner'] in banner_module.owned(student)),
        'banner_key': ch['banner'], 'picks': picks, 'chosen': chosen, 'key': key,
        'can_pick': bool(student and not chosen and (ch['banner'] in banner_module.owned(student)
                                                     or (done >= ch['need'] and banner_module.is_open(ch)))),
        'is_open': banner_module.is_open(ch),
        'ends_iso': banner_module.ends_at(ch).isoformat() if banner_module.ends_at(ch) else '',
    })


def _challenge_case(request, key, ch, student, lang, tasks):
    """Челлендж с кейсом (Тәуелсіздік 35): задачи, прогресс, кейс и выбор аватара при джекпоте."""
    from . import avatars as avatar_module
    from . import banners as banner_module
    from . import cases
    from .models import LootCase
    _apply_task_language(tasks, lang)
    new = banner_module.sync(student) if student else []
    if student is not None:
        best = {}
        for s in Submission.objects.filter(student=student, task__in=tasks):
            if s.task_id not in best or (s.is_graded and s.score == 10):
                best[s.task_id] = s
        for t in tasks:
            t.user_sub = best.get(t.id)
    done = min(banner_module.progress(student, ch['tag']), ch['need']) if student else 0
    case = LootCase.objects.filter(student=student, key=key).first() if student else None
    kk = lang == 'kk'
    prize = None
    if case and case.opened_at:
        prize = {'rarity': case.rarity, 'label': cases.LABELS.get(case.rarity, ('', ''))[1 if kk else 0],
                 'kind': case.prize_kind, 'amount': case.amount, 'key': case.prize_key}
        if case.prize_kind == 'banner':
            b = banner_module.catalog().get(case.prize_key, {})
            prize['name'] = b.get('kk' if kk else 'ru', case.prize_key)
        elif case.prize_kind == 'avatar':
            a = avatar_module.BY_KEY.get(case.prize_key, {})
            prize['name'], prize['img'] = a.get('kk' if kk else 'ru', ''), avatar_module.img_url(a) if a else ''
    jackpot = [{'key': k, 'img': avatar_module.img_url(avatar_module.BY_KEY[k]),
                'name': avatar_module.BY_KEY[k]['kk' if kk else 'ru'],
                'owned': student is not None and k in avatar_module.owned(student)}
               for k in cases.JACKPOT_AVATARS if k in avatar_module.BY_KEY]
    winners = None
    if request.user.is_staff:
        winners = list(LootCase.objects.filter(key=key).select_related('student').order_by('-opened_at', '-earned_at')[:300])
        bcat = banner_module.catalog()
        for w in winners:
            w.label = cases.LABELS.get(w.rarity, ('—', '—'))[1 if kk else 0] if w.opened_at else ''
            if w.prize_kind == 'banner':
                w.what = bcat.get(w.prize_key, {}).get('kk' if kk else 'ru', w.prize_key)
            elif w.prize_kind == 'avatar':
                w.what = avatar_module.BY_KEY.get(w.prize_key, {}).get('kk' if kk else 'ru', w.prize_key)
            elif w.prize_kind == 'pick':
                w.what = 'аватар ағай (ещё не выбран)'
            elif w.prize_kind == 'coins':
                w.what = f'{w.amount} монет'
            else:
                w.what = ''
    return render(request, f'challenge_{key}.html', {
        'tasks': tasks, 'student': student, 'done': done, 'need': ch['need'], 'total': len(tasks),
        'percent': int(100 * done / ch['need']), 'key': key, 'case': case, 'prize': prize, 'jackpot': jackpot,
        'just_got': any(x.startswith('case:') for x in new), 'is_open': banner_module.is_open(ch),
        'live': ch.get('live', True), 'winners': winners,
        'ends_iso': banner_module.ends_at(ch).isoformat() if banner_module.ends_at(ch) else '',
        'odds': cases.TABLE,
    })


def _prize_info(case, kk):
    from . import avatars as avatar_module
    from . import banners as banner_module
    from . import cases
    if not (case and case.opened_at):
        return None
    prize = {'rarity': case.rarity, 'label': cases.LABELS.get(case.rarity, ('', ''))[1 if kk else 0],
             'kind': case.prize_kind, 'amount': case.amount, 'key': case.prize_key}
    if case.prize_kind == 'banner':
        prize['name'] = banner_module.catalog().get(case.prize_key, {}).get('kk' if kk else 'ru', case.prize_key)
    elif case.prize_kind == 'avatar':
        a = avatar_module.BY_KEY.get(case.prize_key, {})
        prize['name'], prize['img'] = a.get('kk' if kk else 'ru', ''), avatar_module.img_url(a) if a else ''
    return prize


def _challenge_gifts(request, key, ch, student, lang, tasks):
    """Новогодний челлендж: 3 подарка-кейса от Аяз Ата за 5, 10 и 15 решённых задач."""
    from . import avatars as avatar_module
    from . import banners as banner_module
    from . import cases
    from .models import LootCase
    _apply_task_language(tasks, lang)
    new = banner_module.sync(student) if student else []
    if student is not None:
        best = {}
        for s in Submission.objects.filter(student=student, task__in=tasks):
            if s.task_id not in best or (s.is_graded and s.score == 10):
                best[s.task_id] = s
        for t in tasks:
            t.user_sub = best.get(t.id)
    kk = lang == 'kk'
    solved = banner_module.progress(student, ch['tag']) if student else 0
    mine = {c.key: c for c in LootCase.objects.filter(student=student, key__startswith=key + '-')} if student else {}
    gifts = []
    for i, m in enumerate(ch['milestones'], 1):
        c = mine.get(f'{key}-{i}')
        gifts.append({'n': i, 'need': m, 'case': c, 'prize': _prize_info(c, kk),
                      'state': 'opened' if c and c.opened_at else 'ready' if c else 'locked',
                      'left': max(m - solved, 0)})
    jackpot = [{'key': k, 'img': avatar_module.img_url(avatar_module.BY_KEY[k]),
                'name': avatar_module.BY_KEY[k]['kk' if kk else 'ru'],
                'owned': student is not None and k in avatar_module.owned(student)}
               for k in cases.JACKPOT_AVATARS if k in avatar_module.BY_KEY]
    winners = None
    if request.user.is_staff:
        winners = list(LootCase.objects.filter(key__startswith=key + '-').select_related('student')
                       .order_by('-opened_at', '-earned_at')[:500])
        for w in winners:
            p = _prize_info(w, kk) or {}
            w.label, w.gift = p.get('label', ''), w.key.rsplit('-', 1)[-1]
            w.what = (p.get('name') or (f"{w.amount} монет" if w.prize_kind == 'coins' else
                      'аватар ағай (ещё не выбран)' if w.prize_kind == 'pick' else '')) if w.opened_at else ''
    return render(request, f'challenge_{key}.html', {
        'tasks': tasks, 'student': student, 'solved': solved, 'total': len(tasks), 'need': ch['need'],
        'percent': min(100, int(100 * solved / ch['need'])), 'key': key, 'gifts': gifts, 'jackpot': jackpot,
        'just_got': [x.split('-')[-1] for x in new if x.startswith('case:' + key)], 'is_open': banner_module.is_open(ch),
        'live': ch.get('live', True), 'winners': winners, 'odds': cases.table_for(key),
        'ends_iso': banner_module.ends_at(ch).isoformat() if banner_module.ends_at(ch) else '',
    })


@login_required
def challenge_case_open(request, key):
    """POST: открыть кейс → JSON с результатом и лентой для анимации."""
    from . import banners as banner_module
    from . import cases
    ch = banner_module.CHALLENGES.get(key)
    if request.method != 'POST' or ch is None or not ch.get('case'):
        raise Http404
    student = get_object_or_404(Student, user=request.user)
    lang = _get_content_lang(request)
    case_key = key
    if ch.get('milestones'):
        n = request.POST.get('n', '')
        if not n.isdigit() or not 1 <= int(n) <= len(ch['milestones']):
            raise Http404
        case_key = f'{key}-{n}'
    case = cases.open_case(student, case_key)
    if case is None:
        return JsonResponse({'ok': False, 'error': 'Кейса пока нет — решите задачи челленджа.'}, status=400)
    kk = lang == 'kk'
    out = {'ok': True, 'rarity': case.rarity, 'label': cases.LABELS[case.rarity][1 if kk else 0],
           'kind': case.prize_kind, 'amount': case.amount, 'key': case.prize_key, 'items': cases.strip_items(lang)}
    if case.prize_kind == 'banner':
        out['name'] = banner_module.catalog().get(case.prize_key, {}).get('kk' if kk else 'ru', case.prize_key)
    return JsonResponse(out)


@login_required
def challenge_case_pick(request, key):
    from . import cases
    if request.method != 'POST':
        raise Http404
    student = get_object_or_404(Student, user=request.user)
    kk = _get_content_lang(request) == 'kk'
    n = request.POST.get('n', '')
    case_key = f'{key}-{n}' if n.isdigit() else key
    if cases.pick_avatar(student, request.POST.get('avatar', ''), case_key):
        messages.success(request, 'Аватар сенікі! 🎉' if kk else 'Аватар ваш! 🎉')
    else:
        messages.error(request, 'Таңдау мүмкін емес.' if kk else 'Выбрать нельзя.')
    return redirect('challenge', key)


@login_required
def challenge_pick(request, key):
    """Ученик выбирает один аватар-награду за челлендж (только один и только после нужного числа задач)."""
    from . import banners as banner_module
    if key not in banner_module.CHALLENGES or request.method != 'POST':
        raise Http404
    student = get_object_or_404(Student, user=request.user)
    kk = _get_content_lang(request) == 'kk'
    if banner_module.pick(student, key, request.POST.get('avatar', '')):
        messages.success(request, 'Аватар сенікі!' if kk else 'Аватар ваш! Он уже стоит в профиле.')
    else:
        messages.warning(request, 'Аватарды таңдау мүмкін емес.' if kk else 'Выбрать этот аватар нельзя.')
    return redirect('challenge', key=key)


@login_required
def leaderboard(request):
    """Лидерборд. Ученик видит топ-10 своей параллели (например, все 7-е классы вместе,
    независимо от буквы). Учитель видит ВСЕХ учеников своих классов (без ограничения топ-10),
    с фильтром по конкретному классу (по списку классов в его профиле).
    Админ (суперпользователь) без своего класса видит топ-10 по всей школе."""
    if request.user.is_staff:
        restored = _restore_filters(request, 'leaderboard')
        if restored:
            return restored
    student = Student.objects.filter(user=request.user).first()
    my_grade = None
    scope_label = None
    teacher_classes = None
    teacher_grades = []
    teacher_grade = None  # учитель смотрит всю параллель (например, все 7-е)
    selected_class = ''
    limit = 20

    if student is not None:
        my_grade = _grade_of(student.school_class)
        scope_label = f'{my_grade} классы'
    elif not request.user.is_superuser:
        teacher = Teacher.objects.filter(user=request.user).first()
        if teacher is not None:
            teacher_classes = teacher.class_list()
            teacher_grades = sorted({_grade_of(c) for c in teacher_classes if _grade_of(c)},
                                    key=lambda g: (not g.isdigit(), int(g) if g.isdigit() else 0, g))
            requested_class = normalize_school_class(request.GET.get('class', ''))
            selected_class = requested_class if requested_class in teacher_classes else ''
            limit = None  # Учитель видит полный список, без топ-10
            if not selected_class and request.GET.get('scope') != 'mine' and teacher_grades:
                # По умолчанию — вся параллель (все буквы), как её видят ученики
                g = request.GET.get('grade', '').strip()
                teacher_grade = g if g in teacher_grades else teacher_grades[0]
            scope_label = (f'{teacher_grade} классы' if teacher_grade is not None
                           else selected_class or ', '.join(teacher_classes))

    # Рейтинг по четвертям: считаются только баллы за задачи, лучший балл по которым получен в
    # текущей четверти (contest/quarters.py). Закончившиеся четверти фиксируются в «Зале славы».
    from . import quarters
    quarters.freeze_due()
    quarter = quarters.current()
    window = quarter or quarters.YEAR_WINDOW
    students_query = list(Student.objects.all())

    if my_grade is not None:
        # Фильтруем в Python, т.к. класс — свободный текст ("7А", "10Б"),
        # а нужна именно числовая параллель без буквы.
        students_query = [s for s in students_query if _grade_of(s.school_class) == my_grade]
    elif teacher_grade is not None:
        students_query = [s for s in students_query if _grade_of(s.school_class) == teacher_grade]
    elif teacher_classes is not None:
        if selected_class:
            # Учитель выбрал конкретный класс из фильтра
            students_query = [s for s in students_query if s.school_class == selected_class]
        else:
            # Без фильтра — все ученики всех классов учителя (точное совпадение, например "10А", "11Б")
            students_query = [s for s in students_query if s.school_class in teacher_classes]

    students = quarters.student_ranking(list(students_query), window['start'], window['end'], quarter_n=window['n'])
    if limit is not None:
        students = students[:limit]
    # Награда за место по итогам четверти — видна всем в таблице
    # (награды считаются по параллели, поэтому в списке «мои классы» / один класс их не показываем)
    by_parallel = my_grade is not None or teacher_grade is not None or teacher_classes is None
    managed = _managed_classes(request.user) if request.user.is_staff else set()
    # Рамка аватара и ранг (Intern…Architect) — по всем решённым задачам, а не только за четверть
    from .badge_art import solved_counts
    totals = solved_counts([st.id for st in students])
    for place, st in enumerate(students, 1):
        st.total_solved = totals.get(st.id, 0)
        st.prize = quarters.award_for(place, quarter['n']) if quarter and by_parallel else 0
        st.can_manage = request.user.is_staff and (managed is None or st.school_class in managed)

    # ---- Рейтинг классов этой параллели (или параллелей, если у учителя классы из
    # разных параллелей / у админа нет выбранного фильтра) ----
    all_school_classes = list(
        Student.objects.order_by('school_class').values_list('school_class', flat=True).distinct()
    )

    if my_grade is not None:
        relevant_grades = [my_grade]
    elif teacher_grade is not None:
        relevant_grades = [teacher_grade]
    elif teacher_classes is not None:
        if selected_class:
            relevant_grades = [_grade_of(selected_class)]
        else:
            relevant_grades = sorted({_grade_of(c) for c in teacher_classes})
    else:
        # Суперпользователь без выбранного класса — показываем рейтинг по каждой параллели школы.
        relevant_grades = sorted({_grade_of(c) for c in all_school_classes})

    class_leaderboards = []
    for grade in relevant_grades:
        classes_in_grade = sorted({c for c in all_school_classes if _grade_of(c) == grade})
        if classes_in_grade:
            class_leaderboards.append({'grade': grade, 'rows': quarters.class_rows(classes_in_grade, window['start'], window['end'])})

    # Классы, которым текущий пользователь (учитель/админ) может ставить бонусные баллы.
    can_add_class_bonus = request.user.is_staff
    bonus_classes = teacher_classes if teacher_classes is not None else (
        all_school_classes if request.user.is_superuser else []
    )

    # Объявление об итогах прошлой четверти — первые 10 дней после её конца
    from .models import HallEntry
    last_frozen, winner = None, None
    for q in quarters.QUARTERS:
        if q['end'] < timezone.now() and (timezone.now() - q['end']).days < 10:
            last_frozen = q
    if last_frozen and my_grade is not None:
        winner = HallEntry.objects.filter(year=quarters.YEAR, quarter=last_frozen['n'], kind='student',
                                          grade=my_grade, place=1).first()

    # Учитель: кто убран из рейтинга этой четверти (только его классы)
    excluded = []
    if request.user.is_staff:
        from .models import QuarterExclusion
        ex = QuarterExclusion.objects.filter(year=quarters.YEAR, quarter=window['n']).select_related('student')
        mc = _managed_classes(request.user)
        excluded = [e for e in ex if mc is None or e.student.school_class in mc]

    return render(request, 'leaderboard.html', {
        'excluded': excluded, 'awards': quarters.AWARD_COINS, 'award_rest': quarters.AWARD_COINS_REST, 'award_tail': quarters.AWARD_COINS_TAIL,
        'quarter': quarter, 'quarter_days_left': quarters.days_left(quarter) if quarter else None,
        'last_frozen': last_frozen, 'winner': winner,
        'students': students,
        'my_grade': my_grade,
        'scope_label': scope_label,
        'teacher_classes': teacher_classes,
        'teacher_grades': teacher_grades,
        'teacher_grade': teacher_grade,
        'selected_class': selected_class,
        'is_full_list': limit is None,
        'class_leaderboards': class_leaderboards,
        'can_add_class_bonus': can_add_class_bonus,
        'bonus_classes': bonus_classes,
        'class_bonus_presets': CLASS_BONUS_PRESETS,
    })


@staff_member_required
def leaderboard_exclude(request, student_id):
    """Учитель убирает ученика своего класса из рейтинга текущей четверти (или возвращает)."""
    from . import quarters
    from .models import QuarterExclusion
    student = _managed_student_or_none(request, student_id)
    q = quarters.current()
    if request.method == 'POST' and student is not None and q is not None:
        if request.POST.get('action') == 'return':
            QuarterExclusion.objects.filter(student=student, year=quarters.YEAR, quarter=q['n']).delete()
            messages.success(request, f'{student.full_name} снова в рейтинге {q["n"]} четверти.')
        else:
            QuarterExclusion.objects.get_or_create(student=student, year=quarters.YEAR, quarter=q['n'],
                                                   defaults={'reason': request.POST.get('reason', '')[:200],
                                                             'created_by': _teacher_or_none(request)})
            messages.success(request, f'{student.full_name} убран(а) из рейтинга {q["n"]} четверти. Места ниже сдвинулись вверх.')
    elif student is None:
        messages.error(request, 'Это ученик не вашего класса.')
    return redirect(_safe_back_url(request) or 'leaderboard')


@staff_member_required
def hall_disqualify(request):
    """Учитель убирает ученика из итогов ЗАФИКСИРОВАННОЙ четверти (ИИ, списывание): место в Зале славы,
    монеты-награда возвращаются, баннер чемпиона снимается, ученику приходит уведомление."""
    from . import quarters
    from .disqualify import disqualify
    from .models import QuarterFreeze
    if request.method != 'POST':
        return redirect('hall_of_fame')
    student = _managed_student_or_none(request, request.POST.get('student_id') or 0)
    try:
        quarter_n = int(request.POST.get('quarter', ''))
    except ValueError:
        quarter_n = 0
    back = f"{reverse('hall_of_fame')}?q={quarter_n}&g={quarters.grade_of(student.school_class) if student else ''}"
    if student is None:
        messages.error(request, 'Это ученик не вашего класса.')
    elif quarter_n not in quarters.BY_N or not QuarterFreeze.objects.filter(year=quarters.YEAR, quarter=quarter_n).exists():
        messages.error(request, 'Эта четверть ещё не зафиксирована.')
    else:
        res = disqualify(student, quarter_n, request.POST.get('reason', ''), by=_teacher_or_none(request))
        extra = []
        if res['refunded']:
            extra.append(f'монеты возвращены: −{res["refunded"]}')
        if res['banner_removed']:
            extra.append('баннер чемпиона снят')
        messages.success(request, f'{student.full_name} убран(а) из итогов {quarter_n} четверти'
                                  + (f' ({", ".join(extra)})' if extra else '') + '. Ученику показано уведомление.')
    return redirect(back)


@staff_member_required
def hall_reconcile(request):
    """Пересчёт наград зафиксированной четверти: убранным монеты возвращаются, поднявшимся доначисляются,
    новый 1 место получает баннер чемпиона. Повторный запуск ничего не ломает."""
    from . import quarters
    from .disqualify import reconcile
    from .models import QuarterFreeze
    if request.method != 'POST':
        return redirect('hall_of_fame')
    try:
        n = int(request.POST.get('quarter', ''))
    except ValueError:
        n = 0
    if n not in quarters.BY_N or not QuarterFreeze.objects.filter(year=quarters.YEAR, quarter=n).exists():
        messages.error(request, 'Эта четверть ещё не зафиксирована.')
        return redirect('hall_of_fame')
    r = reconcile(n)
    quarters.invalidate()
    bits = []
    if r['refunded']:
        bits.append('монеты возвращены: ' + ', '.join(f'{nm} −{c}' for nm, c in r['refunded']))
    if r['awarded']:
        bits.append('начислено: ' + ', '.join(f'{nm} (место {pl}) +{c}' for nm, pl, c in r['awarded']))
    if r['champions']:
        bits.append('баннер чемпиона: ' + ', '.join(r['champions']))
    if r['banners_removed']:
        bits.append('баннер снят: ' + ', '.join(r['banners_removed']))
    messages.success(request, f'Награды {n} четверти пересчитаны. ' + ('; '.join(bits) if bits else 'Всё уже было верно, менять нечего.'))
    return redirect(f"{reverse('hall_of_fame')}?q={n}&g={request.POST.get('grade', '')}")


@login_required
def notice_seen(request):
    """Ученик нажал «Понятно» — уведомление больше не показывается."""
    from .models import StudentNotice
    if request.method == 'POST':
        StudentNotice.objects.filter(student__user=request.user, seen_at__isnull=True).update(seen_at=timezone.now())
    return redirect(_safe_back_url(request) or 'courses')


@staff_member_required
def add_class_bonus(request):
    """Учитель (или админ) ставит целому классу бонусные/штрафные баллы за атмосферу
    на уроке — вручную, кнопкой на странице лидерборда. Никакой методики: баллы
    ставятся просто когда учителю хочется. Учитель может ставить баллы только
    своим классам; админ (суперпользователь) — любому классу школы."""
    if request.method != 'POST':
        return redirect('leaderboard')

    school_class = normalize_school_class(request.POST.get('school_class', ''))
    comment = request.POST.get('comment', '').strip()
    try:
        points = int(request.POST.get('points', ''))
    except (TypeError, ValueError):
        points = None

    teacher = _teacher_or_none(request)
    allowed_classes = teacher.class_list() if teacher is not None else None

    back_url = _safe_back_url(request)

    if points not in CLASS_BONUS_ALLOWED_VALUES:
        messages.error(request, 'Некорректное количество баллов.')
    elif not school_class or (allowed_classes is not None and school_class not in allowed_classes):
        messages.error(request, 'Вы можете ставить баллы только своим классам.')
    else:
        ClassBonus.objects.create(
            school_class=school_class, points=points, given_by=teacher, comment=comment,
        )
        sign = '+' if points > 0 else ''
        messages.success(request, f'Классу {school_class} начислено {sign}{points} балл(ов).')

    return redirect(back_url or 'leaderboard')


def register(request):
    if request.user.is_authenticated:
        return redirect('all_tasks')
    if not settings.REGISTRATION_OPEN:
        messages.info(request, 'Регистрация временно закрыта. Обратитесь к учителю.')
        return redirect('login')

    if request.method == 'POST':
        form = StudentRegistrationForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data['username']
            password = form.cleaned_data['password']
            full_name = form.cleaned_data['full_name']
            school_class = form.cleaned_data['school_class']

            # Защита от многократного нажатия "Зарегистрироваться": первый запрос по этому
            # логину берёт "замок" на REGISTER_LOCK_SECONDS. Повторные клики в это время
            # не создают аккаунт заново и не хешируют пароль (это самое тяжёлое по CPU),
            # а сразу отправляют на страницу входа — аккаунт уже создан (или создаётся
            # прямо сейчас первым запросом).
            lock_key = 'register_lock:' + username.strip().lower()
            if not cache.add(lock_key, 1, REGISTER_LOCK_SECONDS):
                messages.info(request, 'Аккаунт уже создан. Войдите со своим логином и паролем.')
                return redirect(f"{reverse('login')}?username={quote(username)}")

            if User.objects.filter(username=username).exists():
                cache.delete(lock_key)  # логин занят кем-то другим — это не повторный клик
                form.add_error('username', 'Этот логин уже занят. Придумайте другой.')
            else:
                try:
                    with transaction.atomic():
                        user = User.objects.create_user(username=username, password=password)
                        Student.objects.create(
                            user=user,
                            full_name=full_name,
                            school_class=school_class
                        )
                except IntegrityError:
                    # Два запроса проскочили одновременно — аккаунт уже создал другой из них.
                    messages.info(request, 'Аккаунт уже создан. Войдите со своим логином и паролем.')
                    return redirect(f"{reverse('login')}?username={quote(username)}")
                except Exception:
                    cache.delete(lock_key)  # аккаунт не создан — не мешаем повторить попытку
                    raise
                auth_login(request, user)
                return redirect('all_tasks')
    else:
        form = StudentRegistrationForm()

    return render(request, 'register.html', {'form': form})


def _login_fail_key(username):
    return 'login_fail:' + (username or '').strip().lower()


def _log_login(request, user):
    """Запоминаем устройство и адрес входа (для списка подозрительных у учителя)."""
    try:
        LoginEvent.objects.create(
            user=user, ip=request.META.get('REMOTE_ADDR') or None,
            user_agent=(request.META.get('HTTP_USER_AGENT') or '')[:300])
    except Exception:
        logger.exception('Не удалось записать вход пользователя %s', user.pk)


def _start_page(user):
    """Куда попадает пользователь после входа: в новом дизайне — на главный экран."""
    from .home import enabled
    return 'root' if enabled(user) else 'teacher_dashboard' if user.is_staff else 'all_tasks'


def login_view(request):
    if request.user.is_authenticated:
        return redirect(_start_page(request.user))

    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        password = request.POST.get('password') or ''
        context = {'username': username}

        # Защита от "долбёжки" кнопки Войти: после LOGIN_MAX_FAILED неверных попыток
        # подряд для этого логина — LOGIN_LOCKOUT_SECONDS просто отказываем, даже НЕ
        # проверяя пароль. Проверка пароля (хеширование) — самая дорогая по CPU операция
        # при входе, поэтому пачка повторных попыток больше не нагружает сервер.
        # Считаем по логину, а не по IP: у всей школы обычно один внешний IP,
        # и блокировка по IP заблокировала бы сразу всех учеников.
        fail_key = _login_fail_key(username)
        if cache.get(fail_key + ':long', 0) >= LOGIN_LONG_MAX_FAILED:     # подбор пароля — блок на 15 минут
            context['error'] = 'Слишком много неудачных попыток. Вход для этого логина закрыт на 15 минут.'
            return render(request, 'login.html', context, status=429)
        if cache.get(fail_key, 0) >= LOGIN_MAX_FAILED:
            context['error'] = 'Слишком много неудачных попыток. Подождите минуту и попробуйте снова.'
            return render(request, 'login.html', context, status=429)

        from .moderation_views import release_expired_blocks
        release_expired_blocks()   # срок временной блокировки вышел — аккаунт снова активен
        user = authenticate(request, username=username, password=password) if username and password else None

        if user is not None:
            cache.delete(fail_key); cache.delete(fail_key + ':long')
            auth_login(request, user)
            _log_login(request, user)
            next_url = request.GET.get('next')
            if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
            ):
                return redirect(next_url)
            return redirect(_start_page(user))

        cache.set(fail_key, cache.get(fail_key, 0) + 1, LOGIN_LOCKOUT_SECONDS)
        cache.set(fail_key + ':long', cache.get(fail_key + ':long', 0) + 1, LOGIN_LONG_LOCKOUT_SECONDS)
        blocked = User.objects.filter(username=username, is_active=False).first() if username and password else None
        if blocked is not None and blocked.check_password(password):
            until = Student.objects.filter(user=blocked).values_list('blocked_until', flat=True).first()
            context['error'] = ('Аккаунт заблокирован до ' + timezone.localtime(until).strftime('%d.%m %H:%M') + '. Обратитесь к учителю.'
                                if until else 'Аккаунт заблокирован. Обратитесь к учителю.')
            return render(request, 'login.html', context)
        context['error'] = 'Неверный логин или пароль'
        return render(request, 'login.html', context)

    # ?username= — подставляем логин (например, после повторного нажатия на регистрации).
    return render(request, 'login.html', {'username': (request.GET.get('username') or '')[:150]})


def logout_view(request):
    auth_logout(request)
    return redirect('login')


def _course_open_for(user, course):
    """Ученик видит курс, если он включён и открыт его классу. Учителя/админ — всегда."""
    if user.is_staff:
        return True
    if not course.is_visible:
        return False
    if not user.is_authenticated:                  # гость — только курсы, открытые всем классам
        return not course.visible_class_list()
    student = Student.objects.filter(user=user).first()
    return student is not None and course.visible_to_class(student.school_class)


def _class_choices(user):
    """Классы, которые учитель может отметить: его классы; админу — все существующие."""
    classes = _managed_classes(user)
    if classes is None:
        classes = sorted({c for c in Student.objects.values_list('school_class', flat=True) if c})
    return classes


def _class_form_context(user, course=None):
    chosen = set(course.visible_class_list()) if course else set()
    choices = _class_choices(user)
    # Классы курса, которых нет в списке учителя (выбрал админ), не теряем.
    extra = sorted(chosen - set(choices))
    return {'class_choices': [(c, c in chosen) for c in list(choices) + extra]}


def _read_visible_classes(request):
    allowed = set(_class_choices(request.user))
    return [c for c in request.POST.getlist('visible_classes') if normalize_school_class(c) in allowed]


@guest_ok
def courses_view(request):
    """Каталог курсов, видимых ученикам (и открытый учителям/админу для проверки)."""
    light = Task.objects.only('id', 'hidden')
    courses = Course.objects.select_related('created_by').prefetch_related(
        Prefetch('topics', queryset=Topic.objects.defer('theory_html')), Prefetch('topics__tasks', queryset=light),
        Prefetch('topics__subtopics', queryset=Subtopic.objects.defer('theory_html')), Prefetch('topics__subtopics__tasks', queryset=light))
    if not request.user.is_staff:
        courses = [c for c in courses.filter(is_visible=True) if _course_open_for(request.user, c)]
    from . import coins as coin_module
    student = me(request)
    courses = list(courses)
    if student is not None:                       # сколько задач каждого курса решено на 10/10
        solved = set(Submission.objects.filter(student=student, is_graded=True, score=10).values_list('task_id', flat=True))
    for c in courses:
        ids = {t.id for topic in c.topics.all() for holder in [topic, *topic.subtopics.all()] for t in holder.tasks.all() if not t.hidden}
        c.n_tasks = len(ids)
        c.n_done = len(ids & solved) if student is not None else 0
        c.pct = round(100 * c.n_done / len(ids)) if ids else 0
    return render(request, 'courses.html', {'courses': courses, 'gift_student': student is not None,
                                            'gift_ready': coin_module.gift_ready(student),
                                            'gift_amount': coin_module.DAILY_GIFT})


@login_required
def daily_gift(request):
    """🎁 на странице «Курсы»: +5 монет раз в день. Отвечает JSON для анимации монет."""
    from django.http import JsonResponse
    from . import coins as coin_module
    student = Student.objects.filter(user=request.user).first()
    if request.method != 'POST' or student is None:
        return JsonResponse({'ok': False}, status=400)
    got = coin_module.claim_gift(student)
    bal = coin_module.balance(student)
    request.session['coin_seen'] = bal   # анимацию уже показали на этой странице
    return JsonResponse({'ok': got, 'amount': coin_module.DAILY_GIFT if got else 0, 'balance': bal})


@guest_ok
def course_detail(request, course_id):
    """Темы и задачи внутри одного курса — со статусом решения для ученика."""
    course = get_object_or_404(Course.objects.select_related('created_by'), id=course_id)
    if not _course_open_for(request.user, course):
        messages.warning(request, 'Этот курс пока недоступен.')
        return redirect('courses')
    # Учитель своего курса (и админ) сразу видит анализ курса и кнопку «Редактировать»;
    # ?view=1 — посмотреть курс глазами ученика.
    if request.user.is_staff and request.GET.get('view') != '1' and _get_owned_course_or_none(request, course_id) is not None:
        return redirect('course_analytics', course_id=course.id)

    # theory_html (до 2 МБ на тему) на странице курса не нужен — только признак, что он есть.
    topics = course.topics.prefetch_related(
        Prefetch('tasks', queryset=_tasks_by_level_and_solved(Task.objects.filter(hidden=False).prefetch_related('tags')))
    ).prefetch_related(
        Prefetch('subtopics', queryset=Subtopic.objects.defer('theory_html').prefetch_related(
            Prefetch('tasks', queryset=_tasks_by_level_and_solved(Task.objects.filter(hidden=False).prefetch_related('tags')))))
    ).prefetch_related('videos').defer('theory_html')
    lang = _get_content_lang(request)
    for topic in topics:
        _apply_task_language(topic.tasks.all(), lang)
        for sub in topic.subtopics.all():
            _apply_task_language(sub.tasks.all(), lang)

    if not request.user.is_staff:
        student = me(request)
        if student:
            user_submissions = {
                sub.task_id: sub for sub in Submission.objects.filter(student=student)
            }
            for topic in topics:
                for task in topic.tasks.all():
                    task.user_sub = user_submissions.get(task.id)
                for sub in topic.subtopics.all():
                    for task in sub.tasks.all():
                        task.user_sub = user_submissions.get(task.id)

    can_manage = request.user.is_staff and _get_owned_course_or_none(request, course_id) is not None
    return render(request, 'course_detail.html', {'course': course, 'topics': topics, 'can_manage': can_manage})


def _teacher_or_none(request):
    return None if request.user.is_superuser else Teacher.objects.filter(user=request.user).first()


def _get_owned_course_or_none(request, course_id):
    """Курс, если текущий пользователь — админ или один из назначенных ему учителей."""
    course = get_object_or_404(Course, id=course_id)
    teacher = _teacher_or_none(request)
    if teacher is not None and not course.teachers.filter(pk=teacher.pk).exists():
        return None
    return course


@staff_member_required
def course_create(request):
    """Учитель (или админ) создаёт новый курс прямо в приложении, без Django admin."""
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if not name:
            messages.error(request, 'Укажите название курса.')
        else:
            teacher = _teacher_or_none(request)
            course = Course.objects.create(
                name=name,
                description=request.POST.get('description', '').strip(),
                is_visible=request.POST.get('is_visible') == 'on',
                created_by=teacher,
            )
            course.set_visible_classes(_read_visible_classes(request))
            course.save(update_fields=['visible_classes'])
            if teacher is not None:
                teacher.courses.add(course)
            messages.success(request, f'Курс «{course.name}» создан. Теперь добавьте темы.')
            return redirect('course_manage', course_id=course.id)

    return render(request, 'course_form.html', _class_form_context(request.user))


def _course_visibility_info(course):
    """Кто сейчас увидит курс: включён ли он и сколько учеников в каждом из выбранных классов."""
    counts = {}
    for cls in Student.objects.filter(user__is_active=True).values_list('school_class', flat=True):
        key = normalize_school_class(cls)
        counts[key] = counts.get(key, 0) + 1
    chosen = course.visible_class_list()
    if chosen:
        rows = [(c, counts.get(c, 0)) for c in chosen]
        total = sum(n for _, n in rows)
    else:
        rows = []
        total = sum(counts.values())
    return {'enabled': course.is_visible, 'all_classes': not chosen, 'rows': rows, 'total': total,
            'empty_classes': [c for c, n in rows if n == 0]}


@staff_member_required
def course_manage(request, course_id):
    """Страница курса для учителя: темы, теория, задачи — без захода в админку."""
    course = _get_owned_course_or_none(request, course_id)
    if course is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')

    topics = list(course.topics.prefetch_related(
        'tasks', Prefetch('subtopics', queryset=Subtopic.objects.defer('theory_html').prefetch_related('tasks'))
    ).defer('theory_html'))
    for topic in topics:
        topic.task_total = len(topic.effective_task_ids())
    context = {'course': course, 'topics': topics}
    context.update(_class_form_context(request.user, course))
    context['visibility'] = _course_visibility_info(course)
    return render(request, 'course_manage.html', context)


@staff_member_required
def course_analytics(request, course_id):
    """Список классов -> при выборе класса таблица: ученики x темы — сколько задач темы
    ученик решил на 10/10 (из скольких)."""
    course = _get_owned_course_or_none(request, course_id)
    if course is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')

    teacher = _teacher_or_none(request)
    if teacher is not None:
        classes = teacher.class_list()
    else:
        classes = list(
            Student.objects.order_by('school_class')
            .values_list('school_class', flat=True).distinct()
        )

    selected_class = normalize_school_class(request.GET.get('class', ''))
    if selected_class not in classes:
        selected_class = classes[0] if classes else ''

    topics = list(course.topics.prefetch_related('tasks', 'subtopics__tasks').order_by('order', 'name'))
    topic_task_ids = [(topic, topic.effective_task_ids()) for topic in topics]
    for topic, ids in topic_task_ids:
        topic.task_total = len(ids)
        # подтемы (если есть) — отдельные колонки внутри темы
        topic.subs = [(sub, list(dict.fromkeys(t.id for t in sub.tasks.all()))) for sub in topic.subtopics.all()]
        for sub, sids in topic.subs:
            sub.task_total = len(sids)
        topic.sub_list = [sub for sub, _ in topic.subs]
    has_subs = any(t.sub_list for t in topics)

    students = []
    if selected_class:
        class_students = sort_students(Student.objects.filter(school_class=selected_class))

        # Задачи этого класса, решённые на 10/10 (итоговая оценка): {(student_id, task_id)}
        perfect = set(
            Submission.objects.filter(is_graded=True, score=10, student__school_class=selected_class)
            .values_list('student_id', 'task_id')
        )

        for student in class_students:
            cells = []
            overall_done = overall_total = 0
            for topic, task_ids in topic_task_ids:
                done = sum(1 for tid in task_ids if (student.id, tid) in perfect)
                subs = [{'done': sum(1 for tid in sids if (student.id, tid) in perfect), 'total': len(sids)}
                        for _sub, sids in topic.subs]
                cells.append({'topic': topic, 'done': done, 'total': len(task_ids), 'subs': subs})
                overall_done += done
                overall_total += len(task_ids)
            students.append({
                'student': student,
                'cells': cells,
                'overall_done': overall_done,
                'overall_total': overall_total,
            })

    context = {
        'course': course,
        'classes': classes,
        'selected_class': selected_class,
        'topics': topics,
        'students': students,
        'has_subs': has_subs,
        'col_count': 2 + sum(len(t.sub_list) + 1 for t in topics),
    }
    return render(request, 'course_analytics.html', context)


@staff_member_required
def course_edit(request, course_id):
    """Изменение названия/описания/видимости курса."""
    course = _get_owned_course_or_none(request, course_id)
    if course is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if name:
            course.name = name
        course.description = request.POST.get('description', '').strip()
        course.is_visible = request.POST.get('is_visible') == 'on'
        # Классы вне списка учителя (их выбрал админ) остаются как были.
        allowed = set(_class_choices(request.user))
        kept = [c for c in course.visible_class_list() if c not in allowed]
        course.set_visible_classes(kept + _read_visible_classes(request))
        course.save()
        messages.success(request, 'Курс обновлён.')

    return redirect('course_manage', course_id=course.id)


@staff_member_required
def topic_create(request, course_id):
    """Добавление темы курса: название, необязательная теория (ссылка на YouTube), задачи."""
    course = _get_owned_course_or_none(request, course_id)
    if course is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')

    all_tasks = _tasks_by_level_and_solved(Task.objects.filter(hidden=False).prefetch_related('tags'))

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if not name:
            messages.error(request, 'Укажите название темы.')
        else:
            topic = Topic(
                course=course,
                name=name,
                order=request.POST.get('order') or 0,
                theory_video_url=request.POST.get('theory_video_url', '').strip(),
            )
            error = _apply_theory_upload(request, topic)
            topic.save()
            topic.tasks.set(request.POST.getlist('tasks'))
            if error:
                messages.error(request, f'Тема «{topic.name}» добавлена, но теория не загружена: {error}')
                return redirect('topic_edit', topic_id=topic.id)
            messages.success(request, f'Тема «{topic.name}» добавлена.')
            return redirect('course_manage', course_id=course.id)

    return render(request, 'topic_form.html', {
        'course': course, 'topic': None, 'all_tasks': all_tasks, 'selected_task_ids': set(),
        'all_tags': Tag.visible(),
    })


THEORY_MAX_BYTES = 2 * 1024 * 1024  # 2 МБ на HTML-файл теории


def _apply_theory_upload(request, topic):
    """Загрузка/удаление HTML-файла теории из формы темы. Возвращает текст ошибки или None."""
    if request.POST.get('remove_theory'):
        topic.theory_html, topic.theory_filename = '', ''
    upload = request.FILES.get('theory_file')
    if not upload:
        return None
    name = upload.name or 'theory.html'
    if not name.lower().endswith(('.html', '.htm')):
        return 'Теория должна быть файлом .html или .htm.'
    if upload.size > THEORY_MAX_BYTES:
        return 'Файл теории слишком большой (максимум 2 МБ).'
    raw = upload.read()
    for encoding in ('utf-8-sig', 'cp1251'):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return 'Не удалось прочитать файл теории — сохраните его в кодировке UTF-8.'
    topic.theory_html, topic.theory_filename = text, name[:255]
    return None


@guest_ok
@xframe_options_sameorigin
def topic_theory(request, topic_id):
    """HTML-теория темы. Показывается в песочнице (CSP sandbox, без allow-same-origin):
    даже если в загруженном файле есть скрипты, они работают с «чужого» происхождения и
    не видят сессию/cookie сайта. Открывается внутри страницы курса или в новой вкладке."""
    topic = get_object_or_404(Topic.objects.select_related('course'), id=topic_id)
    if not _course_open_for(request.user, topic.course):
        raise Http404
    if not topic.theory_html:
        raise Http404
    response = HttpResponse(topic.theory_html, content_type='text/html; charset=utf-8')
    response['Content-Security-Policy'] = 'sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox'
    return response


@staff_member_required
def topic_edit(request, topic_id):
    """Редактирование темы: название, теория, порядок, набор задач."""
    topic = get_object_or_404(Topic, id=topic_id)
    course = _get_owned_course_or_none(request, topic.course_id)
    if course is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')

    all_tasks = _tasks_by_level_and_solved(Task.objects.filter(hidden=False).prefetch_related('tags'))

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if name:
            topic.name = name
        topic.order = request.POST.get('order') or topic.order
        topic.theory_video_url = request.POST.get('theory_video_url', '').strip()
        error = _apply_theory_upload(request, topic)
        topic.save()
        if not topic.subtopics.exists():   # у темы с подтемами своих задач нет — задачи в подтемах
            topic.tasks.set(request.POST.getlist('tasks'))
        if error:
            messages.error(request, f'Тема сохранена, но теория не загружена: {error}')
            return redirect('topic_edit', topic_id=topic.id)
        messages.success(request, f'Тема «{topic.name}» обновлена.')
        return redirect('course_manage', course_id=course.id)

    return render(request, 'topic_form.html', {
        'course': course, 'topic': topic, 'all_tasks': all_tasks,
        'subtopics': topic.subtopics.defer('theory_html').prefetch_related('tasks'),
        'selected_task_ids': set(topic.tasks.values_list('id', flat=True)),
        'all_tags': Tag.visible(),
    })


def _subtopic_owned_or_none(request, subtopic):
    return _get_owned_course_or_none(request, subtopic.topic.course_id)


@guest_ok
@xframe_options_sameorigin
def subtopic_theory(request, subtopic_id):
    """HTML-теория подтемы — так же в песочнице, как и теория темы."""
    sub = get_object_or_404(Subtopic.objects.select_related('topic__course'), id=subtopic_id)
    if not _course_open_for(request.user, sub.topic.course) or not sub.theory_html:
        raise Http404
    response = HttpResponse(sub.theory_html, content_type='text/html; charset=utf-8')
    response['Content-Security-Policy'] = 'sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox'
    return response


@staff_member_required
def course_delete(request, course_id):
    """Удаление курса вместе с его темами и подтемами. Задачи и решения учеников остаются."""
    course = _get_owned_course_or_none(request, course_id)
    if course is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')
    if request.method == 'POST':
        name = course.name
        course.delete()
        messages.success(request, f'Курс «{name}» удалён.')
        return redirect('teacher_dashboard')
    return redirect('course_manage', course_id=course.id)


@staff_member_required
def topic_delete(request, topic_id):
    """Удаление темы вместе с её подтемами. Сами задачи не удаляются."""
    topic = get_object_or_404(Topic, id=topic_id)
    course = _get_owned_course_or_none(request, topic.course_id)
    if course is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')
    if request.method == 'POST':
        name = topic.name
        topic.delete()
        messages.success(request, f'Тема «{name}» удалена.')
    return redirect('course_manage', course_id=course.id)


@staff_member_required
def subtopic_create(request, topic_id):
    topic = get_object_or_404(Topic.objects.select_related('course'), id=topic_id)
    if _get_owned_course_or_none(request, topic.course_id) is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if not name:
            messages.error(request, 'Укажите название подтемы.')
        else:
            try:
                order = int(request.POST.get('order') or 0)
            except ValueError:
                order = 0
            sub = Subtopic(topic=topic, name=name[:200], order=max(order, 0))
            error = _apply_theory_upload(request, sub)
            sub.save()
            sub.tasks.set(request.POST.getlist('tasks'))
            if error:
                messages.error(request, f'Подтема «{sub.name}» добавлена, но теория не загружена: {error}')
                return redirect('subtopic_edit', subtopic_id=sub.id)
            messages.success(request, f'Подтема «{sub.name}» добавлена.')
            return redirect('topic_edit', topic_id=topic.id)
    return render(request, 'subtopic_form.html', {
        'topic': topic, 'course': topic.course, 'sub': None, 'selected_task_ids': set(),
        'all_tasks': _tasks_by_level_and_solved(Task.objects.filter(hidden=False).prefetch_related('tags')), 'all_tags': Tag.visible(),
    })


@staff_member_required
def subtopic_edit(request, subtopic_id):
    sub = get_object_or_404(Subtopic.objects.select_related('topic__course'), id=subtopic_id)
    if _subtopic_owned_or_none(request, sub) is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if name:
            sub.name = name[:200]
        try:
            sub.order = max(int(request.POST.get('order') or sub.order), 0)
        except ValueError:
            pass
        error = _apply_theory_upload(request, sub)
        sub.save()
        sub.tasks.set(request.POST.getlist('tasks'))
        if error:
            messages.error(request, f'Подтема сохранена, но теория не загружена: {error}')
            return redirect('subtopic_edit', subtopic_id=sub.id)
        messages.success(request, f'Подтема «{sub.name}» сохранена.')
        return redirect('topic_edit', topic_id=sub.topic_id)
    return render(request, 'subtopic_form.html', {
        'topic': sub.topic, 'course': sub.topic.course, 'sub': sub,
        'selected_task_ids': set(sub.tasks.values_list('id', flat=True)),
        'all_tasks': _tasks_by_level_and_solved(Task.objects.filter(hidden=False).prefetch_related('tags')), 'all_tags': Tag.visible(),
    })


@staff_member_required
def subtopic_delete(request, subtopic_id):
    sub = get_object_or_404(Subtopic.objects.select_related('topic__course'), id=subtopic_id)
    if _subtopic_owned_or_none(request, sub) is None:
        messages.error(request, 'Это не ваш курс.')
        return redirect('teacher_dashboard')
    topic_id = sub.topic_id
    if request.method == 'POST':
        sub.delete()
        messages.success(request, 'Подтема удалена.')
    return redirect('topic_edit', topic_id=topic_id)


@staff_member_required
def task_tags_list(request):
    """Полный список всех задач для управления тегами — доступен любому учителю,
    вне привязки к его классам или курсам."""
    restored = _restore_filters(request, 'task_tags_list')
    if restored:
        return restored
    tasks = _tasks_by_level_and_solved(Task.objects.filter(hidden=False).prefetch_related('tags'))

    level_filter = request.GET.get('level', '')
    if level_filter in ['A', 'B', 'C']:
        tasks = tasks.filter(level=level_filter)

    q = request.GET.get('q', '').strip()
    if q:
        tasks = tasks.filter(title__icontains=q)

    return render(request, 'task_tags_list.html', {
        'tasks': tasks, 'level_filter': level_filter, 'q': q,
    })


@staff_member_required
def task_tags_edit(request, task_id):
    """Старый адрес страницы тегов — теперь всё редактируется на одной странице задачи."""
    return redirect('task_edit', task_id=task_id)


def _clean_text(value):
    """Текст из формы: переносы строк браузера (\\r\\n) -> \\n."""
    return (value or '').replace('\r\n', '\n').replace('\r', '\n')


def _tests_from_post(post):
    """Тест-кейсы из формы: пары полей test_input/test_output (в том же порядке).
    Строку, где пусты и ввод, и вывод, пропускаем (пустой вывод сам по себе допустим —
    бывают задачи, где в каком-то случае ничего не нужно печатать)."""
    tests = []
    for inp, out in zip(post.getlist('test_input'), post.getlist('test_output')):
        inp, out = _clean_text(inp), _clean_text(out).strip()
        if inp.strip() or out:
            tests.append({'input': inp, 'output': out})
    return tests


TASK_TEXT_FIELDS = ['title', 'description', 'input_example', 'output_example',
                    'title_kk', 'description_kk', 'input_example_kk', 'output_example_kk', 'hint', 'hint_kk']
TASK_REQUIRED_FIELDS = {'title': 'Название', 'description': 'Условие',
                        'input_example': 'Пример ввода', 'output_example': 'Пример вывода'}
TASK_LEVELS = ('A', 'B', 'C')


def _task_form(request, task):
    """Общая форма задачи: создание (task ещё не сохранён) и редактирование.
    Условие, пример ввода/вывода, казахская версия, тесты для автопроверки, теги.
    Уровень выбирается только при создании — у существующей задачи его меняет админ
    (от уровня зависит коэффициент в лидерборде)."""
    is_new = task.pk is None

    if request.method == 'POST':
        values = {f: _clean_text(request.POST.get(f, '')) for f in TASK_TEXT_FIELDS}
        values['title'] = values['title'].strip()
        tests = _tests_from_post(request.POST)
        if task.pk and task.test_groups:      # олимпиадные тесты (с группами) формой не меняются
            tests = task.test_cases
        errors = [f'Поле «{label}» не может быть пустым.' for f, label in TASK_REQUIRED_FIELDS.items()
                  if not values[f].strip()]
        level = request.POST.get('level', '') if is_new else task.level
        if is_new and level not in TASK_LEVELS:
            errors.append('Выберите уровень задачи (A, B или C).')
        if len(tests) > MAX_TEST_CASES:
            errors.append(f'Не больше {MAX_TEST_CASES} тестов на задачу.')
        if values['title'] and Task.objects.filter(title=values['title']).exclude(pk=task.pk).exists():
            errors.append('Задача с таким названием уже есть.')

        if not errors:
            for f in TASK_TEXT_FIELDS:
                setattr(task, f, values[f])
            task.level = level
            task.test_cases = tests
            task.hidden = bool(request.POST.get('hidden'))
            task.save()
            task.tags.set(request.POST.getlist('tags'))
            new_tag_name = request.POST.get('new_tag', '').strip()
            if new_tag_name:
                tag, _ = Tag.objects.get_or_create(name=new_tag_name)
                task.tags.add(tag)
            if is_new:
                messages.success(request, f'Задача «{task.title}» создана. Тестов: {len(tests)}. '
                                          'Она уже есть в каталоге «Все задачи».')
            else:
                messages.success(request, f'Задача «{task.title}» сохранена. Тестов: {len(tests)}. '
                                          'Новые тесты применяются к следующим отправкам — старые оценки не меняются.')
            return redirect('task_edit', task_id=task.id)

        for e in errors:
            messages.error(request, e)
        form_values = dict(values, level=level)
        selected_tag_ids = {int(t) for t in request.POST.getlist('tags') if t.isdigit()}
    else:
        form_values = {f: getattr(task, f) for f in TASK_TEXT_FIELDS}
        form_values['level'] = task.level
        tests = list(task.test_cases or [])
        selected_tag_ids = set(task.tags.values_list('id', flat=True)) if not is_new else set()

    # Всегда показываем хотя бы 5 строк для тестов (пустые можно просто не заполнять).
    test_rows = tests + [{'input': '', 'output': ''}] * max(0, 5 - len(tests))

    return render(request, 'task_edit.html', {
        'task': task,
        'is_new': is_new,
        'v': form_values,
        'test_rows': test_rows,
        # олимпиадные теги видны только в самой олимпиадной задаче
        'all_tags': (Tag.objects.filter(Q(id__in=Tag.visible().values('id')) | Q(tasks=task)).distinct()
                     if task.pk else Tag.visible()),
        'selected_tag_ids': selected_tag_ids,
        'max_tests': MAX_TEST_CASES,
    })


@staff_member_required
def task_edit(request, task_id):
    """Редактирование задачи учителем (любой учитель, любая задача)."""
    return _task_form(request, get_object_or_404(Task, id=task_id))


@staff_member_required
def task_create(request):
    """Новая задача через форму — доступно любому учителю."""
    return _task_form(request, Task(level=''))


TASK_IMPORT_MAX_BYTES = 8 * 1024 * 1024  # 8 МБ JSON (олимпиадные тесты бывают большими)
TASK_IMPORT_MAX_TASKS = 200


def _parse_tasks_json(data, reuse_existing=False):
    """Проверка JSON для импорта задач. Принимает список задач (или одну задачу-объект).
    Возвращает (задачи, ошибки); если есть хоть одна ошибка — ничего не импортируем.
    reuse_existing=True (олимпиада): задача с уже существующим названием не ошибка — она берётся
    с сайта; тогда возвращается третьим элементом список таких задач."""
    def done(items, errors, existing=()):
        return (items, errors, list(existing)) if reuse_existing else (items, errors)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not data:
        return done([], ['Ожидается список задач: [ {...}, {...} ].'])
    if len(data) > TASK_IMPORT_MAX_TASKS:
        return done([], [f'За раз можно загрузить не больше {TASK_IMPORT_MAX_TASKS} задач.'])
    reused = []

    existing = set(Task.objects.values_list('title', flat=True))
    seen, items, errors = set(), [], []
    for i, raw in enumerate(data, 1):
        where = f'Задача №{i}'
        if not isinstance(raw, dict):
            errors.append(f'{where}: должна быть объектом {{...}}.'); continue
        item = {f: _clean_text(str(raw.get(f) or '')) for f in TASK_TEXT_FIELDS}
        item['title'] = item['title'].strip()
        if item['title']:
            where = f'Задача №{i} «{item["title"]}»'
        for f, label in TASK_REQUIRED_FIELDS.items():
            if not item[f].strip():
                errors.append(f'{where}: не заполнено поле «{f}» ({label}).')
        level = str(raw.get('level') or '').strip().upper()
        if level not in TASK_LEVELS:
            errors.append(f'{where}: поле «level» должно быть A, B или C.')
        item['level'] = level
        if item['title'] in existing and reuse_existing:
            old = Task.objects.get(title=item['title'])
            if not old.hidden:                  # обычная задача сайта — берём как есть
                reused.append(old)
                continue
            item['_update_id'] = old.id         # олимпиадная — обновим её из файла (исправленные условия, тесты)
            existing = existing - {item['title']}
        if item['title'] in existing:
            errors.append(f'{where}: задача с таким названием уже есть на сайте.')
        elif item['title'] in seen:
            errors.append(f'{where}: название повторяется в файле.')
        seen.add(item['title'])

        tags = raw.get('tags') or []
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            errors.append(f'{where}: «tags» — список названий тегов, например ["if/else"].'); tags = []
        item['tags'] = [t.strip() for t in tags if t.strip()]

        tests = raw.get('test_cases') or []
        clean_tests = []
        if not isinstance(tests, list):
            errors.append(f'{where}: «test_cases» — список вида [{{"input": "...", "output": "..."}}].')
        else:
            for j, t in enumerate(tests, 1):
                if not isinstance(t, dict) or 'input' not in t or 'output' not in t:
                    errors.append(f'{where}: тест №{j} должен содержать "input" и "output".'); continue
                ct = {'input': _clean_text(str(t['input'])), 'output': _clean_text(str(t['output'])).strip()}
                if 'group' in t:
                    if not isinstance(t['group'], int) or not 0 <= t['group'] <= 10:
                        errors.append(f'{where}: тест №{j}: «group» — номер группы 0..10 (0 — пример без баллов).')
                    else:
                        ct['group'] = t['group']
                clean_tests.append(ct)
            if len(clean_tests) > MAX_TEST_CASES:
                errors.append(f'{where}: не больше {MAX_TEST_CASES} тестов.')
        item['test_cases'] = clean_tests
        item['hidden'] = bool(raw.get('hidden'))
        groups = raw.get('test_groups') or []
        if not isinstance(groups, list) or not all(isinstance(p, int) and 0 <= p <= 1000 for p in groups) or len(groups) > 10:
            errors.append(f'{where}: «test_groups» — баллы групп, например [20, 50, 30].'); groups = []
        elif groups:
            used = {c.get('group') for c in clean_tests if c.get('group')}
            missing = [n for n in range(1, len(groups) + 1) if n not in used]
            if missing:
                errors.append(f'{where}: нет тестов для группы ' + ', '.join(map(str, missing)) + '.')
        item['test_groups'] = groups
        limit = raw.get('time_limit', 1)
        if not isinstance(limit, int) or not 1 <= limit <= 5:
            errors.append(f'{where}: «time_limit» — от 1 до 5 секунд.'); limit = 1
        item['time_limit'] = limit
        for key in ('group_notes', 'group_notes_kk'):
            notes = raw.get(key) or []
            if not isinstance(notes, list) or not all(isinstance(x, str) for x in notes):
                errors.append(f'{where}: «{key}» — список строк, по одной на группу.'); notes = []
            item[key] = [x.strip() for x in notes]
        examples = raw.get('examples') or []
        if not isinstance(examples, list) or not all(isinstance(e, dict) and 'input' in e and 'output' in e for e in examples):
            errors.append(f'{where}: «examples» — список {{"input", "output", "note"}}.'); examples = []
        item['examples'] = [{'input': _clean_text(str(e['input'])), 'output': _clean_text(str(e['output'])),
                             'note': str(e.get('note') or ''), 'note_kk': str(e.get('note_kk') or '')} for e in examples]
        items.append(item)
    return done(items, errors, reused)


@staff_member_required
def task_import(request):
    """Импорт задач из JSON (файлом или вставкой текста) — доступно любому учителю.
    Всё или ничего: при любой ошибке ни одна задача не создаётся."""
    pasted = ''
    if request.method == 'POST':
        upload = request.FILES.get('json_file')
        pasted = request.POST.get('json_text', '')
        raw = None
        if upload:
            if upload.size > TASK_IMPORT_MAX_BYTES:
                messages.error(request, 'Файл слишком большой (максимум 8 МБ).')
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
                items, errors = _parse_tasks_json(data)
                if errors:
                    for e in errors[:30]:
                        messages.error(request, e)
                    if len(errors) > 30:
                        messages.error(request, f'…и ещё ошибок: {len(errors) - 30}.')
                    messages.warning(request, 'Ничего не импортировано — исправьте ошибки и загрузите снова.')
                else:
                    hide_all = bool(request.POST.get('hidden'))
                    with transaction.atomic():
                        for item in items:
                            item['hidden'] = item['hidden'] or hide_all
                            task = Task.objects.create(**{k: v for k, v in item.items() if k != 'tags'})
                            for name in item['tags']:
                                tag, _ = Tag.objects.get_or_create(name=name)
                                task.tags.add(tag)
                    with_tests = sum(1 for it in items if it['test_cases'])
                    messages.success(request, f'Импортировано задач: {len(items)} (с тестами: {with_tests}).')
                    return redirect('task_tags_list')

    return render(request, 'task_import.html', {
        'pasted': pasted, 'max_tasks': TASK_IMPORT_MAX_TASKS, 'max_tests': MAX_TEST_CASES,
    })


def _managed_classes(user):
    """Классы, учеников которых этот пользователь может видеть и редактировать:
    для учителя — только его классы (Teacher.classes), для админа — None (все)."""
    if user.is_superuser:
        return None
    teacher = Teacher.objects.filter(user=user).first()
    return None if teacher is None else teacher.class_list()


def _managed_student_or_none(request, student_id):
    student = get_object_or_404(Student, id=student_id)
    classes = _managed_classes(request.user)
    if classes is not None and student.school_class not in classes:
        return None
    return student


def _student_form_classes(request):
    """Классы для выбора в форме ученика: у учителя — список его классов (select),
    у админа — None (свободный ввод)."""
    classes = _managed_classes(request.user)
    if classes is None:
        return None
    return sorted(set(classes))


@staff_member_required
def student_list(request):
    from .moderation_views import release_expired_blocks
    release_expired_blocks()
    """Ученики для редактирования: учитель видит только свои классы, админ — всех."""
    restored = _restore_filters(request, 'student_list')
    if restored:
        return restored
    classes = _managed_classes(request.user)
    students = Student.objects.select_related('user', 'custom_avatar')
    if classes is not None:
        students = students.filter(school_class__in=classes)

    class_filter = normalize_school_class(request.GET.get('class', ''))
    if class_filter:
        students = students.filter(school_class=class_filter)

    q = request.GET.get('q', '').strip()
    if q:
        students = students.filter(Q(full_name__icontains=q) | Q(user__username__icontains=q))

    if classes is not None:
        all_classes = sorted(set(classes))
    else:
        all_classes = Student.objects.order_by('school_class').values_list('school_class', flat=True).distinct()

    from .names import sort_students
    return render(request, 'student_list.html', {
        'students': sort_students(students, by_class=True), 'all_classes': all_classes, 'class_filter': class_filter, 'q': q,
        'my_classes': classes,
    })


@staff_member_required
def student_create(request):
    """Добавление нового ученика (логин, пароль, имя, класс). Учитель — только в свои классы."""
    form_classes = _student_form_classes(request)
    if form_classes == []:
        messages.error(request, 'Вам пока не назначены классы — обратитесь к администратору.')
        return redirect('student_list')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        full_name = request.POST.get('full_name', '').strip()
        school_class = normalize_school_class(request.POST.get('school_class', ''))

        if not username or not password or not full_name or not school_class:
            messages.error(request, 'Заполните логин, пароль, имя и класс.')
        elif form_classes is not None and school_class not in form_classes:
            messages.error(request, 'Можно добавлять учеников только в свои классы.')
        elif User.objects.filter(username=username).exists():
            messages.error(request, 'Этот логин уже занят.')
        else:
            user = User.objects.create_user(username=username, password=password)
            Student.objects.create(user=user, full_name=full_name, school_class=school_class)
            messages.success(request, f'Ученик «{full_name}» добавлен.')
            return redirect('student_list')

    return render(request, 'student_form.html', {'mode': 'create', 'form_classes': form_classes})


@staff_member_required
def student_edit(request, student_id):
    """Изменение логина, пароля, имени и класса ученика — только ученики своих классов."""
    student = _managed_student_or_none(request, student_id)
    if student is None:
        messages.error(request, 'Это ученик не вашего класса.')
        return redirect('student_list')
    form_classes = _student_form_classes(request)

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        full_name = request.POST.get('full_name', '').strip()
        school_class = normalize_school_class(request.POST.get('school_class', ''))

        if not username or not full_name or not school_class:
            messages.error(request, 'Заполните логин, имя и класс.')
        elif form_classes is not None and school_class not in form_classes:
            messages.error(request, 'Можно переводить ученика только в свои классы.')
        elif User.objects.filter(username=username).exclude(id=student.user_id).exists():
            messages.error(request, 'Этот логин уже занят другим пользователем.')
        else:
            student.user.username = username
            if password:
                student.user.set_password(password)
            student.user.save()
            student.full_name = full_name
            student.school_class = school_class
            student.save()
            messages.success(request, 'Данные ученика обновлены.')
            return redirect('student_list')

    return render(request, 'student_form.html', {'mode': 'edit', 'student': student, 'form_classes': form_classes})


@staff_member_required
def student_delete(request, student_id):
    """Удаление ученика вместе с его аккаунтом и решениями — только ученики своих классов."""
    student = _managed_student_or_none(request, student_id)
    if student is None:
        messages.error(request, 'Это ученик не вашего класса.')
        return redirect('student_list')
    if request.method == 'POST':
        name = student.full_name
        student.user.delete()  # каскадом удаляет Student и его Submission
        messages.success(request, f'Ученик «{name}» удалён.')
    return redirect('student_list')


@staff_member_required
def student_avatar_remove(request, student_id):
    """Учитель убирает чужое неподходящее фото из «своего аватара» ученика (покупка остаётся — загрузит другое)."""
    from .models import CustomAvatar
    student = _managed_student_or_none(request, student_id)
    if student is None:
        messages.error(request, 'Это ученик не вашего класса.')
        return redirect('student_list')
    if request.method == 'POST':
        CustomAvatar.objects.filter(student=student).delete()
        if student.avatar.startswith('u'):
            student.avatar = ''
            student.save(update_fields=['avatar'])
        messages.success(request, f'Фото аватара «{student.full_name}» убрано.')
    return redirect(request.META.get('HTTP_REFERER') or 'student_list')


@guest_ok
def topic_video(request, topic_id):
    """Отдельная страница с видеоуроком темы — открывается по клику с страницы курса,
    чтобы само видео не занимало много места в списке задач."""
    topic = get_object_or_404(Topic, id=topic_id)
    course = topic.course
    if not _course_open_for(request.user, course):
        messages.warning(request, 'Этот курс пока недоступен.')
        return redirect('courses')
    if not topic.theory_video_url:
        messages.info(request, 'Для этой темы видеоурок пока не добавлен.')
        return redirect('course_detail', course_id=course.id)

    return render(request, 'topic_video.html', {'topic': topic, 'course': course})


def _pending_queue(user):
    """Очередь решений на проверку для этого учителя (только его классы; админ — все),
    в том же порядке, что и в кабинете преподавателя: сначала самые давние."""
    teacher = None if user.is_superuser else Teacher.objects.filter(user=user).first()
    pending = Submission.objects.filter(status='TESTING')
    if teacher is not None:
        pending = pending.filter(student__school_class__in=teacher.class_list())
    return pending.order_by('updated_at')


ERROR_PREVIEWS = {'404': '404.html', '500': '500.html', '403': '403.html', '400': '400.html', 'csrf': '403_csrf.html'}


@staff_member_required
def error_preview(request, kind=''):
    """Только для админа: посмотреть страницы ошибок и окна «сайт не отвечает», пока сайт работает."""
    if not request.user.is_superuser:
        raise Http404
    if kind in ERROR_PREVIEWS:
        return render(request, ERROR_PREVIEWS[kind], {'request_path': '/пример/несуществующей/страницы/'})
    return render(request, 'error_preview.html', {'kinds': [('404', '🧑‍🚀', 'Страница не найдена'), ('500', '🤖', 'Ошибка сервера'),
                                                            ('403', '😼', 'Нет доступа'), ('400', '🧩', 'Неверный запрос'),
                                                            ('csrf', '⏳', 'Страница устарела')]})


@staff_member_required
def teacher_dashboard(request):
    """Кабинет преподавателя: очередь на проверку и последние проверенные."""
    teacher = None if request.user.is_superuser else Teacher.objects.filter(user=request.user).first()

    pending_submissions = Submission.objects.filter(status='TESTING')
    graded_submissions = Submission.objects.filter(status='DONE')
    my_courses = Course.objects.all()

    if teacher is not None:
        # Учитель видит только очередь и статистику по своим классам и курсам.
        class_list = teacher.class_list()
        pending_submissions = pending_submissions.filter(student__school_class__in=class_list)
        graded_submissions = graded_submissions.filter(student__school_class__in=class_list)
        my_courses = teacher.courses.all()

    pending_submissions = pending_submissions.order_by('updated_at')
    graded_submissions = graded_submissions.order_by('-updated_at')[:20]

    from .duels import duels_mode
    context = {
        'pending_submissions': pending_submissions,
        'graded_submissions': graded_submissions,
        'teacher': teacher,
        'my_courses': my_courses,
    }
    context['duels_mode'] = duels_mode()
    return render(request, 'teacher_dashboard.html', context)


@staff_member_required
def grade_submission(request, submission_id):
    """Страница проверки конкретного решения."""
    submission = get_object_or_404(Submission, id=submission_id)
    # Откуда пришли (например, со страницы «Подозрительные») — туда и вернёмся после сохранения.
    back = request.POST.get('back') or request.GET.get('back') or ''
    if not (back.startswith('/') and not back.startswith('//') and '\\' not in back):
        back = ''

    # Учитель проверяет только заявки своих классов — чужие ему недоступны.
    if not request.user.is_superuser:
        teacher = Teacher.objects.filter(user=request.user).first()
        if teacher is not None and submission.student.school_class not in teacher.class_list():
            messages.error(request, 'Это не ваш класс — проверка недоступна.')
            return redirect('teacher_dashboard')

    # Оцениваем самую свежую ещё не проверенную попытку; если все уже проверены —
    # последнюю (повторная проверка/исправление оценки).
    grading_attempt = (
        submission.attempts.filter(score__isnull=True).order_by('-number').first()
        or submission.attempts.order_by('-number').first()
    )

    if request.method == 'POST':
        try:
            score = max(0, min(10, int(request.POST.get('score', ''))))
        except (TypeError, ValueError):
            messages.error(request, 'Оценка должна быть числом от 0 до 10.')
            from urllib.parse import quote
            return redirect(reverse('grade_submission', args=[submission.id]) + (f'?back={quote(back)}' if back else ''))
        comment = request.POST.get('comment', '')

        if grading_attempt is None:
            # Старая отправка без истории попыток — заводим попытку из текущего кода.
            grading_attempt = Attempt.objects.create(
                submission=submission, number=1, code=submission.code or '',
                submitted_at=submission.last_submitted_at or submission.updated_at,
            )
        grading_attempt.score = score
        grading_attempt.teacher_comment = comment
        grading_attempt.auto_graded = False  # учитель поставил/исправил оценку вручную
        grading_attempt.graded_at = timezone.now()
        grading_attempt.save()

        # Итоговая оценка по задаче = максимум среди всех проверенных попыток.
        final_score = submission.recalc_final_score()
        from . import quarters as _quarters
        _quarters.invalidate()
        submission.teacher_comment = comment
        submission.status = 'DONE'
        submission.save()

        messages.success(
            request,
            f'Оценка {score}/10 за попытку #{grading_attempt.number} сохранена. '
            f'Итоговая оценка (лучшая из попыток): {final_score}/10.'
        )

        # Кнопка "Проверить следующего": сохраняем и сразу открываем следующее решение
        # из очереди (текущее уже DONE, поэтому в очередь не попадает).
        if request.POST.get('next'):
            next_submission = _pending_queue(request.user).first()
            if next_submission is not None:
                return redirect('grade_submission', submission_id=next_submission.id)
            messages.info(request, 'Очередь проверки пуста — все решения проверены.')
        return redirect(back or 'teacher_dashboard')

    # Подстраховка: если автотесты ещё не бегали для этой отправки (например, решение
    # существует с тех пор, как эта функция появилась) — прогоняем прямо сейчас,
    # перед тем как показать страницу учителю.
    if submission.task.test_cases and _autotest_is_stale(submission):
        _refresh_autotests(submission)

    from .ai_signals import for_submission
    return render(request, 'grade_submission.html', {
        'ai_reasons': for_submission(submission) if submission.code else [], 'back': back,
        'submission': submission,
        'grading_attempt': grading_attempt,
        'attempts': submission.attempts.all(),
        # Сколько решений в очереди останется после этого (без текущего).
        'queue_left': _pending_queue(request.user).exclude(id=submission.id).count(),
    })

def web_manifest(request):
    """Манифест веб-приложения: иконка и название при добавлении сайта на экран телефона."""
    from django.templatetags.static import static
    data = {
        'name': 'Pifagor Contest',
        'short_name': 'Pifagor',
        'description': 'Задачи по программированию, курсы и экзамены школы Pifagor',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'background_color': '#ffffff',
        'theme_color': '#1a1a4b',
        'icons': [
            {'src': static('icons/icon-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('icons/icon-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('icons/icon-maskable-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
    }
    return HttpResponse(json.dumps(data, ensure_ascii=False), content_type='application/manifest+json')


def favicon(request):
    from django.templatetags.static import static
    return redirect(static('icons/favicon.ico'))


GRANT_MAX = 10000   # сколько монет учитель может выдать ученику за один раз (награда за идею — до 10 000)


@staff_member_required
def student_coins(request, student_id):
    """Учитель выдаёт монеты любому ученику сайта (1–10 000 за раз), с причиной. Ученик видит уведомление."""
    import uuid
    from . import coins as coin_module
    from .models import CoinTransaction, StudentNotice
    student = get_object_or_404(Student, id=student_id)
    if request.method == 'POST':
        try:
            amount = int(request.POST.get('amount', ''))
        except ValueError:
            amount = 0
        reason = (request.POST.get('reason') or '').strip()[:120]
        if not 1 <= amount <= GRANT_MAX:
            messages.error(request, f'Можно выдать от 1 до {GRANT_MAX:,} монет за раз.'.replace(',', ' '))
        else:
            teacher = getattr(request.user, 'teacher', None)
            who = teacher.full_name if teacher else request.user.get_full_name() or request.user.username
            CoinTransaction.objects.create(
                student=student, key=f'grant:{uuid.uuid4().hex[:16]}', kind='grant', amount=amount,
                at=timezone.now(), note=(reason or 'Награда от учителя') + f' — {who}')
            StudentNotice.objects.create(
                student=student,
                text=f'Учитель {who} подарил тебе {amount} монет' + (f': {reason}' if reason else '!'),
                text_kk=f'Мұғалім {who} саған {amount} тиын сыйлады' + (f': {reason}' if reason else '!'))
            messages.success(request, f'{student.full_name}: +{amount} монет.')
            return redirect('student_coins', student_id=student.id)
    grants = student.coin_transactions.filter(kind='grant').order_by('-at')[:20]
    return render(request, 'student_coins.html', {
        'student': student, 'balance': coin_module.balance(student), 'grants': grants, 'max': GRANT_MAX,
    })


@staff_member_required
def coin_grant_search(request):
    """«Выдать монеты»: учитель находит любого ученика сайта (по имени, логину или классу)."""
    from django.db.models import Q
    q = (request.GET.get('q') or '').strip()
    found = []
    if len(q) >= 2:
        f = Q(full_name__icontains=q) | Q(user__username__icontains=q) | Q(school_class__iexact=q.upper())
        found = list(Student.objects.filter(f).select_related('user').order_by('school_class', 'full_name')[:60])
    return render(request, 'coin_grant_search.html', {'q': q, 'found': found, 'max': GRANT_MAX})


@login_required
def avatar_upload(request):
    """«Свой аватар»: ученик (после покупки за 2500 монет) загружает своё фото — оно обрезается до круга."""
    from . import avatars as avatar_module
    from .models import CustomAvatar
    student = get_object_or_404(Student, user=request.user)
    kk = _get_content_lang(request) == 'kk'
    if not avatar_module.has_own(student):
        return redirect('shop')
    if request.method == 'POST':
        f = request.FILES.get('photo')
        if request.POST.get('remove'):
            CustomAvatar.objects.filter(student=student).delete()
            if student.avatar.startswith('u'):
                student.avatar = ''
                student.save(update_fields=['avatar'])
            messages.info(request, 'Сурет өшірілді.' if kk else 'Фото удалено.')
            return redirect('avatar_upload')
        if f is None:
            messages.error(request, 'Файлды таңдаңыз.' if kk else 'Выберите файл с фото.')
            return redirect('avatar_upload')
        try:
            data = avatar_module.process_upload(f)
        except ValueError as e:
            msg = {'big': ('Файл тым үлкен (6 МБ-қа дейін).', 'Файл слишком большой (до 6 МБ).'),
                   'small': ('Сурет тым кішкентай.', 'Фото слишком маленькое.')}.get(
                str(e), ('Бұл сурет емес немесе ашылмады. JPG/PNG/WEBP жүктеңіз.', 'Не получилось открыть фото. Загрузите JPG, PNG или WEBP.'))
            messages.error(request, msg[0] if kk else msg[1])
            return redirect('avatar_upload')
        ca, created = CustomAvatar.objects.get_or_create(student=student, defaults={'data': data})
        if not created:
            ca.data = data
            ca.version += 1
            ca.save()
        student.refresh_from_db()
        student.avatar = f'u{student.id}.{ca.version}'
        student.save(update_fields=['avatar'])
        messages.success(request, 'Аватар жаңартылды!' if kk else 'Аватар обновлён и уже стоит в профиле!')
        return redirect('profile')
    key = avatar_module.custom_key(student)
    return render(request, 'avatar_upload.html', {'student': student, 'img': avatar_module.custom_url(key) or '', 'on': student.avatar == key and bool(key)})


@login_required
def custom_avatar_img(request, sid, ver):
    """Картинка своего аватара. Версия в адресе — для кеша браузера."""
    from .models import CustomAvatar
    ca = CustomAvatar.objects.filter(student_id=sid).only('data').first()
    if ca is None:
        raise Http404
    r = HttpResponse(bytes(ca.data), content_type='image/webp')
    r['Cache-Control'] = 'private, max-age=31536000, immutable'
    return r


# ---------------------------------------------------------------- управление магазином (админ)
def _super_required(view):
    from django.contrib.auth.decorators import user_passes_test
    return login_required(user_passes_test(lambda u: u.is_active and u.is_superuser, login_url='/')(view))


@_super_required
def shop_admin(request):
    """Админ: цены, названия, скрытие аватаров и баннеров; добавление и удаление своих аватаров."""
    from . import avatars as avatar_module, banners as banner_module, shop_items
    from .models import ShopItem

    def price_of(v, default=None):
        try:
            n = int(str(v).strip())
        except (TypeError, ValueError):
            return default
        return n if 0 <= n <= 100000 else default

    if request.method == 'POST':
        act = request.POST.get('action')
        kind, key = request.POST.get('kind', ''), request.POST.get('key', '').strip()
        if act == 'add_avatar':
            ru = request.POST.get('ru', '').strip()[:60]
            price = price_of(request.POST.get('price'))
            f = request.FILES.get('photo')
            if not ru or price is None or f is None:
                messages.error(request, 'Укажите название, цену и выберите картинку.')
                return redirect('shop_admin')
            try:
                data = avatar_module.process_upload(f)
            except ValueError:
                messages.error(request, 'Не получилось открыть картинку (JPG, PNG или WEBP до 6 МБ).')
                return redirect('shop_admin')
            it = ShopItem.objects.create(kind='avatar', key='x_tmp', price=price, ru=ru, kk=request.POST.get('kk', '').strip()[:60] or ru, image=data)
            it.key = f'x{it.id}'
            it.save(update_fields=['key'])
            messages.success(request, f'Аватар «{ru}» добавлен в магазин за {price} монет.')
        elif act == 'save' and kind in ('avatar', 'banner') and key:
            base = (avatar_module.BY_KEY.get(key) if kind == 'avatar' else banner_module.CATALOG.get(key))
            added = kind == 'avatar' and key.startswith('x') and ShopItem.objects.filter(kind='avatar', key=key).exists()
            if base is None and not added and key != avatar_module.OWN:
                messages.error(request, 'Такого товара нет.')
                return redirect('shop_admin')
            paid = key == avatar_module.OWN or added or (base or {}).get('kind') == 'paid'
            it, _ = ShopItem.objects.get_or_create(kind=kind, key=key)
            if paid:
                it.price = price_of(request.POST.get('price'), it.price)
                it.hidden = bool(request.POST.get('hidden')) and key != avatar_module.OWN
            ru, kk = request.POST.get('ru', '').strip()[:60], request.POST.get('kk', '').strip()[:60]
            it.ru = '' if key == avatar_module.OWN or (base and ru == base.get('ru')) else ru
            it.kk = '' if key == avatar_module.OWN or (base and kk == base.get('kk')) else kk
            if paid and it.price == (base.get('price') if base else avatar_module.OWN_PRICE):
                it.price = None
            if not added and it.price is None and not it.hidden and not it.ru and not it.kk:
                it.delete()
            else:
                it.save()
            messages.success(request, 'Сохранено.')
        elif act == 'reset' and kind in ('avatar', 'banner'):
            ShopItem.objects.filter(kind=kind, key=key).exclude(key__startswith='x').delete()
            messages.info(request, 'Возвращены стандартные значения.')
        elif act == 'delete' and kind == 'avatar' and key.startswith('x'):
            ShopItem.objects.filter(kind='avatar', key=key).delete()
            messages.info(request, 'Аватар удалён из магазина. У тех, кто его купил, он заменится на стандартный.')
        shop_items.invalidate()
        return redirect('shop_admin')

    over = shop_items.rows('avatar')
    avatars_rows = []
    for a in avatar_module.catalog():
        avatars_rows.append(dict(a, img=avatar_module.img_url(a), base=avatar_module.BY_KEY.get(a['key']),
                                 over=a['key'] in over and not a.get('added'), can_edit_price=a['kind'] == 'paid'))
    own = dict(key=avatar_module.OWN, kind='paid', price=avatar_module.own_price(), ru='Свой аватар (загрузка своего фото)', kk='',
               img='', hidden=False, own=True, base=dict(price=avatar_module.OWN_PRICE), over=avatar_module.OWN in over, can_edit_price=True)
    bover = shop_items.rows('banner')
    banner_rows = []
    for key, b in banner_module.catalog().items():
        banner_rows.append(dict(b, key=key, base=banner_module.CATALOG[key], over=key in bover, can_edit_price=b['kind'] == 'paid'))
    return render(request, 'shop_admin.html', {'avatars': [own] + avatars_rows, 'banners': banner_rows})


@login_required
def shop_item_img(request, key, ver):
    """Картинка аватара, добавленного админом."""
    from .models import ShopItem
    it = ShopItem.objects.filter(kind='avatar', key=key).only('image').first()
    if it is None or not it.image:
        raise Http404
    r = HttpResponse(bytes(it.image), content_type='image/webp')
    r['Cache-Control'] = 'private, max-age=31536000, immutable'
    return r


@staff_member_required
def teacher_my_classes(request):
    """Учитель сам выбирает, каким классам преподаёт: от этого зависят его ученики, аналитика, игры, СОР/СОЧ."""
    from .models import normalize_school_class
    from .quarters import grade_of
    teacher = Teacher.objects.filter(user=request.user).first()
    if teacher is None:
        messages.info(request, 'У вашей учётной записи нет профиля учителя — вы видите все классы.')
        return redirect('teacher_dashboard')
    known = {c for c in Student.objects.values_list('school_class', flat=True) if c}
    for t in Teacher.objects.exclude(classes=''):
        known.update(t.class_list())
    if request.method == 'POST':
        chosen = [normalize_school_class(c) for c in request.POST.getlist('classes')]
        extra = [normalize_school_class(c) for c in (request.POST.get('extra') or '').replace(';', ',').split(',')]
        picked = [c for c in dict.fromkeys(chosen + extra) if c and len(c) <= 10]
        teacher.classes = ', '.join(picked)
        teacher.save()
        messages.success(request, 'Классы сохранены: ' + (teacher.classes or 'нет классов') + '.')
        return redirect('teacher_dashboard')
    mine = set(teacher.class_list())
    known |= mine

    def key(c):
        g = grade_of(c)
        return (int(g) if g.isdigit() else 99, c)
    counts = {}
    for c in Student.objects.values_list('school_class', flat=True):
        counts[c] = counts.get(c, 0) + 1
    classes = [{'name': c, 'on': c in mine, 'n': counts.get(c, 0)} for c in sorted(known, key=key)]
    return render(request, 'teacher_my_classes.html', {'classes': classes, 'teacher': teacher})
