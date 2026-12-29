# -*- coding: utf-8 -*-
"""Оформление редактора кода («Настройки компилятора»): тема, шрифт, курсор, эффект, размер букв.
price=0 — бесплатно всем; остальное за монеты. Что куплено, видно по истории монет: ключ «buy:editor:<вид>:<ключ>».
Сами цвета — в contest/static/editor/look.css, эффекты — в look.js."""
import json
from urllib.parse import quote, unquote

from .models import CoinTransaction, Student

CATALOG = {
    'theme': {
        'night': dict(price=0, ru='Ночь', kk='Түн'),
        'day': dict(price=0, ru='День', kk='Күндіз'),
        'contrast': dict(price=0, ru='Чёткая', kk='Айқын'),
        'sakura': dict(price=200, ru='Сакура', kk='Сакура'),
        'dala': dict(price=200, ru='Закат в степи', kk='Даладағы кеш'),
        'matrix': dict(price=250, ru='Зелёный код', kk='Жасыл код'),
        'snow': dict(price=300, ru='Снежная ночь', kk='Қарлы түн'),
        'neon': dict(price=300, ru='Неон', kk='Неон'),
        'cosmos': dict(price=400, ru='Космос', kk='Ғарыш'),
    },
    'font': {
        'std': dict(price=0, ru='Обычный', kk='Қалыпты'),
        'jet': dict(price=0, ru='JetBrains', kk='JetBrains'),
        'fira': dict(price=0, ru='Fira Code', kk='Fira Code'),
        'pixel': dict(price=200, ru='Пиксельный', kk='Пиксельді'),
    },
    'cursor': {
        'line': dict(price=0, ru='Линия', kk='Сызық'),
        'block': dict(price=0, ru='Блок', kk='Блок'),
        'neon': dict(price=100, ru='Неоновый', kk='Неонды'),
        'rainbow': dict(price=200, ru='Радуга', kk='Кемпірқосақ'),
    },
    'fx': {
        'none': dict(price=0, ru='Без эффекта', kk='Эффектсіз'),
        'sparks': dict(price=300, ru='Искры', kk='Ұшқындар'),
        'stars': dict(price=300, ru='Звёздочки', kk='Жұлдызшалар'),
    },
}
TITLES = {'theme': ('Цвета', 'Түстер'), 'font': ('Шрифт', 'Қаріп'), 'cursor': ('Курсор', 'Курсор'), 'fx': ('Эффект при наборе', 'Теру эффектісі')}
DEFAULT = {'theme': 'night', 'font': 'std', 'cursor': 'line', 'fx': 'none', 'size': 14, 'wrap': False, 'line': False}
SIZES = (12, 26)
COOKIE = 'ed_look'


def item(full):
    """'theme:neon' → (вид, ключ, товар) или None."""
    kind, _, key = str(full or '').partition(':')
    it = CATALOG.get(kind, {}).get(key)
    return (kind, key, it) if it else None


def owned(student):
    """Множество 'вид:ключ'. Учителю (student=None) доступно всё."""
    if student is None:
        return {f'{k}:{x}' for k, items in CATALOG.items() for x in items}
    free = {f'{k}:{x}' for k, items in CATALOG.items() for x, it in items.items() if not it['price']}
    keys = CoinTransaction.objects.filter(student=student, key__startswith='buy:editor:').values_list('key', flat=True)
    return free | {k[len('buy:editor:'):] for k in keys if item(k[len('buy:editor:'):])}


def clean(look, mine):
    """Только известные настройки; чего нет у ученика — заменяется на обычное."""
    look = look if isinstance(look, dict) else {}
    out = dict(DEFAULT)
    for kind in CATALOG:
        if isinstance(look.get(kind), str) and f'{kind}:{look[kind]}' in mine:
            out[kind] = look[kind]
    if type(look.get('size')) is int:
        out['size'] = min(max(look['size'], SIZES[0]), SIZES[1])
    for k in ('wrap', 'line'):
        out[k] = look.get(k) is True
    return out


def state(request):
    """(student, look, owned) для этой страницы."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return None, dict(DEFAULT), set()
    student = None if user.is_staff else Student.objects.filter(user=user).first()
    mine = owned(student)
    if student is not None:
        raw = student.editor_look
    else:
        try:
            raw = json.loads(unquote(request.COOKIES.get(COOKIE, '')))
        except ValueError:
            raw = {}
    return student, clean(raw, mine), mine


def save(student, look, response):
    if student is not None:
        student.editor_look = look
        student.save(update_fields=['editor_look'])
    else:
        response.set_cookie(COOKIE, quote(json.dumps(look)), max_age=365 * 24 * 3600, samesite='Lax')


def groups(mine, lang='ru'):
    kk = lang == 'kk'
    return [{'kind': k, 'title': TITLES[k][1 if kk else 0],
             'items': [{'key': x, 'title': it['kk'] if kk else it['ru'], 'price': it['price'], 'owned': f'{k}:{x}' in mine}
                       for x, it in items.items()]} for k, items in CATALOG.items()]
