# -*- coding: utf-8 -*-
"""Обои нового дизайна. price=0 — бесплатно всегда. Остальные бесплатны, пока админ не включит продажу
(SiteSettings.walls_sale); кто взял бесплатно — у того они остаются. Картинки: contest/static/os/wall-<key>-<light|dark>.svg."""
from .models import SiteSettings

# dark=True — картинка тёмная в любой теме: подписи под иконками белые
CATALOG = {
    '1': dict(price=0, ru='Алатау', kk='Алатау', dark=False),
    '2': dict(price=0, ru='Рассвет в горах', kk='Таудағы таң', dark=False),
    '3': dict(price=0, ru='Зелёные горы', kk='Жасыл таулар', dark=False),
    '4': dict(price=600, ru='Космос', kk='Ғарыш', dark=True),
    '5': dict(price=500, ru='Дала', kk='Дала', dark=False),
    '6': dict(price=800, ru='Вечерний Алматы', kk='Кешкі Алматы', dark=True),
}
DEFAULT = '1'
FREE = [k for k, w in CATALOG.items() if not w['price']]


def owned(student):
    """Какие обои может поставить ученик. Учителю и админу (student=None) — все."""
    if student is None:
        return set(CATALOG)
    return set(FREE) | {k for k in (student.owned_walls or '').split(',') if k in CATALOG}


def give(student, key):
    got = [k for k in (student.owned_walls or '').split(',') if k]
    if key not in got:
        student.owned_walls = ','.join(got + [key])


def current(request, student):
    """Обои пользователя: у ученика — в базе, у учителя — в cookie браузера."""
    key = student.wallpaper if student is not None else request.COOKIES.get('wall', '')
    return key if key in owned(student) else DEFAULT


def on_sale():
    return SiteSettings.get().walls_sale


def shop_rows(student, balance, lang='ru'):
    sale, mine = on_sale(), owned(student)
    now = student.wallpaper if student is not None else ''
    now = now if now in mine else DEFAULT
    return [{'key': k, 'title': w['kk'] if lang == 'kk' else w['ru'], 'price': w['price'], 'owned': k in mine, 'on': k == now,
             'free_now': not sale, 'short': max(w['price'] - balance, 0) if sale else 0} for k, w in CATALOG.items()]
