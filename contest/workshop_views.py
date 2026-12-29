"""«Мастерская игр»: ученики делают обучающие игры (один HTML-файл), учитель класса автора (или админ) проверяет и публикует.
Автор получает +20 монет за публикацию и +1 за каждого нового игрока. Игроки ставят 0–5 ⭐.

Безопасность: игра отдаётся отдельным адресом с заголовком CSP `sandbox allow-scripts` (без allow-same-origin) —
у неё «пустое» происхождение: нет доступа к cookie, сессии, странице сайта и сети (connect-src 'none')."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.db.models import Avg, Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from .guest import guest_ok
from .models import CoinTransaction, Student, StudentNotice, WorkshopGame, WorkshopLike, WorkshopPlay
from .teams import GAME_GRADES, MAX_MEMBERS, eligible, in_grades, read_members
from . import workshop_kinds as wk

PUBLISH_BONUS = 20
PLAYER_COINS = 1
MAX_HTML = 5_000_000          # 5 МБ
MIN_PLAY_SECONDS = 20         # игрок засчитывается, если пробыл в игре хотя бы столько

SUBJECTS = ['Информатика', 'Математика', 'Физика', 'Химия', 'Биология', 'География', 'История',
            'Қазақ тілі', 'Русский язык', 'English', 'Другое']
CRITERIA = [
    ('learn', 'Обучает чему-то (информатика, математика, языки, …)'),
    ('rules', 'Понятные правила и инструкция «как играть»'),
    ('works', 'Работает без ошибок: можно начать, пройти и закончить'),
    ('clean', 'Без чужого контента, ругательств, рекламы и ссылок наружу'),
    ('info', 'Есть название, описание, предмет и класс'),
]

# Быстрые комментарии учителя при проверке (рус / қаз)
QUICK_COMMENTS = [
    ('Игра не работает. Надо доработать.', 'Ойын жұмыс істемейді. Түзету керек.'),
    ('Игра ничему не обучает — добавь учебные задания.', 'Ойын ештеңеге үйретпейді — оқу тапсырмаларын қос.'),
    ('Непонятные правила — добавь инструкцию «как играть».', 'Ережесі түсініксіз — «қалай ойнау керек» нұсқаулығын қос.'),
    ('Игру нельзя закончить — добавь конец и результат.', 'Ойынды аяқтау мүмкін емес — соңы мен нәтижесін қос.'),
    ('Убери чужой контент, рекламу и ссылки.', 'Бөтен контентті, жарнаманы және сілтемелерді алып таста.'),
    ('Заполни название, описание, предмет и класс.', 'Атауын, сипаттамасын, пәні мен сыныбын толтыр.'),
    ('Есть ошибки в тексте — исправь.', 'Мәтінде қателер бар — түзет.'),
    ('Отличная игра, молодец!', 'Керемет ойын, жарайсың!'),
]

FRAME_CSP = ("sandbox allow-scripts allow-pointer-lock; default-src 'none'; script-src 'unsafe-inline'; "
             "style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:; "
             "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")


def _student(request):
    return Student.objects.filter(user=request.user).first() if request.user.is_authenticated else None


def _is_admin(user):
    return user.is_authenticated and user.is_superuser


def _review_classes(user):
    """Чьи игры может проверять: None — все (админ), список классов — учитель, False — никто."""
    if not (user.is_authenticated and user.is_staff):
        return False
    if user.is_superuser:
        return None
    from .models import Teacher
    t = Teacher.objects.filter(user=user).first()
    return t.class_list() if t is not None else False


def _review_qs(user, qs):
    cls = _review_classes(user)
    if cls is False:
        return qs.none()
    return qs if cls is None else qs.filter(author__school_class__in=cls)


def _can_review(user, game):
    cls = _review_classes(user)
    return cls is None or (cls is not False and game.author.school_class in cls)


def _can_view(request, game):
    if game.status == 'published':
        return True
    if _can_review(request.user, game):
        return True
    return _is_team(request, game)


def _is_team(request, game):
    st = _student(request)
    return st is not None and (game.author_id == st.id or game.members.filter(id=st.id).exists())


def _notify(st, ru, kk):
    StudentNotice.objects.create(student=st, text=ru, text_kk=kk)


def _with_stats(qs):
    return qs.defer('blob', 'upd_blob').annotate(players=Count('plays', distinct=True), rating=Avg('plays__stars'),
                       votes=Count('plays', filter=Q(plays__stars__isnull=False), distinct=True),
                       n_likes=Count('likes', distinct=True))


KIND_CARDS = [
    ('html', 'HTML-файл', '🌐', 'HTML + CSS + JS в одном файле, до 5 МБ'),
    ('zip', 'ZIP-архив', '🗂', 'папка с index.html, картинками и звуками; GDevelop, Construct'),
    ('scratch', 'Scratch .sb3', '🐱', 'файл проекта Scratch — играет прямо у нас'),
    ('scratchurl', 'Ссылка Scratch', '🔗', 'опубликованный проект на scratch.mit.edu'),
    ('python', 'Python', '🐍', 'текстовая игра: input() и print()'),
    ('link', 'Ссылка на игру', '🌍', 'игра на другом сайте, откроется в новой вкладке'),
]

UPD_FIELDS = ('title', 'description', 'how_to_play', 'subject', 'grade', 'html', 'kind', 'url', 'blob_name')


def _view_of(game):
    """Объект для формы: у опубликованной игры с черновиком обновления — поля из обновления."""
    if game.status == 'published' and game.upd:
        v = WorkshopGame(id=game.id, author_id=game.author_id, status=game.status)
        for k in UPD_FIELDS:
            setattr(v, k, game.upd.get(k, getattr(game, k)))
        v.upd_status, v.upd_comment, v.published_at = game.upd_status, game.upd_comment, game.published_at
        v.blob_ver = game.blob_ver
        return v
    return game


@guest_ok
def workshop_list(request):
    st = _student(request)
    sort = request.GET.get('sort', 'top')
    games = _with_stats(WorkshopGame.objects.filter(status='published').select_related('author'))
    subject = request.GET.get('subject', '')
    if subject in SUBJECTS:
        games = games.filter(subject=subject)
    if sort == 'new':
        games = games.order_by('-published_at')
    elif sort == 'popular':
        games = games.order_by('-players', '-published_at')
    else:
        games = games.order_by('-rating', '-players', '-published_at')
    mine = _with_stats(WorkshopGame.objects.filter(Q(author=st) | Q(members=st)).distinct()).order_by('-updated_at') if st else []
    can_review = _review_classes(request.user) is not False
    pending = _review_qs(request.user, WorkshopGame.objects.filter(
        Q(status='pending') | Q(status='published', upd_status='pending'))).count() if can_review else 0
    played = set(WorkshopPlay.objects.filter(student=st).values_list('game_id', flat=True)) if st else set()
    earned = 0
    if st:
        earned = sum(CoinTransaction.objects.filter(student=st, kind='workshop').values_list('amount', flat=True))
    return render(request, 'workshop_list.html', {
        'games': games, 'mine': mine, 'st': st, 'sort': sort, 'subject': subject, 'subjects': SUBJECTS,
        'can_create': in_grades(st, GAME_GRADES), 'pending': pending, 'played': played, 'earned': earned, 'is_admin': can_review,
        'bonus': PUBLISH_BONUS, 'per_player': PLAYER_COINS})


def _read_form(request, game):
    """Поля формы → game. Новый файл (zip/sb3) кладётся в game._new_blob. Возвращает текст ошибки или None."""
    game.title = (request.POST.get('title') or '').strip()[:80]
    game.description = (request.POST.get('description') or '').strip()[:600]
    game.how_to_play = (request.POST.get('how_to_play') or '').strip()[:1500]
    subject = request.POST.get('subject') or ''
    game.subject = subject if subject in SUBJECTS else 'Другое'
    game.grade = (request.POST.get('grade') or '').strip()[:20]
    kind = request.POST.get('kind') or game.kind or 'html'
    if kind not in wk.KINDS:
        kind = 'html'
    if kind != game.kind:
        game.blob_name = ''           # сменили вид — старый файл не подходит
        if game.kind in ('html', 'python'):
            game.html = ''
    game.kind = kind
    game._new_blob = None
    if not game.title or not game.description:
        return 'Заполните название и описание.'
    if kind in ('html', 'python'):
        code = request.POST.get('html') or ''
        f = request.FILES.get('code_file') or request.FILES.get('html_file')
        limit = MAX_HTML if kind == 'html' else wk.MAX_PY
        if f:
            if f.size > limit:
                return 'Файл больше 5 МБ.' if kind == 'html' else 'Файл больше 100 КБ.'
            try:
                code = f.read().decode('utf-8')
            except UnicodeDecodeError:
                return 'Файл должен быть в кодировке UTF-8.'
        if code.strip():
            if len(code.encode('utf-8')) > limit:
                return 'Код игры больше 5 МБ.' if kind == 'html' else 'Код игры больше 100 КБ.'
            game.html = code
        game.url = ''
        if not (game.html or '').strip():
            return ('Добавьте код игры (HTML) — вставьте его или загрузите файл .html.' if kind == 'html'
                    else 'Вставьте код игры на Python или загрузите файл .py.')
        return None
    if kind in wk.BLOB_KINDS:
        f = request.FILES.get('game_file')
        game.html, game.url = '', ''
        if f:
            limit = wk.MAX_ZIP if kind == 'zip' else wk.MAX_SB3
            if f.size > limit:
                return f'Файл больше {limit // 1_000_000} МБ.'
            data = f.read()
            err = wk.check_zip(data) if kind == 'zip' else wk.check_sb3(data)
            if err:
                return err
            game._new_blob, game.blob_name = data, (f.name or 'game')[:120]
        if not game._new_blob and not game.blob_name:
            return 'Загрузите ZIP-архив с игрой.' if kind == 'zip' else 'Загрузите файл Scratch (.sb3).'
        return None
    # ссылки
    raw = request.POST.get('url') or ''
    game.html, game.blob_name = '', ''
    if kind == 'scratchurl':
        pid = wk.scratch_id(raw)
        if not pid:
            return 'Вставьте ссылку на проект Scratch, например https://scratch.mit.edu/projects/123456789'
        game.url = f'https://scratch.mit.edu/projects/{pid}/'
        return None
    url = wk.clean_link(raw)
    if not url:
        return 'Вставьте ссылку на игру, например https://…'
    game.url = url
    return None


@login_required
def workshop_edit(request, game_id=None):
    st = _student(request)
    if st is None:
        messages.info(request, 'Создавать игры могут ученики.')
        return redirect('workshop')
    if game_id:
        game = get_object_or_404(WorkshopGame.objects.filter(Q(author=st) | Q(members=st)).distinct().defer('blob', 'upd_blob'), id=game_id)
    else:
        if not in_grades(st, GAME_GRADES):
            messages.info(request, 'Игры в Мастерской делают ученики 5–7 классов. Для 8–11 классов — Стартапы 🚀')
            return redirect('workshop')
        game = WorkshopGame(author=st)
    chosen = set(game.members.values_list('id', flat=True)) if game.id else set()
    ctx = lambda g: {'game': g, 'subjects': SUBJECTS, 'criteria': CRITERIA, 'max_members': MAX_MEMBERS, 'kinds': KIND_CARDS,
                     'people': eligible(GAME_GRADES, exclude=game.author), 'chosen': chosen}
    if request.method == 'POST':
        members = read_members(request, GAME_GRADES, game.author)
        chosen = {m.id for m in members}
        if game.status == 'published':
            # обновление опубликованной игры — сразу видно игрокам, без проверки
            err = _read_form(request, game)
            if err:
                messages.error(request, err)
                return render(request, 'workshop_edit.html', ctx(game))
            if game._new_blob:
                game.blob, game.blob_ver = game._new_blob, game.blob_ver + 1
            elif game.kind not in wk.BLOB_KINDS:
                game.blob = None
            game.version += 1
            game.upd, game.upd_blob, game.upd_status, game.upd_comment = None, None, '', ''
            game.save()
            game.members.set(members)
            messages.success(request, 'Обновление опубликовано — игроки уже видят новую версию.')
            return redirect('workshop_game', game_id=game.id)
        err = _read_form(request, game)
        if err:
            messages.error(request, err)
            return render(request, 'workshop_edit.html', ctx(game))
        if game._new_blob:
            game.blob, game.blob_ver = game._new_blob, game.blob_ver + 1
        elif game.kind not in wk.BLOB_KINDS:
            game.blob = None
        if request.POST.get('submit'):
            game.status, game.submitted_at = 'pending', timezone.now()
            messages.success(request, 'Игра отправлена на проверку. Когда учитель её проверит, придёт уведомление.')
        else:
            game.status = 'draft' if game.status in ('draft', 'rejected') else game.status
            messages.success(request, 'Черновик сохранён.')
        game.save()
        game.members.set(members)
        return redirect('workshop_game', game_id=game.id)
    return render(request, 'workshop_edit.html', ctx(_view_of(game)))


@guest_ok
def workshop_game(request, game_id):
    game = get_object_or_404(_with_stats(WorkshopGame.objects.select_related('author')), id=game_id)
    if not _can_view(request, game):
        raise Http404
    st = _student(request)
    play = WorkshopPlay.objects.filter(game=game, student=st).first() if st else None
    liked = st is not None and WorkshopLike.objects.filter(game=game, student=st).exists()
    is_author = _is_team(request, game)
    can_review = _can_review(request.user, game)
    audience = None
    if request.user.is_staff:          # учителям: кто играл, кто оценил, кто лайкнул
        likes = dict(WorkshopLike.objects.filter(game=game).values_list('student_id', 'at'))
        rows = {}
        for p in WorkshopPlay.objects.filter(game=game).select_related('student').order_by('-at'):
            rows[p.student_id] = {'st': p.student, 'played': p.at, 'stars': p.stars, 'liked': likes.get(p.student_id)}
        for sid, at in likes.items():
            if sid not in rows:
                rows[sid] = {'st': Student.objects.filter(id=sid).first(), 'played': None, 'stars': None, 'liked': at}
        audience = [r for r in rows.values() if r['st'] is not None]
    show_new = (can_review or is_author) and game.status == 'published' and game.upd and request.GET.get('v') == 'new'
    src = game.upd if show_new else {}
    view_kind, view_url = src.get('kind', game.kind), src.get('url', game.url)
    return render(request, 'workshop_game.html', {
        'game': game, 'st': st, 'play': play, 'liked': liked, 'is_author': is_author,
        'view_kind': view_kind, 'view_url': view_url,
        'is_admin': can_review, 'criteria': CRITERIA, 'quick_comments': QUICK_COMMENTS, 'checks': set((game.checks or '').split(',')),
        'min_seconds': MIN_PLAY_SECONDS, 'per_player': PLAYER_COINS, 'audience': audience,
        'show_new': show_new, 'upd_pending': game.status == 'published' and game.upd_status == 'pending'})


@guest_ok
@xframe_options_sameorigin
def workshop_frame(request, game_id):
    game = get_object_or_404(WorkshopGame.objects.defer('blob', 'upd_blob'), id=game_id)
    if not _can_view(request, game):
        raise Http404
    html, kind, new = game.html, game.kind, False
    if request.GET.get('v') == 'new' and game.upd and game.status == 'published':
        if _can_review(request.user, game) or _is_team(request, game):
            html, kind, new = game.upd.get('html', html), game.upd.get('kind', kind), True
    special = wk.frame_response(request, game, kind, html, new)
    if special is not None:
        return special
    resp = HttpResponse(html, content_type='text/html; charset=utf-8')
    resp['Content-Security-Policy'] = FRAME_CSP
    resp['Cache-Control'] = 'no-store'
    resp['X-Content-Type-Options'] = 'nosniff'
    return resp


@login_required
@require_POST
def workshop_played(request, game_id):
    """Игрок провёл в игре MIN_PLAY_SECONDS — засчитываем один раз, автору +1 монета."""
    game = get_object_or_404(WorkshopGame, id=game_id, status='published')
    st = _student(request)
    if st is None or _is_team(request, game):
        return JsonResponse({'ok': False})
    try:
        _, created = WorkshopPlay.objects.get_or_create(game=game, student=st)
    except IntegrityError:
        created = False
    if created:
        CoinTransaction.objects.get_or_create(
            student_id=game.author_id, key=f'ws:play:{game.id}:{st.id}',
            defaults=dict(kind='workshop', amount=PLAYER_COINS, note=f'Игрок в «{game.title[:60]}»', at=timezone.now()))
    return JsonResponse({'ok': True, 'new': created})


@login_required
@require_POST
def workshop_like(request, game_id):
    game = get_object_or_404(WorkshopGame, id=game_id, status='published')
    st = _student(request)
    if st is None or _is_team(request, game):
        return JsonResponse({'ok': False}, status=400)
    obj = WorkshopLike.objects.filter(game=game, student=st).first()
    if obj:
        obj.delete()
        on = False
    else:
        try:
            WorkshopLike.objects.create(game=game, student=st)
        except IntegrityError:
            pass
        on = True
    return JsonResponse({'ok': True, 'on': on, 'n': WorkshopLike.objects.filter(game=game).count()})


@login_required
@require_POST
def workshop_rate(request, game_id):
    game = get_object_or_404(WorkshopGame, id=game_id, status='published')
    st = _student(request)
    play = WorkshopPlay.objects.filter(game=game, student=st).first() if st else None
    if play is None:
        return JsonResponse({'ok': False, 'error': 'Сначала сыграйте в игру.'}, status=400)
    try:
        stars = int(request.POST.get('stars'))
    except (TypeError, ValueError):
        stars = -1
    if not 0 <= stars <= 5:
        return JsonResponse({'ok': False, 'error': 'Оценка от 0 до 5.'}, status=400)
    play.stars = stars
    play.save(update_fields=['stars'])
    agg = WorkshopPlay.objects.filter(game=game, stars__isnull=False).aggregate(a=Avg('stars'), n=Count('id'))
    return JsonResponse({'ok': True, 'stars': stars, 'avg': round(agg['a'] or 0, 1), 'votes': agg['n']})


@login_required
def workshop_review(request):
    cls = _review_classes(request.user)
    if cls is False:
        raise Http404
    queue = _review_qs(request.user, WorkshopGame.objects.filter(Q(status='pending') | Q(status='published', upd_status='pending'))
                       ).select_related('author').order_by('submitted_at')
    recent = _review_qs(request.user, WorkshopGame.objects.exclude(status__in=['pending', 'draft'])).select_related(
        'author', 'reviewed_by').order_by('-updated_at')[:20]
    return render(request, 'workshop_review.html', {'queue': queue, 'recent': recent, 'scope': cls})


@login_required
@require_POST
def workshop_decide(request, game_id):
    game = get_object_or_404(WorkshopGame.objects.select_related('author'), id=game_id)
    if not _can_review(request.user, game):
        raise Http404
    action = request.POST.get('action')
    comment = (request.POST.get('comment') or '').strip()[:1000]
    checks = [k for k, _ in CRITERIA if request.POST.get('c_' + k)]
    game.checks, game.review_comment, game.reviewed_by = ','.join(checks), comment, request.user
    st = game.author
    if game.status == 'published' and game.upd_status == 'pending' and action in ('publish', 'revision', 'reject'):
        if action == 'publish':
            for k in UPD_FIELDS:
                if k in (game.upd or {}):
                    setattr(game, k, game.upd[k])
            if game.upd_blob:
                game.blob, game.blob_ver, game.upd_blob = game.upd_blob, game.blob_ver + 1, None
            elif game.kind not in wk.BLOB_KINDS:
                game.blob = None
            game.version += 1
            game.upd, game.upd_status, game.upd_comment = None, '', comment
            game.save()
            _notify(st, f'🎮 Обновление игры «{game.title}» опубликовано!' + (f' Комментарий: {comment}' if comment else ''),
                    f'🎮 «{game.title}» ойынының жаңартуы жарияланды!' + (f' Пікір: {comment}' if comment else ''))
            messages.success(request, f'Обновление опубликовано: «{game.title}».')
        else:
            if not comment and action == 'revision':
                messages.error(request, 'Напишите комментарий — что исправить в обновлении.')
                return redirect('workshop_game', game_id=game.id)
            game.upd_status, game.upd_comment = action, comment
            game.save(update_fields=['upd_status', 'upd_comment', 'checks', 'review_comment', 'reviewed_by'])
            if action == 'revision':
                _notify(st, f'🛠 Обновление игры «{game.title}» нужно доработать: {comment} (текущая версия остаётся у игроков)',
                        f'🛠 «{game.title}» ойынының жаңартуын түзету керек: {comment} (қазіргі нұсқасы ойыншыларда қалады)')
            else:
                _notify(st, f'Обновление игры «{game.title}» не принято.' + (f' Комментарий: {comment}' if comment else '')
                        + ' Текущая версия остаётся у игроков.',
                        f'«{game.title}» ойынының жаңартуы қабылданбады.' + (f' Пікір: {comment}' if comment else '')
                        + ' Қазіргі нұсқасы ойыншыларда қалады.')
            messages.success(request, 'Решение отправлено ученику. Текущая версия игры осталась опубликованной.')
        return redirect('workshop_review')
    if action == 'publish':
        first = game.published_at is None
        game.status, game.published_at = 'published', game.published_at or timezone.now()
        game.save()
        if first:
            CoinTransaction.objects.get_or_create(
                student=st, key=f'ws:pub:{game.id}',
                defaults=dict(kind='workshop', amount=PUBLISH_BONUS, note=f'Игра «{game.title[:60]}» опубликована', at=timezone.now()))
        _notify(st, f'🎮 Твоя игра «{game.title}» опубликована в Мастерской!'
                    + (f' +{PUBLISH_BONUS} монет. За каждого нового игрока — ещё +{PLAYER_COINS}.' if first else '')
                    + (f' Комментарий: {comment}' if comment else ''),
                f'🎮 «{game.title}» ойының Шеберханада жарияланды!'
                + (f' +{PUBLISH_BONUS} монета. Әр жаңа ойыншы үшін тағы +{PLAYER_COINS}.' if first else '')
                + (f' Пікір: {comment}' if comment else ''))
        messages.success(request, f'Опубликовано: «{game.title}».')
    elif action in ('revision', 'reject'):
        if not comment and action == 'revision':                # отклонить можно без комментария
            messages.error(request, 'Напишите комментарий — что нужно исправить.')
            return redirect('workshop_game', game_id=game.id)
        game.status = action
        game.save()
        if action == 'revision':
            _notify(st, f'🛠 Игру «{game.title}» нужно доработать: {comment}', f'🛠 «{game.title}» ойынын түзету керек: {comment}')
        else:
            _notify(st, f'Игра «{game.title}» не принята.' + (f' Комментарий: {comment}' if comment else ''),
                    f'«{game.title}» ойыны қабылданбады.' + (f' Пікір: {comment}' if comment else ''))
        messages.success(request, 'Решение отправлено ученику.')
    elif action == 'unpublish':
        game.status = 'revision'
        game.save()
        _notify(st, f'Игра «{game.title}» снята с публикации: {comment or "нужно доработать"}',
                f'«{game.title}» ойыны жариялаудан алынды: {comment or "түзету керек"}')
        messages.success(request, 'Игра снята с публикации.')
    return redirect('workshop_review')


@login_required
@require_POST
def workshop_withdraw(request, game_id):
    """Ученик (команда) отзывает игру с проверки — она снова становится черновиком."""
    game = get_object_or_404(WorkshopGame.objects.defer('blob', 'upd_blob'), id=game_id, status='pending')
    if not _is_team(request, game):
        raise Http404
    game.status = 'draft'
    game.save(update_fields=['status'])
    messages.success(request, 'Проверка отменена — игра снова в черновиках. Исправьте и отправьте ещё раз, когда будет готово.')
    return redirect('workshop_edit', game_id=game.id)
