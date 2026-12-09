"""Теория «break, continue и else у цикла» (тема «Цикл FOR»): интерактивный пример «Автобус и мосты».
Блок вставляется в конец основного контейнера теории (как в 0105). Повторно не добавляется."""
import importlib
import os
import re

from django.db import migrations

MARK = 'data-block="bus-break"'
PAT = re.compile(r'\n?<section ' + re.escape(MARK) + r'.*?</section>\n?', re.S)


def forwards(apps, schema_editor):
    fit = importlib.import_module('contest.migrations.0105_theory_input_in_loop_fit')
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'theory_bus_break.html')
    with open(path, encoding='utf-8') as f:
        block = f.read().strip()
    Subtopic = apps.get_model('contest', 'Subtopic')
    for st in Subtopic.objects.select_related('topic'):
        if 'for' not in st.topic.name.lower() or 'break' not in st.name.lower():
            continue
        html = PAT.sub('', st.theory_html or '')
        new = fit._insert(html, block) if html.strip() else block
        if new != st.theory_html:
            st.theory_html = new
            st.save(update_fields=['theory_html'])
            print(f'  [теория] автобус и мосты → «{st.topic.name} / {st.name}»')


class Migration(migrations.Migration):
    dependencies = [('contest', '0115_kz35_publish')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
