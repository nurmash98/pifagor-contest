"""Страница адвент-календаря и «забрать подарок» (contest/advent.py)."""
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone

from . import advent
from .models import Student, Teacher


@login_required
def advent_page(request):
    from .views import _get_content_lang
    lang = _get_content_lang(request)
    kk = lang == 'kk'
    student = Student.objects.filter(user=request.user).first()
    is_teacher = student is None and (request.user.is_staff or Teacher.objects.filter(user=request.user).exists())
    tasks = advent.tasks()
    solved, got = advent.solved_ids(student), advent.claimed(student)
    now = timezone.now()
    windows = []
    for d in advent.DAYS:
        t = tasks.get(d)
        open_ = advent.unlocked(d, now)
        if not open_:
            state = 'locked'
        elif d in got:
            state = 'claimed'
        elif t and t.id in solved:
            state = 'ready'
        else:
            state = 'open'
        show_prize = state == 'claimed' or is_teacher
        windows.append({
            'day': d, 'state': state, 'opens_iso': advent.opens_at(d).isoformat(),
            'task': t if (open_ or is_teacher) else None,
            'title': (t.title_kk or t.title) if (t and kk) else (t.title if t else ''),
            'level': t.level if t else '',
            'url': (reverse('task_detail', args=[t.id]) + '?back=' + reverse('advent')) if t and (open_ or is_teacher) else '',
            'prizes': [advent.prize_view(k, v, kk) for k, v in advent.REWARDS[d]] if show_prize else [],
            'big': d == 31,
        })
    done = sum(1 for w in windows if w['state'] == 'claimed')
    return render(request, 'advent.html', {
        'windows': windows, 'student': student, 'is_teacher': is_teacher, 'done': done, 'total': len(advent.DAYS),
        'ends_iso': advent.ends_at().isoformat(), 'open': advent.is_open(now),
        'ready': sum(1 for w in windows if w['state'] == 'ready'),
    })


@login_required
def advent_claim(request):
    if request.method != 'POST':
        raise Http404
    from .views import _get_content_lang
    student = get_object_or_404(Student, user=request.user)
    day = request.POST.get('day', '')
    if not day.isdigit():
        raise Http404
    prizes = advent.claim(student, int(day))
    if prizes is None:
        return JsonResponse({'ok': False, 'error': 'Сначала решите задачу этого окошка на 10/10.'}, status=400)
    kk = _get_content_lang(request) == 'kk'
    return JsonResponse({'ok': True, 'day': int(day), 'prizes': [advent.prize_view(k, v, kk) for k, v in prizes]})
