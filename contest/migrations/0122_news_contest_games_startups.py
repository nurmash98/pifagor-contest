"""Новость: конкурс до 15 января — игры (5–7 классы, топ-10) и стартапы (8–11 классы). RU + KK, закреплена."""
from django.core.cache import cache
from django.db import migrations
from django.db.models import Q

TITLE_RU = '🏆 Конкурс до 15 января: игры для 5–7 классов и стартапы для 8–11 классов!'
TITLE_KK = '🏆 15 қаңтарға дейін байқау: 5–7 сыныптарға ойындар, 8–11 сыныптарға стартаптар!'

BODY_RU = """Объявляем конкурс! Работы принимаем до 15 января включительно.

🎮 5–7 классы — «Мастерская игр»
Сделай обучающую игру (одним HTML-файлом) и отправь её на проверку. Можно работать командой: при добавлении игры выбери участников.
Мы выберем ТОП-10 лучших игр среди 5–7 классов!
👉 https://pifagor.infosabaq.kz/workshop/

🚀 8–11 классы — «Стартап-движение»
Собери команду и добавь свой стартап:
• название и что вы делаете (для кого, какую проблему решаете);
• этап: идея, прототип, MVP или уже запущен;
• презентация — PDF-файл или ссылка (Canva, Google Slides);
• ссылка на проект, если она есть (если нет — участники команды добавят её позже);
• участники команды.
👉 https://pifagor.infosabaq.kz/startups/

Учитель проверит работу и опубликует её — тогда её увидит вся школа. Итоги подведём после 15 января. Удачи! 💪"""

BODY_KK = """Байқау жариялаймыз! Жұмыстарды 15 қаңтарды қоса алғанға дейін қабылдаймыз.

🎮 5–7 сыныптар — «Ойын шеберханасы»
Оқу ойынын жаса (бір HTML-файл) және оны тексеруге жібер. Командамен жұмыс істеуге болады: ойынды қосқанда қатысушыларды таңда.
5–7 сыныптар арасынан ең үздік ТОП-10 ойынды таңдаймыз!
👉 https://pifagor.infosabaq.kz/workshop/

🚀 8–11 сыныптар — «Стартап-қозғалыс»
Команда жинап, өз стартапыңды қос:
• атауы және не істейтіндерің (кімге арналған, қандай мәселені шешеді);
• кезеңі: идея, прототип, MVP немесе іске қосылған;
• презентация — PDF-файл немесе сілтеме (Canva, Google Slides);
• жобаға сілтеме, егер бар болса (жоқ болса — команда мүшелері кейін қосады);
• команда мүшелері.
👉 https://pifagor.infosabaq.kz/startups/

Мұғалім жұмысты тексеріп, жариялайды — сонда оны бүкіл мектеп көреді. Қорытындысын 15 қаңтардан кейін шығарамыз. Сәттілік! 💪"""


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
    try:
        cache.delete('news:last')
    except Exception:
        pass


class Migration(migrations.Migration):
    dependencies = [('contest', '0121_startups_and_teams')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
