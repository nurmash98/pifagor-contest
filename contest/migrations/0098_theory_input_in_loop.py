"""Добавляет в теорию подтем «Накопление…» (3.2) и «for + if…» (3.3) темы «Цикл FOR»
блок про ввод чисел внутри цикла (каждое число на отдельной строке).
Дописывает в конец (перед </body>, если теория — целый HTML-файл). Повторно не добавляет."""
from django.db import migrations

MARK = 'data-block="input-in-loop"'

STYLE = (
    'margin:28px 0;padding:18px 20px;border:2px solid #f59e0b;border-radius:14px;'
    'background:rgba(245,158,11,.08);font-family:inherit;line-height:1.6'
)
PRE = ('background:#1e293b;color:#e2e8f0;padding:12px 14px;border-radius:10px;'
       'overflow-x:auto;font-size:15px;line-height:1.5')
BAD = ('background:#7f1d1d;color:#fee2e2;padding:12px 14px;border-radius:10px;'
       'overflow-x:auto;font-size:15px;line-height:1.5')


def _common_head():
    return f'''
<h2>📥 Ввод чисел внутри цикла</h2>
<p>Часто в задаче сначала дают количество <b>N</b>, а потом <b>N чисел — каждое на отдельной строке</b>:</p>
<pre style="{PRE}">5      ← сколько чисел (N)
5      ← 1-е число
4      ← 2-е число
5
3
5</pre>
<p>Мы не знаем заранее, сколько будет чисел, поэтому <b>читаем их прямо внутри цикла</b> —
по одному <code>input()</code> на каждом шаге:</p>
<pre style="{PRE}">n = int(input())          # 1) сначала читаем N
for i in range(n):        # 2) цикл повторится ровно N раз
    x = int(input())      # 3) на каждом шаге читаем ОДНО новое число
    # 4) здесь что-то делаем с x</pre>
<p>Переменная <code>x</code> на каждом шаге — это <i>новое</i> число. Старое пропадает,
поэтому всё нужное (сумму, количество) надо копить в отдельной переменной, заведённой <b>до</b> цикла.</p>
'''


def _common_tail():
    return f'''
<h3>⚠️ Частые ошибки</h3>
<p><b>1. Читать число до цикла</b> — тогда в цикле используется одно и то же число N раз:</p>
<pre style="{BAD}">n = int(input())
x = int(input())          # ❌ прочитали только одно число
for i in range(n):
    if x == 5: ...</pre>
<p><b>2. Использовать <code>split()</code></b>, когда числа идут на <i>разных строках</i>.
<code>input().split()</code> читает только одну строку, а остальные числа останутся непрочитанными.</p>
<pre style="{BAD}">n = int(input())
a = list(map(int, input().split()))   # ❌ получим только [5], а не все оценки</pre>
<p><b>3. Обнулять счётчик внутри цикла</b> — он будет сбрасываться на каждом шаге:</p>
<pre style="{BAD}">for i in range(n):
    k = 0                 # ❌ должно быть ДО цикла
    x = int(input())</pre>
<p>✅ <b>Запомни:</b> сколько чисел — столько раз <code>input()</code> внутри цикла.
Если же все числа даны <i>в одной строке через пробел</i> — тогда читают один раз:
<code>a = list(map(int, input().split()))</code> и уже потом перебирают <code>for x in a:</code>.</p>
'''


def block_32():
    body = f'''
<h3>Сумма и количество</h3>
<p>Пример: вводится N, затем N чисел. Найдите их сумму.</p>
<pre style="{PRE}">n = int(input())
s = 0                     # сумма — заводим ДО цикла
for i in range(n):
    x = int(input())
    s += x                # добавляем каждое новое число
print(s)</pre>
<p>Так же считается <b>произведение</b> (начинаем с <code>p = 1</code> и пишем <code>p *= x</code>)
и <b>среднее</b> — сумма, делённая на N: <code>print(s / n)</code>.</p>
<p>Как это работает на входе <code>3, 4, 7, 2</code> (N = 3):</p>
<table style="border-collapse:collapse;margin:8px 0">
<tr><th style="border:1px solid #94a3b8;padding:4px 10px">шаг i</th><th style="border:1px solid #94a3b8;padding:4px 10px">прочитали x</th><th style="border:1px solid #94a3b8;padding:4px 10px">s после шага</th></tr>
<tr><td style="border:1px solid #94a3b8;padding:4px 10px">—</td><td style="border:1px solid #94a3b8;padding:4px 10px">—</td><td style="border:1px solid #94a3b8;padding:4px 10px">0</td></tr>
<tr><td style="border:1px solid #94a3b8;padding:4px 10px">0</td><td style="border:1px solid #94a3b8;padding:4px 10px">4</td><td style="border:1px solid #94a3b8;padding:4px 10px">4</td></tr>
<tr><td style="border:1px solid #94a3b8;padding:4px 10px">1</td><td style="border:1px solid #94a3b8;padding:4px 10px">7</td><td style="border:1px solid #94a3b8;padding:4px 10px">11</td></tr>
<tr><td style="border:1px solid #94a3b8;padding:4px 10px">2</td><td style="border:1px solid #94a3b8;padding:4px 10px">2</td><td style="border:1px solid #94a3b8;padding:4px 10px">13</td></tr>
</table>
<p>Ответ: <b>13</b>.</p>
'''
    return f'<section {MARK} style="{STYLE}">' + _common_head() + body + _common_tail() + '</section>'


def block_33():
    body = f'''
<h3>Пример: «Пятёрки в журнале»</h3>
<p>Вводится число оценок N, затем N оценок — каждая на отдельной строке. Сколько среди них пятёрок?</p>
<pre style="{PRE}">n = int(input())
k = 0                     # счётчик пятёрок — ДО цикла
for i in range(n):
    x = int(input())      # читаем очередную оценку
    if x == 5:            # проверяем именно её
        k += 1
print(k)</pre>
<p>Вход <code>5 / 5 4 5 3 5</code> → пятёрки на 1-м, 3-м и 5-м шаге → ответ <b>3</b>.</p>
<h3>Ещё шаблоны «ввод + if» в цикле</h3>
<pre style="{PRE}"># сколько отрицательных
if x &lt; 0: k += 1

# сумма только чётных
if x % 2 == 0: s += x

# есть ли хотя бы одна двойка
found = False             # ДО цикла
...
    if x == 2: found = True
print("YES" if found else "NO")

# максимум из N чисел
n = int(input())
mx = int(input())         # первое число — сразу кандидат
for i in range(n - 1):    # осталось прочитать n-1 чисел
    x = int(input())
    if x &gt; mx: mx = x
print(mx)</pre>
'''
    return f'<section {MARK} style="{STYLE}">' + _common_head() + body + _common_tail() + '</section>'


def _append(html, block):
    low = html.lower()
    i = low.rfind('</body>')
    if i != -1:
        return html[:i] + block + '\n' + html[i:]
    return (html or '') + '\n' + block


def forwards(apps, schema_editor):
    Subtopic = apps.get_model('contest', 'Subtopic')
    plan = [('накопление', block_32()), ('for + if', block_33())]
    for key, block in plan:
        # фильтр в Python: SQLite не умеет регистронезависимо сравнивать кириллицу
        for st in Subtopic.objects.select_related('topic'):
            if 'for' not in st.topic.name.lower() or key not in st.name.lower():
                continue
            if MARK in (st.theory_html or ''):
                continue
            st.theory_html = _append(st.theory_html or '', block)
            st.save(update_fields=['theory_html'])


def backwards(apps, schema_editor):
    import re
    Subtopic = apps.get_model('contest', 'Subtopic')
    pat = re.compile(r'\n?<section ' + re.escape(MARK) + r'.*?</section>\n?', re.S)
    for st in Subtopic.objects.filter(theory_html__contains=MARK):
        st.theory_html = pat.sub('', st.theory_html)
        st.save(update_fields=['theory_html'])


class Migration(migrations.Migration):
    dependencies = [('contest', '0097_island_levels')]
    operations = [migrations.RunPython(forwards, backwards)]
