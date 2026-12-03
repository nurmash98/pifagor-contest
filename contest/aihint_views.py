# -*- coding: utf-8 -*-
"""ИИ-наставник на странице задачи: после неудачной отправки ученик просит подсказку.
ИИ видит условие, код и проваленный тест и даёт короткую наводку, а не готовое решение.
Первая подсказка за день — бесплатно, каждая следующая — 1 монета. На СОР/СОЧ/олимпиадах не работает."""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import coins
from .hints import AI_PER_DAY, ai_enabled, ai_hint, last_fail
from .models import CoinTransaction, Student, Submission, Task

PRICE = 1


def _free_key(day=None):
    return f'aihint-free:{(day or timezone.localdate()).isoformat()}'


def state(student):
    """Для страницы задачи: включено ли, осталась ли бесплатная на сегодня, баланс."""
    if student is None or not ai_enabled():
        return None
    free = not CoinTransaction.objects.filter(student=student, key=_free_key()).exists()
    return {'free': free, 'price': PRICE, 'per_day': AI_PER_DAY}


@login_required
@require_POST
def task_ai_hint(request, task_id):
    st = Student.objects.filter(user=request.user).first()
    if st is None or not ai_enabled():
        return JsonResponse({'error': 'off'})
    if getattr(request, 'active_exam_attempt', None) is not None:          # идёт СОР/СОЧ/олимпиада
        return JsonResponse({'error': 'exam'})
    task = Task.objects.filter(id=task_id, hidden=False).first()           # олимпиадные задачи — без подсказок
    if task is None:
        return JsonResponse({'error': 'exam'})
    sub = Submission.objects.filter(student=st, task=task).exclude(autotest_total=None).only('code', 'autotest_passed', 'autotest_total').first()
    if sub is None or not (sub.code or '').strip():
        return JsonResponse({'error': 'nosub'})
    if sub.autotest_total and sub.autotest_passed >= sub.autotest_total:
        return JsonResponse({'error': 'solved'})
    lang = request.session.get('content_lang') or request.COOKIES.get('content_lang') or 'ru'
    lang = 'kk' if lang == 'kk' else 'ru'
    free = not CoinTransaction.objects.filter(student=st, key=_free_key()).exists()
    if not free and coins.balance(st) < PRICE:
        return JsonResponse({'error': 'money', 'price': PRICE})
    text, err = ai_hint(task, st, sub.code, last_fail(st, task, lang), lang)
    if not text:
        return JsonResponse({'error': err or 'fail'})                     # ничего не списываем
    paid = 'none'
    if err != 'cached':
        now = timezone.now()
        if free:
            _, created = CoinTransaction.objects.get_or_create(student=st, key=_free_key(), defaults=dict(
                kind='aihint', amount=0, note=f'ИИ-подсказка (бесплатная): {task.title}'[:200], at=now))
            paid = 'free' if created else 'none'
        if paid == 'none' and not free:
            CoinTransaction.objects.create(student=st, key=f'aihint:{task.id}:{int(now.timestamp() * 1000)}', kind='aihint',
                                           amount=-PRICE, note=f'ИИ-подсказка: {task.title}'[:200], at=now)
            paid = 'coin'
    return JsonResponse({'text': text, 'paid': paid, 'balance': coins.balance(st), 'free_left': False if paid != 'none' or not free else True})
