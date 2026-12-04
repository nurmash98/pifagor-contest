from django.db import migrations

OLD_RU = '🏆 Итоги районной олимпиады: ученики «Пифагора» на пьедестале!'


def forwards(apps, schema_editor):
    NewsPost = apps.get_model('contest', 'NewsPost')
    NewsPost.objects.filter(title=OLD_RU).update(
        title='🏆 Достижения на районной олимпиаде, 7 класс',
        title_kk='🏆 Аудандық олимпиададағы жетістіктер, 7-сынып')


class Migration(migrations.Migration):
    dependencies = [('contest', '0103_news_olymp_split_lang')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
