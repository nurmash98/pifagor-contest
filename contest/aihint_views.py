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


def state(student, task=None, code=None, lang='ru'):
    """Для страницы задачи: включено ли, осталась ли бесплатная на сегодня; готовая подсказка к текущему коду
    (на языке страницы — при смене языка показывается перевод без нового запроса)."""
    from .hints import ai_cached
    if student is None or not ai_enabled():
        return None
    free = not CoinTransaction.objects.filter(student=student, key=_free_key()).exists()
    last = ai_cached(task, code, lang) if task is not None and code else None
    return {'free': free, 'price': PRICE, 'per_day': AI_PER_DAY, 'last': last}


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
    from .views import _get_content_lang
    lang = 'kk' if _get_content_lang(request) == 'kk' else 'ru'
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


# Цены за 1 млн токенов, USD (platform.claude.com, октябрь 2026). Haiku 5.5 — для запросов до 100K токенов.
MODEL_PRICES = [
    ('claude-haiku-5-5', 'Haiku 5.5', 0.10, 0.50),
    ('claude-haiku-4-5', 'Haiku 4.5', 1.00, 5.00),
    ('claude-sonnet-5-5', 'Sonnet 5.5', 2.00, 10.00),
    ('claude-opus-5-5', 'Opus 5.5', 4.00, 20.00),
    ('claude-fable-5-1', 'Fable 5.1', 10.00, 50.00),
]
USD_KZT = 455           # примерный курс, для перевода в тенге
EST_IN, EST_OUT = 1500, 700     # оценка токенов на подсказку, пока нет своих данных


def _price(model):
    for mid, _n, pi, po in MODEL_PRICES:
        if mid == model:
            return pi, po
    return MODEL_PRICES[0][2], MODEL_PRICES[0][3]


def _cost(inp, out, model):
    pi, po = _price(model)
    return (inp * pi + out * po) / 1_000_000


def ai_stats(now=None):
    """Сводка по ИИ-подсказкам для страницы аналитики."""
    from datetime import timedelta
    from django.db.models import Count, Q, Sum
    from .hints import AI_MODEL
    from .models import AiCall, CoinTransaction, HintUse
    now = now or timezone.now()
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    periods = [('Сегодня', today), ('7 дней', now - timedelta(days=7)), ('30 дней', now - timedelta(days=30)), ('Всё время', None)]
    rows = []
    for label, since in periods:
        qs = AiCall.objects.all() if since is None else AiCall.objects.filter(at__gte=since)
        agg = qs.aggregate(
            total=Count('id'), paid_calls=Count('id', filter=Q(cached=False, ok=True)), cached=Count('id', filter=Q(cached=True)),
            fails=Count('id', filter=Q(ok=False)), inp=Sum('input_tokens'), out=Sum('output_tokens'),
            students=Count('student', distinct=True))
        usd = sum(_cost(r['input_tokens'], r['output_tokens'], r['model'] or AI_MODEL)
                  for r in qs.filter(cached=False).values('input_tokens', 'output_tokens', 'model'))
        tx = CoinTransaction.objects.filter(kind='aihint')
        hu = HintUse.objects.filter(level=4)
        if since is not None:
            tx, hu = tx.filter(at__gte=since), hu.filter(at__gte=since)
        rows.append(dict(label=label, usd=usd, kzt=usd * USD_KZT, coins=-(tx.aggregate(s=Sum('amount'))['s'] or 0),
                         task_hints=tx.count(), free_hints=tx.filter(amount=0).count(), room_hints=hu.count(),
                         **{k: (v or 0) for k, v in agg.items()}))
    real = AiCall.objects.filter(cached=False, ok=True, output_tokens__gt=0).aggregate(n=Count('id'), i=Sum('input_tokens'), o=Sum('output_tokens'))
    if real['n']:
        avg_in, avg_out, measured = real['i'] / real['n'], real['o'] / real['n'], real['n']
    else:
        avg_in, avg_out, measured = EST_IN, EST_OUT, 0
    month_calls = rows[2]['paid_calls'] or 0
    models = []
    for mid, name, pi, po in MODEL_PRICES:
        one = (avg_in * pi + avg_out * po) / 1_000_000
        models.append(dict(id=mid, name=name, pi=pi, po=po, one_usd=one, one_kzt=one * USD_KZT, k_usd=one * 1000,
                           k_kzt=one * 1000 * USD_KZT, month_usd=one * month_calls, current=(mid == AI_MODEL)))
    days = []
    for d in range(13, -1, -1):
        a = today - timedelta(days=d)
        q = AiCall.objects.filter(at__gte=a, at__lt=a + timedelta(days=1))
        days.append(dict(day=timezone.localtime(a).strftime('%d.%m'), calls=q.filter(cached=False).count(), cached=q.filter(cached=True).count()))
    peak = max([x['calls'] + x['cached'] for x in days] + [1])
    for x in days:
        x['h1'], x['h2'] = round(100 * x['calls'] / peak), round(100 * x['cached'] / peak)
    top = (AiCall.objects.filter(at__gte=now - timedelta(days=30), student__isnull=False).values('student__full_name', 'student__school_class')
           .annotate(n=Count('id'), real=Count('id', filter=Q(cached=False))).order_by('-n')[:10])
    by_source = {r['source']: r['n'] for r in AiCall.objects.filter(at__gte=now - timedelta(days=30)).values('source').annotate(n=Count('id'))}
    return dict(rows=rows, models=models, avg_in=round(avg_in), avg_out=round(avg_out), measured=measured, days=days, top=list(top),
                by_source=by_source, usd_kzt=USD_KZT, model=AI_MODEL, month_calls=month_calls,
                logging_since=AiCall.objects.order_by('at').values_list('at', flat=True).first())


def ai_status(request):
    """Для учителей и админа: найден ли ключ ИИ и отвечает ли Claude (сам ключ не показываем)."""
    import json, os, urllib.error, urllib.request
    from django.http import Http404
    from django.utils.html import escape
    from .hints import AI_MODEL
    if not (request.user.is_authenticated and request.user.is_staff):
        raise Http404
    key = os.environ.get('ANTHROPIC_API_KEY', '')
    rows = [('Ключ найден', '✅ да (…' + escape(key[-4:]) + ')' if key else '❌ нет — сайт не видит ANTHROPIC_API_KEY'),
            ('Модель', escape(AI_MODEL))]
    if key:
        body = json.dumps({'model': AI_MODEL, 'max_tokens': 20,
                           'messages': [{'role': 'user', 'content': 'Ответь одним словом: работает?'}]}).encode()
        req = urllib.request.Request('https://api.anthropic.com/v1/messages', data=body, method='POST', headers={
            'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode())
            text = ''.join(b.get('text', '') for b in data.get('content', []) if b.get('type') == 'text')
            rows.append(('Проверка ИИ', '✅ отвечает: «' + escape(text.strip()[:60]) + '»'))
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode()).get('error', {}).get('message', '')
            except Exception:
                msg = ''
            rows.append(('Проверка ИИ', f'❌ ошибка {e.code}: ' + escape(msg[:200])))
        except Exception as e:
            rows.append(('Проверка ИИ', '❌ нет связи: ' + escape(str(e)[:200])))
    from django.shortcuts import render
    return render(request, 'ai_status.html', dict(ai_stats(), status_rows=rows))
