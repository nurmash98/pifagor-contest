"""Кейс за челлендж «Тәуелсіздік 35» (7 из 10 задач). Шансы:
  jackpot 1%  — аватар одного из 4 ағай (ученик выбирает сам);
  legend  5%  — случайный баннер магазина ценой 600–1500 (кроме «Свой баннер»);
  epic   10%  — случайный баннер ценой 400–600 (не вошедший в «легендарные»);
  rare   30%  — 50–100 монет;
  common 54%  — 10–49 монет.
Уже имеющийся баннер/аватар заменяется монетами по его цене."""
import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import CoinTransaction, LootCase

TABLE = [('jackpot', 1), ('legend', 5), ('epic', 10), ('rare', 30), ('common', 54)]
# Новогодние подарки щедрее (челлендж ny27)
TABLE_NY = [('jackpot', 2), ('legend', 8), ('epic', 15), ('rare', 30), ('common', 45)]
TITLES = {'kz35': 'Кейс «Тәуелсіздік 35»', 'ny27': 'Новогодний подарок'}


def table_for(key):
    return TABLE_NY if key.startswith('ny27') else TABLE


def title_for(key):
    return TITLES.get(key.split('-')[0], 'Кейс')
JACKPOT_AVATARS = ['nurmash', 'ernar', 'tilek', 'nurbol']
LABELS = {
    'jackpot': ('Джекпот', 'Джекпот'), 'legend': ('Легендарное', 'Аңыздық'), 'epic': ('Эпическое', 'Эпикалық'),
    'rare': ('Редкое', 'Сирек'), 'common': ('Обычное', 'Қарапайым'),
}
_rng = secrets.SystemRandom()


def roll(table=None):
    x = _rng.uniform(0, 100)
    acc = 0
    for name, p in table or TABLE:
        acc += p
        if x < acc:
            return name
    return 'common'


def banner_pool(rarity):
    """Платные баннеры магазина нужной ценовой группы (скрытые и «Свой баннер» — нет)."""
    from . import banners
    out = []
    for key, b in banners.catalog().items():
        if b.get('kind') != 'paid' or b.get('hidden') or key == 'custom':
            continue
        price = b.get('price') or 0
        if rarity == 'legend' and 600 <= price <= 1500:
            out.append((key, price))
        elif rarity == 'epic' and 400 <= price < 600:
            out.append((key, price))
    return out


def grant(student, key='kz35'):
    """Выдать кейс (один раз). True — выдан сейчас."""
    try:
        with transaction.atomic():
            LootCase.objects.create(student=student, key=key)
        return True
    except IntegrityError:
        return False


def _coins(student, case, amount, note):
    CoinTransaction.objects.get_or_create(
        student=student, key=f'case:{case.key}:{student.id}',
        defaults=dict(kind='case', amount=amount, note=note, at=timezone.now()))


def open_case(student, key='kz35'):
    """Открыть кейс. Возвращает LootCase (уже открытый — тот же результат) или None, если кейса нет."""
    from . import avatars, banners
    with transaction.atomic():
        case = LootCase.objects.select_for_update().filter(student=student, key=key).first()
        if case is None or case.opened_at:
            return case
        rarity = roll(table_for(key))
        case.rarity = rarity
        if rarity in ('legend', 'epic'):
            pool = banner_pool(rarity)
            mine = set(banners.owned(student))
            fresh = [(k, p) for k, p in pool if k not in mine]
            if fresh:
                k, _p = _rng.choice(fresh)
                banners.give(student, k)
                case.prize_kind, case.prize_key = 'banner', k
            elif pool:                                    # все баннеры группы уже есть → монеты по цене
                k, p = _rng.choice(pool)
                case.prize_kind, case.prize_key, case.amount = 'coins', k, p
            else:
                rarity = case.rarity = 'rare'
        if rarity == 'jackpot':
            if set(JACKPOT_AVATARS) - avatars.owned(student):
                case.prize_kind = 'pick'                  # ученик выбирает аватар на странице
            else:
                case.prize_kind, case.amount = 'coins', 1000
        if rarity in ('rare', 'common'):
            lo, hi = (50, 100) if rarity == 'rare' else (10, 49)
            case.prize_kind, case.amount = 'coins', _rng.randint(lo, hi)
        case.opened_at = timezone.now()
        case.save()
        if case.prize_kind == 'coins' and case.amount:
            _coins(student, case, case.amount, f'{title_for(key)}: {LABELS[case.rarity][0].lower()}')
    return case


def pick_avatar(student, avatar_key, key='kz35'):
    """Джекпот: выбрать одного из 4 ағай. True — выдан."""
    from . import avatars
    if avatar_key not in JACKPOT_AVATARS:
        return False
    with transaction.atomic():
        case = LootCase.objects.select_for_update().filter(student=student, key=key, prize_kind='pick').first()
        if case is None or avatar_key in avatars.owned(student):
            return False
        avatars.give(student, avatar_key)
        student.avatar = avatar_key
        student.save(update_fields=['avatar'])
        case.prize_kind, case.prize_key = 'avatar', avatar_key
        case.save(update_fields=['prize_kind', 'prize_key'])
    return True


def strip_items(lang='ru'):
    """Предметы для анимации ленты (картинки/названия разных редкостей)."""
    from . import avatars, banners
    kk = lang == 'kk'
    cat = banners.catalog()
    items = []
    for r in ('legend', 'epic'):
        for k, _p in banner_pool(r):
            items.append({'r': r, 'type': 'banner', 'key': k, 'name': cat[k]['kk' if kk else 'ru']})
    for a in JACKPOT_AVATARS:
        av = avatars.BY_KEY.get(a)
        if av:
            items.append({'r': 'jackpot', 'type': 'avatar', 'key': a, 'img': avatars.img_url(av), 'name': av['kk' if kk else 'ru']})
    return items
