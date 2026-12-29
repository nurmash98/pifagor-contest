# -*- coding: utf-8 -*-
"""Ученики: страница ученика, которую видят другие, поиск, подписки и лента подписок.

Чужим показываем только то, чем можно гордиться: решённые задачи, игры, проекты, значки, места в Зале славы.
Оценки, СОР/СОЧ (и значки за них), код, неудачные попытки, логин и время захода — никогда. Гостю раздел закрыт."""
from collections import defaultdict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Min, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import coins
from .badges import CATALOG
from .guest import me
from .models import Attempt, Follow, GameGenWork, HallEntry, LootCase, Startup, Student, StudentBadge, Submission, WorkshopGame

WEEKS = 26
MAX_FOLLOWS = 300
MAX_FOUND = 60
RANKS = {b['key']: b for b in CATALOG if b['kind'] == 'tasks'}


def _lang(request):
    from .views import _get_content_lang
    return _get_content_lang(request)


def visible():
    return Student.objects.filter(user__is_active=True, user__is_staff=False)


def games_of(students):
    return WorkshopGame.objects.filter(status='published').filter(Q(author__in=students) | Q(members__in=students)).distinct().defer('html', 'blob', 'upd_blob', 'upd')


def startups_of(students):
    return Startup.objects.filter(status='published').filter(Q(author__in=students) | Q(members__in=students)).distinct().defer('pdf')


def with_solved(students, my_follows=()):
    """Карточки списка: сколько решено (для ранга и рамки) и подписан ли я."""
    students = list(students)
    n = dict(Submission.objects.filter(student__in=students, is_graded=True, score=10).values('student')
             .annotate(n=Count('id')).order_by().values_list('student', 'n'))
    for s in students:
        s.solved, s.followed = n.get(s.id, 0), s.id in my_follows
    return students


def solve_counts(students, since=None):
    """{(ученик, день): сколько задач впервые решено на 10/10}."""
    qs = (Attempt.objects.filter(submission__student__in=students, submission__is_graded=True, submission__score=10, score=10)
          .values('submission_id', 'submission__student_id').annotate(t=Min('submitted_at')).order_by())
    if since:
        qs = qs.filter(t__gte=since)
    out = defaultdict(int)
    for r in qs:
        out[(r['submission__student_id'], timezone.localtime(r['t']).date())] += 1
    return out


def feed(students, days=30, limit=30, kk=False):
    """Последние события учеников, новые сверху."""
    by_id, since = {s.id: s for s in students}, timezone.now() - timedelta(days=days)
    out = []
    for (sid, day), n in solve_counts(students, since).items():
        out.append(dict(st=by_id[sid], day=day, icon='check-lg', c='#008b42', url='', text=f'{n} есеп шешілді' if kk else f'Решено задач: {n}'))
    for qs, name, icon, c, ru, kz in ((games_of(students), 'workshop_game', 'joystick', '#6236d6', 'Новая игра', 'Жаңа ойын'),
                                      (startups_of(students), 'startup_detail', 'rocket-takeoff-fill', '#2a55c8', 'Новый проект', 'Жаңа жоба')):
        for g in qs.filter(published_at__gte=since).prefetch_related('members'):
            for sid in {g.author_id, *(m.id for m in g.members.all())} & set(by_id):
                out.append(dict(st=by_id[sid], day=timezone.localtime(g.published_at).date(), icon=icon, c=c,
                                url=reverse(name, args=[g.id]), text=f'{kz if kk else ru}: «{g.title}»'))
    for b in StudentBadge.objects.filter(student__in=students, key__in=RANKS, awarded_at__gte=since):
        r = RANKS[b.key]
        out.append(dict(st=by_id[b.student_id], day=timezone.localtime(b.awarded_at).date(), icon='award-fill', c='#c26a00', url='',
                        text=(f'Жаңа атақ: {r["kk"]}' if kk else f'Новое звание: {r["ru"]}')))
    out.sort(key=lambda e: e['day'], reverse=True)
    return out[:limit]


def heat(student):
    """Активность по дням за полгода: столбик — неделя, цвет — сколько задач решено."""
    today = timezone.localdate()
    first = today - timedelta(days=today.weekday() + 7 * (WEEKS - 1))
    got = {d: n for (_s, d), n in solve_counts([student]).items() if d >= first}
    cells = []
    for i in range(7 * WEEKS):
        d = first + timedelta(days=i)
        n = got.get(d, 0)
        cells.append({'d': d, 'n': n, 'l': 0 if not n else 1 if n < 2 else 2 if n < 4 else 3 if n < 7 else 4, 'future': d > today})
    return cells, sum(got.values()), len(got)


@login_required
def person(request, sid):
    st = get_object_or_404(Student.objects.select_related('user'), id=sid)
    if st.user.is_staff or not (st.user.is_active or request.user.is_staff):
        raise Http404
    kk, mine = _lang(request) == 'kk', me(request)
    solved = Submission.objects.filter(student=st, is_graded=True, score=10).count()
    cells, half_year, active_days = heat(st)
    badges = [{**b, 'title': b['kk'] if kk else b['ru']} for b in RANKS.values() if solved >= b['need']]
    return render(request, 'person.html', {
        'st': st, 'solved': solved, 'is_me': mine is not None and mine.id == st.id, 'can_follow': mine is not None and mine.id != st.id,
        'followed': mine is not None and Follow.objects.filter(follower=mine, target=st).exists(),
        'n_followers': st.followers.filter(follower__user__is_active=True).count(), 'n_follows': st.follows.filter(target__user__is_active=True).count(),
        'fire': coins.streak(st.id)[0], 'cells': cells, 'half_year': half_year, 'active_days': active_days,
        'games': games_of([st]).annotate(players=Count('plays', distinct=True), rating=Avg('plays__stars')),
        'startups': startups_of([st]).annotate(rating=Avg('votes__stars')),
        'badges': badges, 'hall': HallEntry.objects.filter(student=st, kind='student').order_by('-year', '-quarter'),
        'gg': GameGenWork.objects.filter(user=st.user, solved_at__isnull=False).exclude(key__startswith='my:').count(),
        'cases': LootCase.objects.filter(student=st).count(), 'feed': feed([st], limit=8, kk=kk), 'kk': kk})


@login_required
def people(request):
    kk, mine = _lang(request) == 'kk', me(request)
    q, cls = ' '.join(request.GET.get('q', '').split())[:60], request.GET.get('cls', '')[:10]
    follows = set(Follow.objects.filter(follower=mine).values_list('target_id', flat=True)) if mine else set()
    classes = sorted({c for c in visible().values_list('school_class', flat=True) if c},
                     key=lambda c: (int(''.join(x for x in c if x.isdigit()) or 0), c))
    ctx = {'q': q, 'cls': cls, 'classes': classes, 'mine': mine, 'kk': kk}
    if q or cls:
        qs = visible().order_by('full_name')
        if cls:
            qs = qs.filter(school_class=cls)
        words = q.casefold().split()              # SQLite не умеет искать кириллицу без учёта регистра
        ids = [i for i, name in qs.values_list('id', 'full_name') if all(w in name.casefold() for w in words)]
        ctx['found_n'] = len(ids)
        ctx['found'] = with_solved(visible().filter(id__in=ids[:MAX_FOUND]).order_by('full_name'), follows)
        ctx['max'] = MAX_FOUND
    elif mine:
        new = set(Follow.objects.filter(target=mine, seen=False).values_list('follower_id', flat=True))
        fans = with_solved(visible().filter(follows__target=mine).order_by('-follows__at'), follows)
        for s in fans:
            s.is_new = s.id in new
        targets = with_solved(visible().filter(followers__follower=mine).order_by('full_name'), follows)
        ctx.update({'targets': targets, 'fans': fans, 'feed': feed(targets, days=14, limit=20, kk=kk) if targets else []})
        if not targets:
            ctx['mates'] = with_solved(visible().filter(school_class=mine.school_class).exclude(id=mine.id).order_by('full_name')[:12], follows)
        if new:
            Follow.objects.filter(target=mine, seen=False).update(seen=True)
    return render(request, 'people.html', ctx)


@login_required
@require_POST
def follow(request, sid):
    mine, kk = me(request), _lang(request) == 'kk'
    target = get_object_or_404(visible(), id=sid)
    if mine is not None and mine.id != target.id:
        if request.POST.get('on') == '1':
            if Follow.objects.filter(follower=mine).count() >= MAX_FOLLOWS:
                messages.warning(request, 'Жазылым тым көп.' if kk else f'Можно подписаться не больше чем на {MAX_FOLLOWS} учеников.')
            else:
                Follow.objects.get_or_create(follower=mine, target=target)
        else:
            Follow.objects.filter(follower=mine, target=target).delete()
    if request.POST.get('back') == 'people':
        return redirect('people')
    return redirect('person', target.id)
