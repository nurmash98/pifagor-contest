"""Новость: открылась «Мастерская игр» (RU + KK), закреплена сверху."""
from django.core.cache import cache
from django.db import migrations
from django.db.models import Q

TITLE_RU = '🛠 Новое на сайте: «Мастерская игр»!'
TITLE_KK = '🛠 Сайтта жаңалық: «Ойын шеберханасы»!'

BODY_RU = """В разделе «🎮 Игры» открылась Мастерская игр: здесь вы сами создаёте обучающие игры! 🎮

Как это работает:
1. Придумай игру, которая учит чему-то: информатике, математике, языкам или любому другому предмету.
2. Сделай её одним HTML-файлом (HTML + CSS + JavaScript). Не знаешь, с чего начать? В мастерской есть готовый пример: скачай и переделай под себя.
3. Отправь игру на проверку. Если она понятная, работает без ошибок и чему-то учит, её опубликуют, и в неё сыграет вся школа!

Награды:
🎁 +20 монет за публикацию игры
🎁 +1 монета за каждого нового игрока
⭐ Игроки ставят оценки от 0 до 5 звёзд, а лучшие игры поднимаются в топ!

Покажи, на что ты способен. Ждём ваши игры! 🚀
👉 https://pifagor.infosabaq.kz/workshop/"""

BODY_KK = """«🎮 Ойындар» бөлімінде Ойын шеберханасы ашылды: енді оқу ойындарын өздерің жасайсыңдар! 🎮

Қалай жұмыс істейді:
1. Бірдеңе үйрететін ойын ойлап тап: информатика, математика, тілдер немесе кез келген пән.
2. Оны бір HTML-файл етіп жаса (HTML + CSS + JavaScript). Неден бастарыңды білмесең, шеберханада дайын мысал бар: жүктеп алып, өзіңе қарай өзгерт.
3. Ойынды тексеруге жібер. Түсінікті болса, қатесіз жұмыс істесе және бірдеңе үйретсе, ол жарияланады, сонда оны бүкіл мектеп ойнайды!

Сыйлықтар:
🎁 Ойын жарияланғаны үшін +20 монета
🎁 Әр жаңа ойыншы үшін +1 монета
⭐ Ойыншылар 0-ден 5-ке дейін жұлдыз қояды, ең үздік ойындар топқа көтеріледі!

Қолыңнан не келетінін көрсет. Ойындарыңды күтеміз! 🚀
👉 https://pifagor.infosabaq.kz/workshop/"""


def forwards(apps, schema_editor):
    NewsPost = apps.get_model('contest', 'NewsPost')
    Teacher = apps.get_model('contest', 'Teacher')
    User = apps.get_model('auth', 'User')
    if NewsPost.objects.filter(title=TITLE_RU).exists():
        return
    t = Teacher.objects.filter(Q(full_name__icontains='Омарбек') | Q(full_name__icontains='Nurmash')
                               | Q(user__username__icontains='nurmash')).select_related('user').first()
    author = t.user if t else User.objects.filter(is_superuser=True).order_by('id').first()
    if author is None:
        return
    NewsPost.objects.create(title=TITLE_RU, body=BODY_RU, title_kk=TITLE_KK, body_kk=BODY_KK,
                            author=author, pinned=True, comments_open=True)
    print('  [новости] опубликовано и закреплено: Мастерская игр')
    try:
        cache.delete('news:last')
    except Exception:
        pass


class Migration(migrations.Migration):
    dependencies = [('contest', '0109_workshop')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
