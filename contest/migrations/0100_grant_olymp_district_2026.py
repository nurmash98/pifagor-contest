"""Подарок от учителей информатики победителям районной олимпиады (02.12.2026).
Сардару и Сұлтану учитель уже начислил сам — их здесь нет. Начисляет только при однозначном
совпадении имени; результат пишет в лог деплоя. Повторно не начисляет (уникальный key)."""
from django.db import migrations
from django.utils import timezone

KEY = 'grant:olymp-district-2026'
WINNERS = [
    ('Айша Сайлаубек', 200, 'I орын — география'),
    ('Железный Михаил', 200, 'I орын — информатика'),
    ('Нигматулина Асима', 100, 'II орын — орыс тілі мен әдебиеті'),
    ('Аспандияров Дияр', 50, 'III орын — математика'),
]


def _norm(s):
    return ' '.join(sorted((s or '').lower().replace('ё', 'е').split()))


def forwards(apps, schema_editor):
    Student = apps.get_model('contest', 'Student')
    Tx = apps.get_model('contest', 'CoinTransaction')
    Notice = apps.get_model('contest', 'StudentNotice')
    everyone = list(Student.objects.only('id', 'full_name', 'school_class'))
    for name, amount, why in WINNERS:
        hits = [s for s in everyone if _norm(s.full_name) == _norm(name)]
        if len(hits) != 1:
            print(f'  [монеты] {name}: найдено {len(hits)} — НЕ начислено')
            continue
        st = hits[0]
        if Tx.objects.filter(student=st, key=KEY).exists():
            print(f'  [монеты] {name}: уже начислено')
            continue
        Tx.objects.create(student=st, key=KEY, kind='grant', amount=amount, at=timezone.now(),
                          note=f'Аудандық олимпиада: {why} — учителя информатики')
        Notice.objects.create(
            student=st,
            text=f'🏆 Поздравляем с победой на районной олимпиаде! Учителя информатики дарят тебе {amount} монет.',
            text_kk=f'🏆 Аудандық олимпиададағы жеңісіңмен құттықтаймыз! Информатика ұстаздары саған {amount} монета сыйлады.')
        print(f'  [монеты] {name} ({st.school_class}): +{amount}')


class Migration(migrations.Migration):
    dependencies = [('contest', '0099_theory_input_in_loop_short')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
