"""Страница «Рекап 2026» (contest/recap.py): слайды-истории для ученика и учителя."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from . import recap
from .models import Student, Teacher


@login_required
def recap_page(request):
    from .views import _get_content_lang
    kk = _get_content_lang(request) == 'kk'
    student = Student.objects.filter(user=request.user).first()
    teacher = Teacher.objects.filter(user=request.user).first()
    is_teacher = student is None and (request.user.is_staff or teacher is not None)
    if not is_teacher and not recap.is_open():
        messages.info(request, 'Рекап 2026 уже закрыт. До встречи в конце 2027 года!')
        return redirect('all_tasks')
    # Учитель видит только свои классы (is_staff есть у каждого учителя — это не «админ»).
    # Вся школа — только у админа без своих классов; у него names = None.
    names = None
    if is_teacher:
        names = teacher.class_list() if teacher else None
        if not names:
            names = None if request.user.is_superuser else []
    plat = recap.platform()
    ctx = {'plat': plat, 'kk': kk, 'year': recap.YEAR, 'is_teacher': is_teacher,
           'months_short': recap.MONTHS_KK if kk else recap.MONTHS_RU, 'ends_iso': recap.ends_at().isoformat()}
    target = student
    if is_teacher and request.GET.get('student', '').isdigit():
        target = get_object_or_404(Student, id=int(request.GET['student']))
        if not request.user.is_superuser and target.school_class not in (names or []):
            target = None
    if target is not None:
        ctx['st'] = recap.student(target, kk)
        ctx['mode'] = 'student'
    else:
        # ?class=7B — показать один класс (например, на уроке)
        choices = [c['name'] for c in plat['classes']] if names is None else names
        choices = sorted(choices, key=lambda c: (int(''.join(ch for ch in c if ch.isdigit()) or 0), c))
        picked = request.GET.get('class', '')
        picked = picked if picked in choices else ''
        scope = [picked] if picked else names
        plat = ctx['plat'] = recap.platform(classes=scope)
        ctx.update(class_choices=choices, picked=picked, whole_school=scope is None, admin_scope=names is None)
        ctx['classes'] = recap.classes_summary(scope)
        ctx['mode'] = 'teacher'
        ctx['teacher_name'] = teacher.full_name if teacher else request.user.get_username()
    short = ctx['months_short']

    def bars(vals):   # месяцы начиная с первого активного (платформа работает не с января)
        first = next((i for i, v in enumerate(vals) if v), 11)
        first = min(first, 8)
        return [(short[i], v) for i, v in enumerate(vals) if i >= first]
    ctx['plat_bars'] = bars(plat['months'])
    if ctx.get('st'):
        ctx['st_bars'] = bars(ctx['st']['months'])
    return render(request, 'recap.html', ctx)
