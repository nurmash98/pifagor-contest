"""«Бомба» — открыть всем ученикам: последняя игра учителя информатики (Омарбек) получает классы '*'.
Если её игр нет — создаётся новая на все темы. Остальные игры не трогаем."""
from django.db import migrations
from django.db.models import Q


def forwards(apps, schema_editor):
    CodeGame = apps.get_model('contest', 'CodeGame')
    Teacher = apps.get_model('contest', 'Teacher')
    User = apps.get_model('auth', 'User')
    t = Teacher.objects.filter(Q(full_name__icontains='Омарбек') | Q(full_name__icontains='Nurmash')
                               | Q(user__username__icontains='nurmash')).select_related('user').first()
    owner = t.user if t else User.objects.filter(is_superuser=True).order_by('id').first()
    if owner is None:
        return
    if CodeGame.objects.filter(classes__contains=',*,').exists():
        return
    game = (CodeGame.objects.filter(owner=owner, mode='bomb', is_active=True).order_by('-created_at').first()
            or CodeGame.objects.filter(owner=owner, mode='bomb').order_by('-created_at').first())
    if game is None:
        game = CodeGame(owner=owner, mode='bomb', topics='@io,@cond,@for,@while', questions=4, time_limit=300)
    game.classes = ',*,'
    game.is_active = True
    topics = ', '.join({'@io': 'ввод/вывод', '@cond': 'if/else', '@for': 'for', '@while': 'while'}.get(x, x)
                       for x in (game.topics or '').split(',') if x)
    game.title = ' · '.join(x for x in ['Бомба', 'все', topics] if x)[:120]
    game.save()
    print(f'  [бомба] игра #{game.id} открыта всем ученикам ({topics})')


class Migration(migrations.Migration):
    dependencies = [('contest', '0107_olymp_district_8_2026')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
