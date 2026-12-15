"""Конкурс игр и стартапов: срок — до 17 января 23:59 (было 15 января)."""
from django.core.cache import cache
from django.db import migrations

REPL = [
    ('Конкурс до 15 января', 'Конкурс до 17 января'),
    ('Работы принимаем до 15 января включительно.', 'Работы принимаем до 17 января, 23:59.'),
    ('Итоги подведём после 15 января.', 'Итоги подведём после 17 января.'),
    ('15 қаңтарға дейін байқау', '17 қаңтарға дейін байқау'),
    ('Жұмыстарды 15 қаңтарды қоса алғанға дейін қабылдаймыз.', 'Жұмыстарды 17 қаңтар, сағат 23:59-ға дейін қабылдаймыз.'),
    ('Қорытындысын 15 қаңтардан кейін шығарамыз.', 'Қорытындысын 17 қаңтардан кейін шығарамыз.'),
]


def forwards(apps, schema_editor):
    NewsPost = apps.get_model('contest', 'NewsPost')
    for p in NewsPost.objects.filter(title__startswith='🏆 Конкурс до 15 января'):
        for a, b in REPL:
            p.title, p.body = p.title.replace(a, b), p.body.replace(a, b)
            p.title_kk, p.body_kk = p.title_kk.replace(a, b), p.body_kk.replace(a, b)
        p.save()
    try:
        cache.delete('news:last')
    except Exception:
        pass


class Migration(migrations.Migration):
    dependencies = [('contest', '0122_news_contest_games_startups')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
