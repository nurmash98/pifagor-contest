"""Рекап 2026: итоги года для ученика (слайды-истории), для всей платформы и для учителя по классам.
Доступен до 10 января 2027 23:59 (учителям — всегда). Считается по решениям на 10/10 за 2026 год.
Общие данные платформы кешируются на 30 минут, личные — на 10 минут."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from django.core.cache import cache
from django.db.models import Min, Q
from django.utils import timezone

YEAR = 2026
ENDS = '2027-01-10 23:59:59'
MONTHS_RU = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']
MONTHS_KK = ['қаң', 'ақп', 'нау', 'сәу', 'мам', 'мау', 'шіл', 'там', 'қыр', 'қаз', 'қар', 'жел']
MONTHS_FULL_RU = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь']
MONTHS_FULL_KK = ['қаңтар', 'ақпан', 'наурыз', 'сәуір', 'мамыр', 'маусым', 'шілде', 'тамыз', 'қыркүйек', 'қазан', 'қараша', 'желтоқсан']
WEEKDAYS_RU = ['понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье']
WEEKDAYS_KK = ['дүйсенбі', 'сейсенбі', 'сәрсенбі', 'бейсенбі', 'жұма', 'сенбі', 'жексенбі']
# служебные теги, которые не считаем «любимой темой»
SKIP_TAGS = ('Жаңа жыл', 'Адвент', 'СОР', 'СОЧ', 'Тәуелсіздік', 'GTA', 'Олимпиада', 'олимпиада')


def ends_at():
    return timezone.make_aware(datetime.strptime(ENDS, '%Y-%m-%d %H:%M:%S'))


def is_open(now=None):
    return (now or timezone.now()) <= ends_at()


def _in_year(dt):
    return dt is not None and timezone.localtime(dt).year == YEAR


def _solved_all():
    """{student_id: [(когда впервые 10/10, task_id, submission_id)]} за 2026 год."""
    from .models import Attempt, Submission
    first = dict(Attempt.objects.filter(score=10).values('submission_id').annotate(t=Min('submitted_at'))
                 .values_list('submission_id', 't'))
    out = defaultdict(list)
    for sid, st, tid, upd in Submission.objects.filter(is_graded=True, score=10).values_list('id', 'student_id', 'task_id', 'updated_at'):
        when = first.get(sid) or upd
        if _in_year(when):
            out[st].append((when, tid, sid))
    return out


def platform(fresh=False, classes=None):
    """Итоги года (кеш 30 минут): по всей платформе или, если заданы classes, только по ученикам этих классов."""
    ck = f'recap:{YEAR}:platform' + ('' if classes is None else ':' + '-'.join(sorted(classes)))
    got = None if fresh else cache.get(ck)
    if got is not None:
        return got
    from .models import Attempt, Duel, Student, Task
    studs = Student.objects.only('id', 'full_name', 'school_class', 'avatar')
    if classes is not None:
        studs = studs.filter(school_class__in=classes)
    students = {s.id: s for s in studs}
    solved = _solved_all()
    if classes is not None:
        solved = {sid: v for sid, v in solved.items() if sid in students}
    counts = {sid: len(v) for sid, v in solved.items() if sid in students}
    total_solved = sum(counts.values())
    days = Counter(timezone.localtime(w).date() for v in solved.values() for w, _t, _s in v)
    busiest = days.most_common(1)[0] if days else None
    months = Counter(timezone.localtime(w).month for v in solved.values() for w, _t, _s in v)
    year_q = Q(submitted_at__year=YEAR)
    atts = Attempt.objects.filter(year_q)
    duels = Duel.objects.filter(created_at__year=YEAR).exclude(status='ACTIVE')
    if classes is not None:
        atts = atts.filter(submission__student__school_class__in=classes)
        duels = duels.filter(Q(player1__school_class__in=classes) | Q(player2__school_class__in=classes))
    attempts = atts.count()
    task_pop = Counter(t for v in solved.values() for _w, t, _s in v)
    titles = dict(Task.objects.filter(id__in=[t for t, _n in task_pop.most_common(3)]).values_list('id', 'title'))
    # классы: среднее число решённых задач на ученика класса (среди учеников, решивших хоть одну)
    by_class = defaultdict(list)
    for sid, n in counts.items():
        by_class[students[sid].school_class].append(n)
    class_rows = sorted(({'name': c, 'solved': sum(v), 'students': len(v), 'avg': round(sum(v) / len(v), 1)}
                      for c, v in by_class.items() if c and c[:1].isdigit()), key=lambda r: -r['solved'])
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:10]
    got = {
        'students': len(counts),
        'solved': total_solved,
        'attempts': attempts,
        'duels': duels.count(),
        'active_days': len(days),
        'busiest': {'date': busiest[0].isoformat(), 'n': busiest[1]} if busiest else None,
        'months': [months.get(m, 0) for m in range(1, 13)],
        'popular': [{'title': titles.get(t, ''), 'n': n} for t, n in task_pop.most_common(3)],
        'classes': class_rows,
        'top': [{'name': students[sid].full_name, 'class': students[sid].school_class, 'n': n, 'avatar': students[sid].avatar} for sid, n in top],
        'counts': counts,                    # для процентилей и мест в классе
        'class_of': {sid: students[sid].school_class for sid in counts},
    }
    cache.set(ck, got, 30 * 60)
    return got


def _longest_streak(dates):
    best = cur = 0
    prev = None
    for d in sorted(dates):
        cur = cur + 1 if prev is not None and d - prev == timedelta(days=1) else 1
        best = max(best, cur)
        prev = d
    return best


def persona(st, kk=False):
    """Звание года по самым заметным привычкам ученика."""
    rules = [
        (st['solved'] >= 200, '🤖', 'Машина задач', 'Есеп машинасы', 'Решил больше 200 задач за год', 'Бір жылда 200-ден астам есеп шықты'),
        (st['streak'] >= 14, '🔥', 'Марафонец', 'Марафоншы', 'Две недели подряд без пропусков', 'Екі апта қатарынан үзіліссіз'),
        (st['levels'].get('C', 0) >= 10, '🏔', 'Покоритель вершин', 'Шыңдарды бағындырушы', 'Не боится задач уровня C', 'C деңгейлі есептерден қорықпайды'),
        (st['duels_won'] >= 15, '⚔️', 'Дуэлянт', 'Жекпе-жек шебері', 'Побеждает в дуэлях', 'Жекпе-жекте жеңеді'),
        (st['night'] >= .4 and st['solved'] >= 10, '🦉', 'Ночной кодер', 'Түнгі кодер', 'Лучшие идеи приходят вечером', 'Ең жақсы идеялар кешке келеді'),
        (st['solved'] >= 30 and st['attempts'] and st['attempts'] / st['solved'] < 1.4, '🎯', 'Снайпер', 'Мерген', 'Почти всё — с первой попытки', 'Барлығы дерлік бірінші әрекеттен'),
        (st['early'] >= .4 and st['solved'] >= 10, '🐦', 'Ранняя пташка', 'Ерте тұратын құс', 'Решает задачи с утра', 'Есептерді таңертең шығарады'),
        (st['solved'] >= 50, '🚀', 'Ракета', 'Зымыран', 'Взлетел за этот год', 'Осы жылы самғады'),
        (True, '🧭', 'Исследователь', 'Зерттеуші', 'Открыл для себя программирование', 'Бағдарламалауды ашты'),
    ]
    for ok, icon, ru, kz, why_ru, why_kk in rules:
        if ok:
            return {'icon': icon, 'title': kz if kk else ru, 'why': why_kk if kk else why_ru}


def student(stu, kk=False, fresh=False):
    """Личные итоги года ученика (кеш 10 минут)."""
    ck = f'recap:{YEAR}:st:{stu.id}:{int(kk)}'
    got = None if fresh else cache.get(ck)
    if got is not None:
        return got
    from . import avatars, coins
    from .models import Attempt, CoinTransaction, Duel, StudentBadge, Submission, Task
    plat = platform(fresh)
    if True:
        _A = Attempt
        subs = list(Submission.objects.filter(student=stu, is_graded=True, score=10).values_list('id', 'task_id', 'updated_at'))
        first = dict(_A.objects.filter(submission_id__in=[s[0] for s in subs], score=10).values('submission_id')
                     .annotate(t=Min('submitted_at')).values_list('submission_id', 't'))
        solved = sorted((first.get(sid) or upd, tid, sid) for sid, tid, upd in subs if _in_year(first.get(sid) or upd))
    n = len(solved)
    task_ids = [t for _w, t, _s in solved]
    tasks = {t.id: t for t in Task.objects.filter(id__in=task_ids).prefetch_related('tags')}
    local = [timezone.localtime(w) for w, _t, _s in solved]
    dates = {d.date() for d in local}
    months = Counter(d.month for d in local)
    atts = list(Attempt.objects.filter(submission__student=stu, submitted_at__year=YEAR).values_list('submission_id', 'submitted_at'))
    hours = Counter(timezone.localtime(t).hour for _s, t in atts) or Counter(d.hour for d in local)
    wd = Counter(timezone.localtime(t).weekday() for _s, t in atts) or Counter(d.weekday() for d in local)
    total_h = sum(hours.values()) or 1
    night = sum(v for h, v in hours.items() if h >= 21 or h < 5) / total_h
    early = sum(v for h, v in hours.items() if 5 <= h < 9) / total_h
    levels = Counter(tasks[t].level for t in task_ids if t in tasks)
    tag_c = Counter(tg.name for t in task_ids if t in tasks for tg in tasks[t].tags.all()
                    if not any(sk.lower() in tg.name.lower() for sk in SKIP_TAGS))
    # самая упорная победа: больше всего попыток до 10/10
    per_sub = Counter(s for s, _t in atts)
    solved_subs = {s: t for _w, t, s in solved}
    hard = max(((per_sub[s], t) for s, t in solved_subs.items() if per_sub[s] > 1), default=None)
    codes = Submission.objects.filter(id__in=list(solved_subs)).values_list('code', flat=True)
    lines = sum(len([ln for ln in (c or '').splitlines() if ln.strip()]) for c in codes)
    duel_q = Q(player1=stu) | Q(player2=stu)
    duels = Duel.objects.filter(duel_q).exclude(status='ACTIVE')
    if hasattr(Duel, 'created_at'):
        duels = duels.filter(created_at__year=YEAR)
    duels_played = duels.count()
    duels_won = duels.filter(winner=stu).count()
    badges = StudentBadge.objects.filter(student=stu, awarded_at__year=YEAR).count()
    earned = sum(a for a in CoinTransaction.objects.filter(student=stu, at__year=YEAR, amount__gt=0).values_list('amount', flat=True))
    counts = plat['counts']
    others = [v for k, v in counts.items() if k != stu.id]
    pct = round(100 * sum(1 for v in others if v < n) / len(others)) if others and n else 0
    mates = sorted(((v, k) for k, v in counts.items() if plat['class_of'].get(k) == stu.school_class), reverse=True)
    class_rank = next((i + 1 for i, (_v, k) in enumerate(mates) if k == stu.id), None)
    best_m = months.most_common(1)[0][0] if months else None
    fav_h = hours.most_common(1)[0][0] if hours else None
    fav_wd = wd.most_common(1)[0][0] if wd else None
    a = avatars.by_key().get(stu.avatar)
    st = {
        'name': stu.full_name,
        'school_class': stu.school_class, 'avatar': avatars.img_url(a) if a else '',
        'solved': n, 'attempts': len(atts), 'lines': lines, 'pages': max(1, round(lines / 50)) if lines else 0,
        'active_days': len(dates), 'streak': _longest_streak(dates),
        'months': [months.get(m, 0) for m in range(1, 13)],
        'best_month': ((MONTHS_FULL_KK if kk else MONTHS_FULL_RU)[best_m - 1], months[best_m]) if best_m else None,
        'fav_hour': fav_h, 'fav_weekday': (WEEKDAYS_KK if kk else WEEKDAYS_RU)[fav_wd] if fav_wd is not None else '',
        'night': round(night, 2), 'early': round(early, 2),
        'levels': {k: levels.get(k, 0) for k in 'ABC'},
        'fav_tag': tag_c.most_common(1)[0] if tag_c else None,
        'hard': {'tries': hard[0], 'title': (tasks[hard[1]].title_kk or tasks[hard[1]].title) if kk else tasks[hard[1]].title} if hard and hard[1] in tasks else None,
        'duels_played': duels_played, 'duels_won': duels_won, 'badges': badges, 'coins': earned,
        'pct': pct, 'class_rank': class_rank, 'class_size': len(mates),
        'first_day': local[0].date().isoformat() if local else None,
        'streak_now': coins.streak(stu.id)[0],
    }
    # имя: обычно «Фамилия Имя» — берём второе слово как имя
    parts = stu.full_name.split()
    st['first'] = parts[1] if len(parts) > 1 else stu.full_name
    st['persona'] = persona(st, kk)
    cache.set(ck, st, 10 * 60)
    return st


def classes_summary(class_names=None):
    """Итоги по классам для учителя: решено, активных учеников, среднее, лучший ученик."""
    from .models import Student
    plat = platform()
    counts, class_of = plat['counts'], plat['class_of']
    roster = defaultdict(list)
    for s in Student.objects.only('id', 'full_name', 'school_class'):
        if class_names is None or s.school_class in class_names:
            roster[s.school_class].append(s)
    rows = []
    for c, studs in roster.items():
        if not c or not c[:1].isdigit():
            continue
        vals = [(counts.get(s.id, 0), s.full_name) for s in studs]
        active = [v for v in vals if v[0] > 0]
        best = max(vals) if vals else (0, '')
        rows.append({'name': c, 'students': len(studs), 'active': len(active), 'solved': sum(v for v, _n in vals),
                     'avg': round(sum(v for v, _n in vals) / len(studs), 1) if studs else 0,
                     'best': best[1] if best[0] else '', 'best_n': best[0]})
    rows.sort(key=lambda r: (-r['solved'], r['name']))
    return rows
