"""Новогодний адвент-календарь 2027: окошко на каждый день с 24 по 31 декабря.
В окошке — задача дня; кто решил её на 10/10, забирает подарок окошка (монеты, новогодний баннер или аватар).
Прошедшие окошки можно открывать и позже — до 7 января 23:59. Задачи скрыты из каталога (hidden=True):
открыть их можно только через календарь и только начиная с их дня."""
import json
import os
from datetime import date, datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

TAG = 'Адвент 2027'
KEY = 'adv27'
DAYS = list(range(24, 32))
ENDS = '2027-01-07 23:59:59'
# подарки окошек: список (вид, ключ/сумма)
REWARDS = {
    24: [('coins', 30)],
    25: [('banner', 'ny_snow')],
    26: [('coins', 50)],
    27: [('avatar', 'ny_cat')],
    28: [('banner', 'ny_garland')],
    29: [('coins', 70)],
    30: [('avatar', 'ny_robot')],
    31: [('avatar', 'ny_panda'), ('banner', 'ny_night'), ('coins', 100)],
}
_titles = None


def titles():
    """День → название задачи (из contest/data/advent27_tasks.json)."""
    global _titles
    if _titles is None:
        path = os.path.join(os.path.dirname(__file__), 'data', 'advent27_tasks.json')
        with open(path, encoding='utf-8') as f:
            _titles = {t['day']: t['title'] for t in json.load(f)}
    return _titles


def today(now=None):
    return timezone.localtime(now or timezone.now()).date()


def ends_at():
    return timezone.make_aware(datetime.strptime(ENDS, '%Y-%m-%d %H:%M:%S'))


def is_open(now=None):
    return (now or timezone.now()) <= ends_at()


def unlocked(day, now=None):
    return day in DAYS and today(now) >= date(2026, 12, day)


def opens_at(day):
    return timezone.make_aware(datetime(2026, 12, day))


def tasks():
    """День → Task."""
    from .models import Task
    by_title = {t.title: t for t in Task.objects.filter(tags__name=TAG)}
    return {d: by_title[t] for d, t in titles().items() if t in by_title}


def day_of(task):
    """День окошка задачи или None, если задача не из календаря."""
    for d, t in titles().items():
        if t == task.title and task.tags.filter(name=TAG).exists():
            return d
    return None


def task_allowed(task, now=None):
    """Скрытую задачу календаря ученик может открыть начиная с её дня."""
    d = day_of(task)
    return d is not None and unlocked(d, now)


def solved_ids(student):
    from .models import Submission
    if student is None:
        return set()
    return set(Submission.objects.filter(student=student, is_graded=True, score=10, task__tags__name=TAG)
               .values_list('task_id', flat=True))


def claimed(student):
    from .models import LootCase
    if student is None:
        return set()
    return {int(k.rsplit('-', 1)[1]) for k in
            LootCase.objects.filter(student=student, key__startswith=KEY + '-').values_list('key', flat=True)}


def claim(student, day, now=None):
    """Забрать подарок окошка. Возвращает список выданных призов или None (нельзя / уже забран)."""
    from . import avatars, banners
    from .models import CoinTransaction, LootCase
    if day not in DAYS or not unlocked(day, now) or not is_open(now):
        return None
    task = tasks().get(day)
    if task is None or task.id not in solved_ids(student):
        return None
    try:
        with transaction.atomic():
            case = LootCase.objects.create(student=student, key=f'{KEY}-{day}', opened_at=timezone.now(), rarity='advent')
            prizes = REWARDS[day]
            for kind, value in prizes:
                if kind == 'coins':
                    CoinTransaction.objects.get_or_create(
                        student=student, key=f'advent:{day}',
                        defaults=dict(kind='case', amount=value, note=f'Адвент-календарь: окошко {day} декабря', at=timezone.now()))
                elif kind == 'avatar':
                    avatars.give(student, value)
                elif kind == 'banner':
                    banners.give(student, value)
            case.prize_kind = prizes[0][0] if len(prizes) == 1 else 'set'
            case.prize_key = ','.join(str(v) for _k, v in prizes)
            case.save(update_fields=['prize_kind', 'prize_key'])
    except IntegrityError:
        return None
    return prizes


def prize_view(kind, value, kk=False):
    """Как показать приз: иконка/картинка и подпись."""
    from . import avatars, banners
    if kind == 'coins':
        return {'kind': 'coins', 'amount': value, 'title': f'{value} ' + ('монета' if kk else 'монет')}
    if kind == 'avatar':
        a = avatars.BY_KEY[value]
        return {'kind': 'avatar', 'key': value, 'img': avatars.img_url(a), 'title': a['kk' if kk else 'ru']}
    b = banners.CATALOG[value]
    return {'kind': 'banner', 'key': value, 'title': b['kk' if kk else 'ru']}
