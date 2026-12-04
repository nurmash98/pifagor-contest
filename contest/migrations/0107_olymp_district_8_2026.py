"""Районная олимпиада, 8 класс (декабрь 2026): монеты от учителей информатики (I — 200, III — 50)
и новость на казахском и русском. Повторно ничего не делает."""
from django.core.cache import cache
from django.db import migrations
from django.db.models import Q
from django.utils import timezone

KEY = 'grant:olymp-district-8-2026'
KZ = str.maketrans('қғәөұүһіңё', 'кгаоуухинe'.replace('e', 'е'))

WINNERS = [   # имя, монеты, предмет (каз), предмет (рус), баллы, место
    ('Қанибек Олжас', 200, 'ағылшын тілі', 'английский язык', 50, 1, '🌍'),
    ('Танеева Лидия', 200, 'информатика', 'информатика', 43, 1, '💻'),
    ('Бойко Борис', 200, 'физика', 'физика', 42, 1, '⚡'),
    ('Токтамысова Зере', 200, 'орыс тілі мен әдебиеті', 'русский язык и литература', 40, 1, '📖'),
    ('Ақан Рамазан', 200, 'химия', 'химия', 35, 1, '🧪'),
    ('Ульянова Анна', 200, 'математика', 'математика', 31, 1, '📐'),
    ('Жабунин Александр', 50, 'Қазақстан тарихы', 'история Казахстана', 42, 3, '🏛'),
    ('Шарипхан Аружан', 50, 'орыс тілі', 'русский язык', 32, 3, '📝'),
    ('Ковалев Николай', 50, 'биология', 'биология', 24, 3, '🧬'),
    ('Когай Юлианна', 50, 'қазақ тілі', 'казахский язык', 20, 3, '✍️'),
]
PARTICIPANTS = [
    ('Еркімбай Ғайни', 'қазақ тілі мен әдебиеті', 'казахский язык и литература', 24, '📚'),
    ('Сраждинов Султан', 'география', 'география', 7, '🗺'),
]


def _ball(n):
    return 'балл' if n % 10 == 1 and n % 100 != 11 else 'балла' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'баллов'


def _norm(s):
    return ' '.join(sorted((s or '').lower().translate(KZ).split()))


def _texts():
    kk1 = '\n'.join(f'{e} @[{n}]: {sk}, {p} ұпай' for n, _c, sk, _sr, p, pl, e in WINNERS if pl == 1)
    kk3 = '\n'.join(f'{e} @[{n}]: {sk}, {p} ұпай' for n, _c, sk, _sr, p, pl, e in WINNERS if pl == 3)
    kkp = '\n'.join(f'{e} @[{n}]: {sk}, {p} ұпай' for n, sk, _sr, p, e in PARTICIPANTS)
    ru1 = '\n'.join(f'{e} @[{n}]: {sr}, {p} {_ball(p)}' for n, _c, _sk, sr, p, pl, e in WINNERS if pl == 1)
    ru3 = '\n'.join(f'{e} @[{n}]: {sr}, {p} {_ball(p)}' for n, _c, _sk, sr, p, pl, e in WINNERS if pl == 3)
    rup = '\n'.join(f'{e} @[{n}]: {sr}, {p} {_ball(p)}' for n, _sk, sr, p, e in PARTICIPANTS)
    kk = f"""Республикалық пәндік олимпиаданың аудандық кезеңінің нәтижелері шықты (8-сынып).

📊 12 қатысушы — 10 жүлде — 6 алтын!

🥇 I орын:
{kk1}

🥉 III орын:
{kk3}

🎖 Қатысқаны үшін:
{kkp}

🎁 Информатика ұстаздарынан сыйлық: I орын — +200 монета · II орын — +100 монета · III орын — +50 монета

Жүлдегерлерді және барлық қатысушыларды шын жүректен құттықтаймыз! Еңбектерің мен батылдықтарың үшін рақмет! 👏
Алда — қалалық кезең. Сәттілік! 🚀💙"""
    ru = f"""Подведены итоги районного этапа Республиканской предметной олимпиады (8 класс).

📊 12 участников — 10 призовых мест — 6 золотых!

🥇 I место:
{ru1}

🥉 III место:
{ru3}

🎖 За участие:
{rup}

🎁 Подарок от учителей информатики: I место — +200 монет · II место — +100 монет · III место — +50 монет

Поздравляем призёров и всех участников! Спасибо за ваш труд и смелость! 👏
Впереди — городской этап. Удачи! 🚀💙"""
    return kk, ru


TITLE_RU = '🏆 Результаты районной олимпиады, 8 класс'
TITLE_KK = '🏆 Аудандық олимпиада нәтижелері, 8-сынып'


def forwards(apps, schema_editor):
    Student = apps.get_model('contest', 'Student')
    Tx = apps.get_model('contest', 'CoinTransaction')
    Notice = apps.get_model('contest', 'StudentNotice')
    NewsPost = apps.get_model('contest', 'NewsPost')
    Teacher = apps.get_model('contest', 'Teacher')
    User = apps.get_model('auth', 'User')
    author = None
    t = Teacher.objects.filter(Q(full_name__icontains='Омарбек') | Q(full_name__icontains='Nurmash')
                               | Q(user__username__icontains='nurmash')).select_related('user').first()
    author = t.user if t else User.objects.filter(is_superuser=True).order_by('id').first()
    if author is None:              # пустая база (тесты)
        return
    everyone = list(Student.objects.only('id', 'full_name', 'school_class'))
    for name, amount, _sk, _sr, _p, place, _e in WINNERS:
        hits = [s for s in everyone if _norm(s.full_name) == _norm(name)]
        if len(hits) != 1:
            print(f'  [монеты] {name}: найдено {len(hits)} — НЕ начислено')
            continue
        st = hits[0]
        if Tx.objects.filter(student=st, key=KEY).exists():
            continue
        Tx.objects.create(student=st, key=KEY, kind='grant', amount=amount, at=timezone.now(),
                          note=f'Аудандық олимпиада, 8-сынып: {place} орын — учителя информатики')
        Notice.objects.create(
            student=st,
            text=f'🏆 Поздравляем с победой на районной олимпиаде! Учителя информатики дарят тебе {amount} монет.',
            text_kk=f'🏆 Аудандық олимпиададағы жеңісіңмен құттықтаймыз! Информатика ұстаздары саған {amount} монета сыйлады.')
        print(f'  [монеты] {name} ({st.school_class}): +{amount}')
    if not NewsPost.objects.filter(title=TITLE_RU).exists():
        kk, ru = _texts()
        NewsPost.objects.create(title=TITLE_RU, body=ru, title_kk=TITLE_KK, body_kk=kk, author=author, comments_open=True)
        print('  [новости] опубликовано: олимпиада 8 класс')
        try:
            cache.delete('news:last')
        except Exception:
            pass


class Migration(migrations.Migration):
    dependencies = [('contest', '0106_aicall')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
