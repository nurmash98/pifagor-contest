# -*- coding: utf-8 -*-
"""Гость: сайт без входа, только просмотр. Открыты каталог задач, курсы, магазин, «Мастерская игр» и стартапы.
Отправлять решения, собирать монеты, ставить оценки гость не может: любой POST ведёт на вход.
Имена учеников, рейтинг, СОР/СОЧ, новости и презентации стартапов гостю не показываем — там личные данные детей.
Выключатель: SiteSettings.guest_open («Кабинет» → «Дизайн»)."""
from functools import wraps

from django.contrib.auth.views import redirect_to_login

from .models import SiteSettings, Student


def is_guest(request):
    user = getattr(request, 'user', None)
    return user is not None and not user.is_authenticated and SiteSettings.get().guest_open


def me(request):
    """Ученик, который открыл страницу; у учителя и гостя — None."""
    return Student.objects.filter(user=request.user).first() if request.user.is_authenticated else None


def guest_ok(view):
    """Вместо @login_required: страницу можно открыть и гостю, но только посмотреть (GET)."""
    @wraps(view)
    def inner(request, *args, **kwargs):
        if request.user.is_authenticated or (request.method in ('GET', 'HEAD') and is_guest(request)):
            return view(request, *args, **kwargs)
        return redirect_to_login(request.get_full_path())
    return inner
