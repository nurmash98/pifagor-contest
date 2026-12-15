"""Общее для Мастерской игр и Стартапов: номер параллели ученика и выбор участников команды."""
import re

from .models import Student

GAME_GRADES = range(5, 8)        # игры делают 5–7 классы
STARTUP_GRADES = range(8, 12)    # стартапы — 8–11 классы
MAX_MEMBERS = 6


def grade_of(school_class):
    m = re.match(r'\s*(\d{1,2})', school_class or '')
    return int(m.group(1)) if m else None


def in_grades(student, grades):
    return student is not None and grade_of(student.school_class) in grades


def eligible(grades, exclude=None):
    """Ученики нужных параллелей (для списка «участники»)."""
    classes = {c for c in Student.objects.values_list('school_class', flat=True).distinct() if grade_of(c) in grades}
    qs = Student.objects.filter(school_class__in=classes).order_by('school_class', 'full_name')
    if exclude is not None:
        qs = qs.exclude(id=exclude.id)
    return qs


def read_members(request, grades, author):
    """Участники из формы: только ученики нужных параллелей, без автора, не больше MAX_MEMBERS."""
    ids = []
    for raw in request.POST.getlist('members'):
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            pass
    return list(eligible(grades, exclude=author).filter(id__in=ids)[:MAX_MEMBERS])
