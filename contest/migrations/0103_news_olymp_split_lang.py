"""Новость об олимпиаде: казахский текст — в поля *_kk, русский — в основные (с упоминаниями)."""
from django.db import migrations

OLD_TITLE = '🏆 Аудандық олимпиада қорытындысы · Итоги районной олимпиады'
TITLE_RU = '🏆 Итоги районной олимпиады: ученики «Пифагора» на пьедестале!'
TITLE_KK = '🏆 Аудандық олимпиада қорытындысы: «Пифагор» оқушылары жеңіс тұғырында!'


def forwards(apps, schema_editor):
    NewsPost = apps.get_model('contest', 'NewsPost')
    p = NewsPost.objects.filter(title=OLD_TITLE).first()
    if p is None or '— — —' not in p.body:
        return
    kk, ru = [x.strip() for x in p.body.split('— — —', 1)]
    ru = ru.replace('🇷🇺 ', '', 1)
    for name in ['Аршамов Сардар', 'Айша Сайлаубек', 'Железный Михаил', 'Айтқали Сұлтан', 'Нигматулина Асима',
                 'Аспандияров Дияр', 'Богомолов Богдан', 'Ринатұлы Бекарыс']:
        ru = ru.replace(f'. {name}:', f'. @[{name}]:', 1)
    p.title, p.body, p.title_kk, p.body_kk = TITLE_RU, ru, TITLE_KK, kk
    p.save(update_fields=['title', 'body', 'title_kk', 'body_kk'])


class Migration(migrations.Migration):
    dependencies = [('contest', '0102_news_kk')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
