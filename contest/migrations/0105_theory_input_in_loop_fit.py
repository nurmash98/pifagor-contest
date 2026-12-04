"""Пример «ввод чисел внутри цикла» (3.2/3.3): переносим внутрь основного блока теории,
чтобы ширина совпадала с остальным текстом, и убираем свои стили — оформление берётся из теории."""
import importlib
import re
from django.db import migrations

MARK = 'data-block="input-in-loop"'
PAT = re.compile(r'\n?<section ' + re.escape(MARK) + r'.*?</section>\n?', re.S)
STYLE_ATTR = re.compile(r'\sstyle="[^"]*"')


def _plain(block):
    """Без инлайн-стилей: заголовки, код и абзацы выглядят как в остальной теории."""
    block = STYLE_ATTR.sub('', block)
    return block.replace(f'<section {MARK}>', f'<section {MARK} style="margin-top:2rem">', 1)


VOID = {'br', 'img', 'hr', 'meta', 'link', 'input', 'source', 'wbr', 'col', 'area', 'base', 'embed', 'track'}
TAG = re.compile(r'<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*?(/?)>')


def _insert(html, block):
    """Ставим блок в конец последнего элемента-обёртки внутри <body> (div/main/article/section),
    чтобы ширина совпала с текстом теории. Нет обёртки — в конец <body>."""
    html = PAT.sub('', html or '')
    low = html.lower()
    b = low.find('<body')
    start = low.find('>', b) + 1 if b != -1 else 0
    end = low.rfind('</body>')
    end = len(html) if end == -1 else end
    depth, last = 0, None            # last = (имя, позиция закрывающего тега) элемента первого уровня
    for m in TAG.finditer(html, start, end):
        closing, name, selfclose = m.group(1), m.group(2).lower(), m.group(3)
        if name in VOID or selfclose or name in ('script', 'style'):
            continue
        if closing:
            depth -= 1
            if depth == 0 and name in ('div', 'main', 'article', 'section'):
                last = (name, m.start())      # последняя обёртка первого уровня (футер и т.п. пропускаем)
        else:
            depth += 1
    if last and depth == 0:
        i = last[1]
        return html[:i] + block + '\n' + html[i:]
    return html[:end] + block + '\n' + html[end:]


def forwards(apps, schema_editor):
    prev = importlib.import_module('contest.migrations.0099_theory_input_in_loop_short')
    Subtopic = apps.get_model('contest', 'Subtopic')
    for st in Subtopic.objects.select_related('topic'):
        if 'for' not in st.topic.name.lower():
            continue
        name = st.name.lower()
        if 'накопление' in name:
            block = _plain(prev.block_32())
        elif 'for + if' in name:
            block = _plain(prev.block_33())
        else:
            continue
        new = _insert(st.theory_html, block)
        if new != st.theory_html:
            st.theory_html = new
            st.save(update_fields=['theory_html'])


class Migration(migrations.Migration):
    dependencies = [('contest', '0104_news_olymp_title')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
