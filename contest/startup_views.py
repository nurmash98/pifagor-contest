"""«Стартап-движение»: команды учеников 8–11 классов добавляют свои стартапы (название, что делают, этап,
презентация PDF или ссылка, ссылка на проект и участники). Учитель класса автора (или админ) проверяет и публикует.
Участники команды могут дополнять проект и после публикации (например, добавить ссылку, когда она появится)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from .guest import guest_ok
from .models import Startup, StartupVote
from .teams import MAX_MEMBERS, STARTUP_GRADES, eligible, in_grades, read_members
from .workshop_views import _notify, _review_classes, _student

MAX_PDF = 15_000_000      # 15 МБ

QUICK_COMMENTS = [
    ('Добавь презентацию (PDF или ссылку).', 'Презентацияны қос (PDF немесе сілтеме).'),
    ('Опиши понятнее, что делает проект и для кого.', 'Жоба не істейтінін және кімге арналғанын түсініктірек жаз.'),
    ('Какую проблему решает стартап? Допиши.', 'Стартап қандай мәселені шешеді? Толықтыр.'),
    ('Ссылка не открывается — проверь.', 'Сілтеме ашылмайды — тексер.'),
    ('Укажи всех участников команды.', 'Команданың барлық қатысушыларын көрсет.'),
    ('Есть ошибки в тексте — исправь.', 'Мәтінде қателер бар — түзет.'),
    ('Отличный проект, молодцы!', 'Керемет жоба, жарайсыңдар!'),
]


def _team_ids(sp):
    return {sp.author_id, *sp.members.values_list('id', flat=True)}


def _is_team(request, sp):
    st = _student(request)
    return st is not None and st.id in _team_ids(sp)


def _can_review(user, sp):
    cls = _review_classes(user)
    return cls is None or (cls is not False and sp.author.school_class in cls)


def _review_qs(user, qs):
    cls = _review_classes(user)
    if cls is False:
        return qs.none()
    return qs if cls is None else qs.filter(author__school_class__in=cls)


def _can_view(request, sp):
    return sp.status == 'published' or _can_review(request.user, sp) or _is_team(request, sp)


def _clean_url(raw):
    raw = (raw or '').strip()[:400]
    if not raw:
        return ''
    if not raw.lower().startswith(('http://', 'https://')):
        raw = 'https://' + raw
    return raw if '.' in raw.split('//', 1)[1] and ' ' not in raw else None


@guest_ok
def startup_list(request):
    st = _student(request)
    stage = request.GET.get('stage', '')
    sort = request.GET.get('sort', 'new')
    items = (Startup.objects.filter(status='published').defer('pdf').select_related('author').prefetch_related('members')
             .annotate(rating=Avg('votes__stars'), n_votes=Count('votes')))
    if stage in dict(Startup.STAGE_CHOICES):
        items = items.filter(stage=stage)
    items = items.order_by('-rating', '-n_votes', '-published_at') if sort == 'top' else items.order_by('-published_at')
    mine = (Startup.objects.filter(Q(author=st) | Q(members=st)).distinct().order_by('-updated_at') if st else [])
    can_review = _review_classes(request.user) is not False
    queue = _review_qs(request.user, Startup.objects.filter(status='pending')).select_related('author').order_by('submitted_at') \
        if can_review else []
    return render(request, 'startup_list.html', {
        'items': items, 'sort': sort, 'mine': mine, 'st': st, 'stage': stage, 'stages': Startup.STAGE_CHOICES,
        'can_create': in_grades(st, STARTUP_GRADES), 'is_admin': can_review, 'queue': queue})


def _read_form(request, sp):
    sp.title = (request.POST.get('title') or '').strip()[:100]
    sp.description = (request.POST.get('description') or '').strip()[:2000]
    stage = request.POST.get('stage') or 'idea'
    sp.stage = stage if stage in dict(Startup.STAGE_CHOICES) else 'idea'
    for field, label in (('project_url', 'на проект'), ('presentation_url', 'на презентацию')):
        url = _clean_url(request.POST.get(field))
        if url is None:
            return f'Ссылка {label} выглядит неправильно. Пример: https://example.com'
        setattr(sp, field, url)
    f = request.FILES.get('pdf')
    if f:
        if f.size > MAX_PDF:
            return 'PDF больше 15 МБ. Сожмите файл или дайте ссылку на презентацию.'
        data = f.read()
        if not data.startswith(b'%PDF'):
            return 'Презентация должна быть в формате PDF. Или вставьте ссылку на Canva / Google Slides.'
        sp.pdf, sp.pdf_name, sp.pdf_ver = data, (f.name or 'presentation.pdf')[:120], sp.pdf_ver + 1
    elif request.POST.get('pdf_remove'):
        sp.pdf, sp.pdf_name = None, ''
    if not sp.title or not sp.description:
        return 'Заполните название и описание — что делает ваш стартап.'
    return None


@login_required
def startup_edit(request, sid=None):
    st = _student(request)
    if st is None:
        messages.info(request, 'Добавлять стартапы могут ученики.')
        return redirect('startups')
    if sid:
        sp = get_object_or_404(Startup.objects.select_related('author'), id=sid)
        if not _is_team(request, sp):
            raise Http404
    else:
        if not in_grades(st, STARTUP_GRADES):
            messages.info(request, 'Стартапы добавляют ученики 8–11 классов. Для 5–7 классов — Мастерская игр 🎮')
            return redirect('startups')
        sp = Startup(author=st)
    author = sp.author
    chosen = set(sp.members.values_list('id', flat=True)) if sp.id else set()
    if request.method == 'POST':
        err = _read_form(request, sp)
        members = read_members(request, STARTUP_GRADES, author)
        if err:
            messages.error(request, err)
            chosen = {m.id for m in members}
        else:
            if request.POST.get('submit') and sp.status != 'published':
                sp.status, sp.submitted_at = 'pending', timezone.now()
                messages.success(request, 'Стартап отправлен на проверку. Когда учитель его проверит, придёт уведомление.')
            elif sp.status == 'published':
                messages.success(request, 'Изменения сохранены.')
            else:
                sp.status = 'draft' if sp.status in ('draft', 'rejected') else sp.status
                messages.success(request, 'Черновик сохранён.')
            sp.save()
            sp.members.set(members)
            return redirect('startup_detail', sid=sp.id)
    return render(request, 'startup_edit.html', {
        'sp': sp, 'stages': Startup.STAGE_CHOICES, 'people': eligible(STARTUP_GRADES, exclude=author),
        'chosen': chosen, 'max_members': MAX_MEMBERS, 'is_author': sp.author_id == st.id})


@guest_ok
def startup_detail(request, sid):
    sp = get_object_or_404(Startup.objects.select_related('author').prefetch_related('members').defer('pdf'), id=sid)
    if not _can_view(request, sp):
        raise Http404
    st = _student(request)
    is_team = _is_team(request, sp)
    agg = sp.votes.aggregate(a=Avg('stars'), n=Count('id'))
    my_vote = sp.votes.filter(student=st).values_list('stars', flat=True).first() if st else None
    voters = (sp.votes.select_related('student').order_by('-at') if request.user.is_staff else None)
    return render(request, 'startup_detail.html', {
        'sp': sp, 'is_team': is_team, 'is_admin': _can_review(request.user, sp),
        'can_vote': st is not None and not is_team and sp.status == 'published',
        'rating': round(agg['a'] or 0, 1), 'n_votes': agg['n'], 'my_vote': my_vote, 'voters': voters,
        'has_pdf': Startup.objects.filter(id=sp.id, pdf__isnull=False).exists(), 'quick_comments': QUICK_COMMENTS})


@login_required
@xframe_options_sameorigin
def startup_pdf(request, sid):
    sp = get_object_or_404(Startup.objects.select_related('author'), id=sid)
    if not _can_view(request, sp) or not sp.pdf:
        raise Http404
    resp = HttpResponse(bytes(sp.pdf), content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="startup-%d.pdf"' % sp.id
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Cache-Control'] = 'private, max-age=3600'
    return resp


@login_required
@require_POST
def startup_decide(request, sid):
    sp = get_object_or_404(Startup.objects.select_related('author'), id=sid)
    if not _can_review(request.user, sp):
        raise Http404
    action = request.POST.get('action')
    comment = (request.POST.get('comment') or '').strip()[:1000]
    if action in ('revision', 'reject') and not comment:
        messages.error(request, 'Напишите комментарий — что исправить или почему отклонено.')
        return redirect('startup_detail', sid=sp.id)
    sp.review_comment, sp.reviewed_by = comment, request.user
    team = [sp.author, *sp.members.all()]
    extra_ru, extra_kk = (f' Комментарий: {comment}' if comment else ''), (f' Пікір: {comment}' if comment else '')
    if action == 'publish':
        sp.status, sp.published_at = 'published', sp.published_at or timezone.now()
        ru, kk = f'🚀 Ваш стартап «{sp.title}» опубликован!{extra_ru}', f'🚀 «{sp.title}» стартапыңыз жарияланды!{extra_kk}'
    elif action == 'revision':
        sp.status = 'revision'
        ru, kk = f'🛠 Стартап «{sp.title}» нужно доработать: {comment}', f'🛠 «{sp.title}» стартапын түзету керек: {comment}'
    elif action == 'reject':
        sp.status = 'rejected'
        ru, kk = f'Стартап «{sp.title}» не принят: {comment}', f'«{sp.title}» стартапы қабылданбады: {comment}'
    elif action == 'unpublish':
        sp.status = 'revision'
        ru, kk = (f'Стартап «{sp.title}» снят с публикации: {comment or "нужно доработать"}',
                  f'«{sp.title}» стартапы жариялаудан алынды: {comment or "түзету керек"}')
    else:
        return redirect('startup_detail', sid=sp.id)
    sp.save()
    for member in team:
        _notify(member, ru, kk)
    messages.success(request, 'Решение отправлено команде.')
    return redirect('startups')


@login_required
@require_POST
def startup_rate(request, sid):
    sp = get_object_or_404(Startup.objects.defer('pdf'), id=sid, status='published')
    st = _student(request)
    if st is None or _is_team(request, sp):
        return JsonResponse({'ok': False, 'error': 'Свой стартап оценивать нельзя.'}, status=400)
    try:
        stars = int(request.POST.get('stars'))
    except (TypeError, ValueError):
        stars = 0
    if not 1 <= stars <= 5:
        return JsonResponse({'ok': False, 'error': 'Оценка от 1 до 5.'}, status=400)
    StartupVote.objects.update_or_create(startup=sp, student=st, defaults={'stars': stars})
    agg = sp.votes.aggregate(a=Avg('stars'), n=Count('id'))
    return JsonResponse({'ok': True, 'stars': stars, 'avg': round(agg['a'] or 0, 1), 'votes': agg['n']})


@login_required
@require_POST
def startup_withdraw(request, sid):
    """Команда отзывает стартап с проверки — он снова становится черновиком."""
    sp = get_object_or_404(Startup.objects.defer('pdf'), id=sid, status='pending')
    if not _is_team(request, sp):
        raise Http404
    sp.status = 'draft'
    sp.save(update_fields=['status'])
    messages.success(request, 'Проверка отменена — стартап снова в черновиках.')
    return redirect('startup_edit', sid=sp.id)
