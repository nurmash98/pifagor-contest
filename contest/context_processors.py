def content_lang(request):
    """Текущий язык отображения условий задач ('ru' или 'kk'), выбранный
    переключателем в шапке сайта и сохранённый в сессии пользователя."""
    lang = request.session.get('content_lang', 'ru') if hasattr(request, 'session') else 'ru'
    if lang not in ('ru', 'kk'):
        lang = 'ru'
    return {'content_lang': lang}


def active_exam(request):
    """Идущий у ученика СОР/СОЧ (ставит contest.middleware.ExamLockMiddleware) — для меню."""
    return {'active_exam_attempt': getattr(request, 'active_exam_attempt', None)}


def registration(request):
    """Открыта ли регистрация (settings.REGISTRATION_OPEN) — для кнопок в шапке и на входе."""
    from django.conf import settings
    return {'registration_open': settings.REGISTRATION_OPEN}


def duels_visible(request):
    """Показывать ли пункт «Дуэли» в меню: ученику — если его класс открыт или дуэли для всех,
    преподавателю — админу дуэлей всегда, остальным только когда дуэли открыты для всех."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {'duels_visible': False, 'duels_admin': False}
    from .duels import is_duels_admin, teacher_sees_duels, visible_to
    from .models import Student
    if user.is_staff:
        return {'duels_visible': teacher_sees_duels(user), 'duels_admin': is_duels_admin(user)}
    student = Student.objects.filter(user=user).first()
    return {'duels_visible': student is not None and visible_to(student), 'duels_admin': False}


def code_games(request):
    """Пункт «Игры» в меню: ученику — если учитель открыл ему хотя бы одну игру."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or user.is_staff:
        return {'games_visible': False}
    from .models import CodeGame, IslandGame, Student
    student = Student.objects.filter(user=user).first()
    return {'games_visible': student is not None}       # «Мастерская игр» открыта всем ученикам


def holiday(request):
    """Праздничное оформление с флагом Казахстана: День Республики — 25 октября (показываем 23–27 октября),
    День Независимости — 16 декабря (14–18 декабря). Для проверки заранее: HOLIDAY_FORCE=republic / independence."""
    from django.conf import settings
    from django.utils import timezone
    forced = getattr(settings, 'HOLIDAY_FORCE', '')
    if forced:
        return {'holiday': forced}
    today = timezone.localdate()
    if today.month == 10 and 23 <= today.day <= 27:
        return {'holiday': 'republic'}
    if today.month == 12 and 14 <= today.day <= 18:
        return {'holiday': 'independence'}
    return {'holiday': ''}


def coins(request):
    """Баланс монет ученика для шапки сайта."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or user.is_staff:
        return {'coin_balance': None, 'my_solved': 0}
    from .coins import balance
    from .models import Student, Submission
    student = Student.objects.filter(user=user).first()
    if not student:
        return {'coin_balance': None, 'my_solved': 0}
    solved = Submission.objects.filter(student=student, is_graded=True, score=10).count()
    # Новые начисления (учитель поставил 10/10, награда четверти…) подтягиваем не чаще раза в минуту
    import time
    session = getattr(request, 'session', None)
    if session is not None and time.time() - session.get('coin_sync_at', 0) > 60:
        from .coins import sync
        sync(student)
        session['coin_sync_at'] = time.time()
    bal = balance(student)
    # Анимация «монеты летят в счётчик» — когда баланс вырос с прошлой страницы
    gain = 0
    if session is not None:
        seen = session.get('coin_seen')
        if seen is not None and bal > seen:
            gain = bal - seen
        if seen != bal:
            session['coin_seen'] = bal
    from .coins import STREAK_PRIZES, gift_ready, streak
    fire, lit = streak(student.id)
    nxt = next((d for d in sorted(STREAK_PRIZES) if d > fire), (fire // 100 + 1) * 100)
    return {'coin_balance': bal, 'my_solved': solved, 'coin_gain': gain, 'fire_days': fire, 'fire_lit': lit,
            'fire_next': nxt, 'fire_next_in': nxt - fire, 'gift_waiting': gift_ready(student)}


def notices(request):
    """Непрочитанное уведомление ученику (убран из рейтинга и т. п.) — показывается сверху страницы."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or user.is_staff:
        return {'student_notice': None}
    from .models import StudentNotice
    note = StudentNotice.objects.filter(student__user=user, seen_at__isnull=True).first()
    return {'student_notice': note}


def olympiads_visible(request):
    """Пункт «Олимпиада» в меню: учителю — всегда, ученику — если учитель добавил его хоть в одну олимпиаду."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {'olympiads_visible': False}
    if user.is_staff:
        return {'olympiads_visible': True}
    from .models import Exam
    return {'olympiads_visible': Exam.objects.filter(kind='OLYM', participants__user=user).exists()}


def junior(request):
    """Ученик 1–4 класса: в меню Scratch вместо задач на Python."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or user.is_staff:
        return {'is_junior': False}
    from .models import Student
    from .scratch_levels import is_junior
    return {'is_junior': is_junior(Student.objects.filter(user=user).first())}


def challenge_promo(request):
    """Полоса «Челлендж GTA VI» под шапкой — для учеников (кроме 1–4 классов), с 19 ноября до конца челленджа.
    challenge_ends — конец в ISO для таймера обратного отсчёта."""
    from django.utils import timezone
    from .banners import CHALLENGES, ends_at, is_open
    none = {'challenge_promo': '', 'challenge_ends': ''}
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or user.is_staff:
        return none
    today = timezone.localdate().isoformat()
    key = None
    kz = CHALLENGES.get('kz35')
    ny = CHALLENGES.get('ny27')
    if ny and ny.get('live') and today >= ny.get('starts', '') and is_open(ny):
        key = 'ny27'
    elif kz and kz.get('live') and today >= kz.get('starts', '') and is_open(kz):
        key = 'kz35'
    elif today >= '2026-11-19' and is_open(CHALLENGES['gta6']):
        key = 'gta6'
    if key is None:
        return none
    from .models import Student
    from .scratch_levels import is_junior
    st = Student.objects.filter(user=user).first()
    if st is None or is_junior(st):
        return none
    return {'challenge_promo': key, 'challenge_ends': ends_at(CHALLENGES[key]).isoformat()}


def room_open(request):
    """Полоса «Учитель открыл коворкинг» — ученикам класса, пока зал открыт (кеш 30 сек, без лишних запросов)."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {'room_open': None, 'office_open': False}
    if user.is_staff:
        from . import office
        return {'room_open': None, 'office_open': False, 'office_live': office.is_open()}
    m = getattr(request, 'resolver_match', None)
    if m and m.url_name and m.url_name.startswith('room_'):
        return {'room_open': None, 'office_open': False}
    from django.core.cache import cache
    from . import office
    from .models import Student
    from .quarters import grade_of
    from .room_views import open_room_for_class
    if cache.add('office:finalize', 1, 600):            # итоги офиса выходного дня (топ-3 по 20 монет) — раз в 10 минут
        try:
            office.finalize_due()
        except Exception:                               # награды не должны ломать страницы
            pass
    cls = Student.objects.filter(user=user).values_list('school_class', flat=True).first()
    g = grade_of(cls or '')
    office_open = bool(office.is_open() and g.isdigit() and int(g) >= 5 and not (m and m.url_name and m.url_name.startswith('office_')))
    return {'room_open': open_room_for_class(cls), 'office_open': office_open, 'office_ok': g.isdigit() and int(g) >= 5}


ONLINE_MINUTES = 5


def online_now(request):
    """Учителю — сколько его учеников сейчас на сайте (были за последние 5 минут); админу — всех."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or not user.is_staff:
        return {}
    from django.core.cache import cache
    key = f'online:t2:{user.id}'
    data = cache.get(key)
    if data is None:
        from datetime import timedelta
        from django.utils import timezone
        from .models import Student, Teacher
        qs = Student.objects.filter(last_seen__gte=timezone.now() - timedelta(minutes=ONLINE_MINUTES))
        teacher = None if user.is_superuser else Teacher.objects.filter(user=user).first()
        if teacher is not None:
            qs = qs.filter(school_class__in=teacher.class_list())
        by_class = {}
        for c, name in qs.order_by('full_name').values_list('school_class', 'full_name'):
            by_class.setdefault(c, []).append(name)
        data = {'n': sum(len(v) for v in by_class.values()),
                'title': ', '.join(f'{c}: {len(v)}' for c, v in sorted(by_class.items())) or 'никого',
                'classes': sorted(by_class.items())}
        cache.set(key, data, 30)
    return {'online_count': data['n'], 'online_title': data['title'], 'online_classes': data.get('classes', [])}


def news(request):
    """Красная точка у «Новостей» в меню, если вышла новость, которую пользователь ещё не открывал."""
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return {}
    from .news_views import unseen_news
    return {'news_unseen': unseen_news(request.user)}


def new_year(request):
    """Новогоднее оформление сайта (снег, гирлянда) — с 22 декабря по 10 января."""
    from django.utils import timezone
    d = timezone.localdate().isoformat()
    return {'new_year': '2026-12-22' <= d <= '2027-01-10'}


def os_ui(request):
    """Новый дизайн: включён ли он этому пользователю, его обои и кнопки нижней панели (contest/home.py)."""
    user = getattr(request, 'user', None)
    from . import home, walls
    from .guest import is_guest
    guest = is_guest(request)
    if user is None or not (user.is_authenticated or guest):
        return {'os_ui': False, 'is_guest': False}
    if not home.enabled(user):
        return {'os_ui': False, 'is_guest': guest}
    from .models import Student
    student = None if user.is_staff or guest else Student.objects.filter(user=user).first()
    lang = content_lang(request)['content_lang']
    key = walls.current(request, student)
    _main, _more, dock, phone = home.menus(user, lang)
    match = getattr(request, 'resolver_match', None)
    name = match.url_name if match else ''
    hide = name in home.NO_DOCK or getattr(request, 'active_exam_attempt', None) is not None or junior(request)['is_junior']
    return {'os_ui': True, 'is_guest': guest, 'os_wall': key, 'os_wall_dark': walls.CATALOG[key]['dark'], 'os_page': name,
            'os_cur': home.current(request.path, user, lang),
            'os_dock': [] if hide else dock, 'os_phone': [] if hide else phone,
            'os_walls': list(walls.CATALOG) if user.is_staff else []}
