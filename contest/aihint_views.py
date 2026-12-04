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


def ai_status(request):
    """Для учителей и админа: найден ли ключ ИИ и отвечает ли Claude (сам ключ не показываем)."""
    import json, os, urllib.error, urllib.request
    from django.http import Http404, HttpResponse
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
    html = '<meta charset="utf-8"><title>ИИ — проверка</title><div style="font:16px system-ui;max-width:640px;margin:40px auto">' \
           '<h2>🤖 ИИ-подсказки — проверка</h2><table cellpadding="8">' + ''.join(
               f'<tr><td><b>{a}</b></td><td>{b}</td></tr>' for a, b in rows) + '</table></div>'
    return HttpResponse(html)
