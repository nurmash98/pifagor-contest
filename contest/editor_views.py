# -*- coding: utf-8 -*-
"""Страница «Настройки компилятора» (открывается из профиля) и сохранение оформления редактора."""
import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render

from . import coins, editor_look


@login_required
def editor_settings(request):
    from .views import _get_content_lang
    student, look, mine = editor_look.state(request)
    if request.method != 'POST':
        lang = _get_content_lang(request)
        return render(request, 'editor_settings.html', {
            'student': student, 'balance': coins.balance(student), 'groups': editor_look.groups(mine, lang), 'kk': lang == 'kk',
            'sizes': editor_look.SIZES})
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    error = ''
    if data.get('buy'):
        it = editor_look.item(data['buy'])
        if it is None:
            error = 'item'
        elif data['buy'] not in mine:
            if student is not None and coins.spend(student, f'buy:editor:{it[0]}:{it[1]}', it[2]['price'], f'Компилятор: «{it[2]["ru"]}»'):
                mine = editor_look.owned(student)
            else:
                mine = editor_look.owned(student)            # второй клик: уже куплено — не ошибка
                error = '' if data['buy'] in mine else 'coins'
        if not error:
            look = editor_look.clean({**look, it[0]: it[1]}, mine)
    elif isinstance(data.get('look'), dict):
        look = editor_look.clean({**look, **data['look']}, mine)
    resp = JsonResponse({'ok': not error, 'error': error, 'look': look, 'owned': sorted(mine), 'balance': coins.balance(student)})
    if not error:
        editor_look.save(student, look, resp)
    return resp
