# -*- coding: utf-8 -*-
"""Новый дизайн («рабочий стол»): кому он включён, главный экран, обои, настройки дизайна.
Кому показывать — SiteSettings.new_design: off / admin / staff / all. Выключили — сайт сразу выглядит как раньше."""
import json
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import walls
from .guest import guest_ok, me
from .models import Attempt, Exam, SiteSettings, Student, Submission, Tag, Task

# Страницы, где экран занят игрой: нижняя панель там мешает
NO_DOCK = {'room_play', 'room_enter', 'office_play', 'island_play', 'island_control', 'duel_match', 'codegame_play',
           'exam_run', 'exam_task', 'scratch_level', 'recap'}


def enabled(user):
    if user is None:
        return False
    if not user.is_authenticated:                  # гость видит новый дизайн, когда он включён всем
        s = SiteSettings.get()
        return s.guest_open and s.new_design == 'all'
    mode = SiteSettings.get().new_design
    return mode == 'all' or (mode == 'staff' and user.is_staff) or (mode in ('admin', 'staff') and user.is_superuser)


# id: русское название, казахское, значок Bootstrap, два цвета, имя адреса
APPS = {
    'tasks': ('Задачи', 'Есептер', 'code-square', '#4aa3ff', '#1459ba', 'all_tasks'),
    'courses': ('Курсы', 'Курстар', 'mortarboard-fill', '#2fc67a', '#00793a', 'courses'),
    'exams': ('СОР и СОЧ', 'БЖБ және ТЖБ', 'stopwatch-fill', '#ff7a8a', '#c2204a', 'exam_list'),
    'rating': ('Лидерборд', 'Рейтинг', 'trophy-fill', '#ffc94a', '#e08a00', 'leaderboard'),
    'games': ('Игры', 'Ойындар', 'controller', '#a98bff', '#6236d6', 'codegames'),
    'tgames': ('Игры', 'Ойындар', 'controller', '#a98bff', '#6236d6', 'games_hub'),
    'news': ('Новости', 'Жаңалықтар', 'newspaper', '#ff8a5c', '#d9432f', 'news_list'),
    'shop': ('Магазин', 'Дүкен', 'bag-fill', '#ff9f45', '#dd5f00', 'shop'),
    'startups': ('Стартапы', 'Стартаптар', 'rocket-takeoff-fill', '#5c7cff', '#2a35b8', 'startups'),
    'workshop': ('Мастерская игр', 'Ойын шеберханасы', 'tools', '#8bc34a', '#4a8417', 'workshop'),
    'olymp': ('Олимпиада', 'Олимпиада', 'award-fill', '#38c9d6', '#0b7f95', 'olympiad_list'),
    'hall': ('Зал славы', 'Даңқ залы', 'star-fill', '#ffd34d', '#c98400', 'hall_of_fame'),
    'people': ('Ученики', 'Оқушылар', 'people-fill', '#4aa3ff', '#1459ba', 'people'),
    'profile': ('Профиль', 'Профиль', 'person-fill', '#7d8bb8', '#3c4877', 'profile'),
    'advent': ('Адвент', 'Адвент', 'gift-fill', '#ff5f5f', '#a3162a', 'advent'),
    'recap': ('Рекап 2026', '2026 қорытындысы', 'film', '#f472b6', '#9d2bb5', 'recap'),
    'sql': ('SQL', 'SQL', 'database-fill', '#4aa3ff', '#0e3f94', ''),
    'gamegen': ('Game Generator', 'Game Generator', 'joystick', '#7ed957', '#2f7d1f', 'gamegen'),
    'cabinet': ('Кабинет', 'Кабинет', 'briefcase-fill', '#ffc94a', '#e08a00', 'teacher_dashboard'),
    'students': ('Ученики', 'Оқушылар', 'people-fill', '#4aa3ff', '#1459ba', 'student_list'),
    'activity': ('Активность', 'Белсенділік', 'graph-up-arrow', '#38c9d6', '#0b7f95', 'student_activity'),
    'suspicious': ('Подозрительные', 'Күдікті шешімдер', 'shield-exclamation', '#ff7a8a', '#c2204a', 'suspicious_students'),
    'videos': ('Видеоуроки', 'Бейнесабақтар', 'play-btn-fill', '#ff8a5c', '#d4380d', 'videos'),
    'mcp': ('ИИ-помощник', 'ЖИ көмекшісі', 'robot', '#a98bff', '#6236d6', 'mcp_settings'),
    'stats': ('Аналитика', 'Аналитика', 'bar-chart-fill', '#5c7cff', '#2a35b8', 'admin_dashboard'),
    'shopadm': ('Товары магазина', 'Дүкен тауарлары', 'bag-fill', '#ff9f45', '#dd5f00', 'shop_admin'),
    'costs': ('Расходы на ИИ', 'ЖИ шығыны', 'cpu-fill', '#a98bff', '#6236d6', 'ai_status'),
    'design': ('Дизайн сайта', 'Сайт дизайны', 'palette-fill', '#7d8bb8', '#3c4877', 'design_settings'),
}


GUEST_OPEN = {'tasks', 'courses', 'workshop', 'shop', 'startups', 'gamegen'}       # остальное гостю — после входа (значок замка)


def app(key, lang='ru', dot=0):
    a = APPS[key]
    return {'id': key, 'title': a[1] if lang == 'kk' else a[0], 'icon': a[2], 'c1': a[3], 'c2': a[4], 'name': a[5],
            'url': reverse(a[5]) if a[5] else '', 'dot': dot}


def current(path, user, lang):
    """Раздел, которому принадлежит страница: значок и название в шапке окна."""
    if path == '/':
        return None
    extra = {'/task/': 'tasks', '/teacher/tasks/': 'tasks', '/teacher/': 'cabinet', '/analytics/': 'stats', '/duels/': 'games', '/challenge/': 'advent',
             '/scratch/': 'games', '/olympiads/': 'olymp', '/wallpaper/': 'shop', '/republic-day/': 'tasks'}
    urls = {reverse(a[5]): k for k, a in APPS.items() if a[5]}
    urls.update(extra)
    best = max((u for u in urls if path.startswith(u)), key=len, default='')
    return app(urls[best], lang) if best else {'title': 'Pifagor Информатика', 'icon': 'window', 'c1': '#7d8bb8', 'c2': '#3c4877'}


def menus(user, lang, news_dot=0):
    """(главные, «Ещё», нижняя панель, панель телефона) — по роли."""
    if user.is_superuser:
        main = ['stats', 'cabinet', 'students', 'exams', 'suspicious', 'tasks', 'courses', 'shopadm', 'design']
        more = ['activity', 'costs', 'rating', 'tgames', 'olymp', 'news', 'workshop', 'startups', 'videos', 'mcp', 'recap', 'hall', 'sql', 'gamegen']
        dock, phone = ['stats', 'cabinet', 'students', 'exams', 'suspicious', 'tasks', 'courses', 'rating'], ['cabinet', 'students', 'exams', 'tasks']
    elif user.is_staff:
        main = ['cabinet', 'students', 'exams', 'activity', 'tasks', 'courses', 'rating', 'tgames']
        more = ['suspicious', 'olymp', 'news', 'workshop', 'startups', 'videos', 'mcp', 'recap', 'hall', 'sql', 'gamegen']
        dock, phone = ['cabinet', 'students', 'exams', 'activity', 'tasks', 'courses', 'rating', 'tgames'], ['cabinet', 'students', 'exams', 'tasks']
    elif not user.is_authenticated:
        main = ['tasks', 'courses', 'gamegen', 'workshop', 'startups', 'shop', 'exams', 'rating', 'games']
        more, dock, phone = ['sql'], ['tasks', 'courses', 'gamegen', 'workshop', 'startups', 'shop'], ['tasks', 'courses', 'workshop', 'shop']
    else:
        main = ['tasks', 'courses', 'exams', 'rating', 'games', 'gamegen', 'startups', 'shop', 'news', 'people']
        more = ['workshop', 'olymp', 'hall', 'profile', 'advent', 'recap', 'sql']
        dock, phone = ['tasks', 'courses', 'exams', 'rating', 'games', 'gamegen', 'startups', 'shop', 'news'], ['tasks', 'courses', 'rating', 'games']
    from .context_processors import new_year
    if not new_year(None)['new_year']:
        more = [k for k in more if k not in ('advent', 'recap')]
    guest = not user.is_authenticated
    dots = {'news': news_dot}
    if not guest and not user.is_staff:
        from .models import Follow
        dots['people'] = 1 if Follow.objects.filter(target__user=user, seen=False).exists() else 0
    f = lambda keys: [dict(app(k, lang, dots.get(k, 0)), lock=guest and k not in GUEST_OPEN and bool(APPS[k][5])) for k in keys]
    main, more, dock, phone = f(main), f(more), f(dock), f(phone)
    for a in phone:                                  # на узкой панели телефона — короткое название
        if a['id'] == 'workshop':
            a['title'] = 'Ойындар' if lang == 'kk' else 'Игры'
    return main, more, dock, phone


def _next_task(student):
    """Что решать дальше: последняя начатая, но не решённая задача; иначе следующая нерешённая по той же теме."""
    subs = Submission.objects.filter(student=student, task__hidden=False).select_related('task')
    started = subs.exclude(is_graded=True, score=10).filter(last_submitted_at__isnull=False).order_by('-last_submitted_at').first()
    if started:
        return started.task, True
    done = set(subs.filter(is_graded=True, score=10).values_list('task_id', flat=True))
    last = subs.order_by('-last_submitted_at').first()
    qs = Task.objects.filter(hidden=False).exclude(id__in=done)
    tags = list(last.task.tags.values_list('id', flat=True)) if last else []
    return (qs.filter(tags__in=tags).order_by('level', 'id').first() if tags else None) or qs.order_by('level', 'id').first(), False


def _topics(student, limit=3):
    """Темы, в которых ученик решал последним: сколько процентов задач темы решено на 10/10."""
    visible = {t.id: t.name for t in Tag.visible()}
    recent, seen = [], set()
    for sub in Submission.objects.filter(student=student, task__hidden=False, last_submitted_at__isnull=False).order_by(
            '-last_submitted_at').prefetch_related('task__tags')[:60]:
        for tag in sub.task.tags.all():
            if tag.id in visible and tag.id not in seen:
                seen.add(tag.id)
                recent.append(tag.id)
        if len(recent) >= limit:
            break
    recent = recent[:limit]
    if not recent:
        return []
    total = dict(Tag.objects.filter(id__in=recent).annotate(n=Count('tasks', filter=Q(tasks__hidden=False), distinct=True)).values_list('id', 'n'))
    done = dict(Tag.objects.filter(id__in=recent).annotate(n=Count('tasks', filter=Q(
        tasks__hidden=False, tasks__submission__student=student, tasks__submission__is_graded=True, tasks__submission__score=10),
        distinct=True)).values_list('id', 'n'))
    return [{'name': visible[i], 'pct': round(100 * done.get(i, 0) / total[i])} for i in recent if total.get(i)]


def _class_progress(user):
    """Учителю — по его классам, админу — по параллелям: какая часть учеников отправляла решения за 7 дней."""
    from .quarters import grade_of
    from .views import _managed_classes
    classes = _managed_classes(user)
    active = set(Attempt.objects.filter(submitted_at__gte=timezone.now() - timedelta(days=7)).values_list(
        'submission__student_id', flat=True).distinct())
    rows = {}
    qs = Student.objects.filter(user__is_active=True)
    for sid, c in (qs if classes is None else qs.filter(school_class__in=classes)).values_list('id', 'school_class'):
        key = c if classes is not None else grade_of(c)
        if key and key[0].isdigit():
            r = rows.setdefault(key, [0, 0])
            r[0] += 1
            r[1] += sid in active
    out = [{'name': k, 'pct': round(100 * a / n), 'active': a, 'n': n} for k, (n, a) in rows.items()]
    out.sort(key=lambda r: (len(''.join(x for x in r['name'] if x.isdigit())), r['name']))
    return out, sum(r['active'] for r in out)


def _events(user, student, lang):
    """События календаря: СОР/СОЧ и олимпиады с начала прошлого месяца, конец челленджа и конкурса."""
    from .views import _managed_classes
    kk = lang == 'kk'
    qs = Exam.objects.filter(start_at__gte=timezone.now() - timedelta(days=62))
    if student is not None:
        qs = qs.filter(Q(kind__in=['SOR', 'SOCH'], school_class=student.school_class) | Q(kind='OLYM', participants=student)).distinct()
    else:
        classes = _managed_classes(user)
        if classes is not None:
            qs = qs.filter(Q(school_class__in=classes) | Q(kind='OLYM'))
    kind = {'SOR': ('СОР', 'БЖБ'), 'SOCH': ('СОЧ', 'ТЖБ'), 'OLYM': ('Олимпиада', 'Олимпиада')}
    out = []
    for e in qs.order_by('start_at')[:200]:
        at = timezone.localtime(e.start_at)
        name = kind[e.kind][1 if kk else 0]
        if student is None and e.school_class:
            name += ' ' + e.school_class
        out.append({'d': at.date().isoformat(), 't': name, 'time': at.strftime('%H:%M'), 'c': '#0b7f95' if e.is_olympiad else '#c2204a',
                    'u': reverse('olympiad_list' if e.is_olympiad else 'exam_list')})
    out.append({'d': '2027-01-17', 't': 'Ойындар мен стартаптар байқауының соңы' if kk else 'Конец конкурса игр и стартапов', 'time': '23:59',
                'c': '#4a8417', 'u': reverse('workshop')})
    return sorted(out, key=lambda e: (e['d'], e['time']))


@guest_ok
def root(request):
    """Адрес «/»: в новом дизайне — главный экран, в старом — каталог задач, как раньше."""
    from .views import _get_content_lang, all_tasks_view
    if request.GET or not enabled(request.user):
        return all_tasks_view(request)
    from . import cheer, coins, school_year
    from .badges import CATALOG
    from .context_processors import news
    lang = _get_content_lang(request)
    student = None if request.user.is_staff else me(request)
    main, more, _dock, _phone = menus(request.user, lang, 1 if news(request).get('news_unseen') else 0)
    ctx = {'apps': main, 'more': more, 'student': student}
    data = {'lang': lang, 'today': timezone.localdate().isoformat(), 'events': _events(request.user, student, lang) if request.user.is_authenticated else [], 'fire': [], 'cheers': [],
            'school': school_year.dates(lang)}
    if student is not None:
        solved = Submission.objects.filter(student=student, is_graded=True, score=10).count()
        ranks = [b for b in CATALOG if b['kind'] == 'tasks']
        nxt = next((b for b in ranks if b['need'] > solved), None)
        prev = next((b for b in reversed(ranks) if b['need'] <= solved), None)
        task, started = _next_task(student)
        if task is not None:
            ctx['next_task'] = {'id': task.id, 'title': task.get_display_title(lang), 'started': started}
        base = prev['need'] if prev else 0
        data.update({'cheers': cheer.words('home', lang), 'fire': sorted(d.isoformat() for d in coins.solve_days(student.id))})
        ctx.update({'solved': solved, 'rank': prev['ru'] if prev else '', 'next_rank': nxt['ru'] if nxt else '',
                    'left': nxt['need'] - solved if nxt else 0, 'rank_pct': round(100 * (solved - base) / (nxt['need'] - base)) if nxt else 100,
                    'topics': _topics(student),
                    'gift_amount': coins.DAILY_GIFT, 'name': (student.full_name.split() + ['', ''])[1] or student.full_name})
    elif request.user.is_staff:
        ctx['progress'], ctx['active_week'] = _class_progress(request.user)
    ctx['data'] = json.dumps(data, ensure_ascii=False)
    return render(request, 'home.html', ctx)


@login_required
def wall_set(request):
    """Поставить обои; если их ещё нет — взять бесплатно или купить за монеты."""
    from . import coins
    from .views import _get_content_lang
    back = request.POST.get('back') or 'shop'
    if back not in ('shop', 'root'):
        back = 'shop'
    key = request.POST.get('wall', '')
    if request.method != 'POST' or key not in walls.CATALOG:
        return redirect('root' if request.user.is_staff else 'shop')
    if request.user.is_staff:
        resp = redirect('root')
        resp.set_cookie('wall', key, max_age=365 * 24 * 3600, samesite='Lax')
        return resp
    student = get_object_or_404(Student, user=request.user)
    kk, item = _get_content_lang(request) == 'kk', walls.CATALOG[key]
    if key not in walls.owned(student):
        if walls.on_sale() and not coins.spend(student, f'buy:wall:{key}', item['price'], f'Обои «{item["ru"]}»'):
            messages.warning(request, 'Тиын жетпейді.' if kk else 'Не хватает монет.')
            return redirect(back)
        walls.give(student, key)
        messages.success(request, f'«{item["kk"]}» тұсқағазы енді сенікі!' if kk else f'Обои «{item["ru"]}» теперь твои!')
    student.wallpaper = key
    student.save(update_fields=['wallpaper', 'owned_walls'])
    return redirect(back)


@login_required
@user_passes_test(lambda u: u.is_superuser)
def design_settings(request):
    """Админ: кому показывать новый дизайн и продаются ли обои за монеты."""
    s = SiteSettings.get()
    if request.method == 'POST':
        if request.POST.get('new_design') in dict(SiteSettings.DESIGN_MODES):
            s.new_design = request.POST['new_design']
        s.walls_sale = request.POST.get('walls_sale') == '1'
        s.guest_open = request.POST.get('guest_open') == '1'
        s.save(update_fields=['new_design', 'walls_sale', 'guest_open'])
        messages.success(request, 'Сохранено.')
        return redirect('design_settings')
    return render(request, 'design_settings.html', {'s': s, 'modes': SiteSettings.DESIGN_MODES,
                                                    'walls': [{'key': k, **w} for k, w in walls.CATALOG.items()]})
