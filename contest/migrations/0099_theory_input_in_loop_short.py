"""Заменяет блок «Ввод чисел внутри цикла» (0098) на короткий пример с другой задачей
(не из задачника, чтобы не раскрывать решения)."""
import re
from django.db import migrations

MARK = 'data-block="input-in-loop"'
PAT = re.compile(r'\n?<section ' + re.escape(MARK) + r'.*?</section>\n?', re.S)

BOX = 'margin:24px 0;padding:16px 20px;border-left:4px solid #f59e0b;border-radius:10px;background:rgba(245,158,11,.08);line-height:1.6'
PRE = 'background:#1e293b;color:#e2e8f0;padding:12px 16px;border-radius:10px;overflow-x:auto;font-size:15px;line-height:1.5'

TIP = ('<p>💡 Если числа даны на <b>разных строках</b> — <code>input()</code> пишем <b>внутри</b> цикла. '
       'Если в <b>одной строке</b> через пробел — читаем один раз: <code>input().split()</code>.</p>')


def block_32():
    return f'''<section {MARK} style="{BOX}">
<h3>Пример: ввод чисел внутри цикла</h3>
<p><b>Копилка.</b> N дней подряд в копилку кладут деньги. Сначала вводится N, затем N сумм — каждая на отдельной строке. Сколько денег в копилке?</p>
<pre style="{PRE}">n = int(input())
s = 0
for i in range(n):
    x = int(input())   # читаем очередное число
    s += x
print(s)</pre>
<p>Вход: <code>3</code>, <code>200</code>, <code>500</code>, <code>100</code> → ответ <b>800</b>.</p>
{TIP}
</section>'''


def block_33():
    return f'''<section {MARK} style="{BOX}">
<h3>Пример: ввод чисел внутри цикла</h3>
<p><b>Рост учеников.</b> Сначала вводится N, затем рост N учеников — каждый на отдельной строке. Сколько учеников выше 150 см?</p>
<pre style="{PRE}">n = int(input())
k = 0
for i in range(n):
    h = int(input())   # читаем очередное число
    if h &gt; 150:
        k += 1
print(k)</pre>
<p>Вход: <code>4</code>, <code>148</code>, <code>155</code>, <code>162</code>, <code>150</code> → ответ <b>2</b>.</p>
{TIP}
</section>'''


def _put(html, block):
    html = PAT.sub('', html or '')
    i = html.lower().rfind('</body>')
    if i != -1:
        return html[:i] + block + '\n' + html[i:]
    return html + '\n' + block


def forwards(apps, schema_editor):
    Subtopic = apps.get_model('contest', 'Subtopic')
    for st in Subtopic.objects.select_related('topic'):
        if 'for' not in st.topic.name.lower():
            continue
        name = st.name.lower()
        if 'накопление' in name:
            block = block_32()
        elif 'for + if' in name:
            block = block_33()
        else:
            continue
        new = _put(st.theory_html, block)
        if new != st.theory_html:
            st.theory_html = new
            st.save(update_fields=['theory_html'])


class Migration(migrations.Migration):
    dependencies = [('contest', '0098_theory_input_in_loop')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
