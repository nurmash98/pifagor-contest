"""Профиль учителя: фото, имя, логин и пароль. Логин и пароль меняются только с текущим паролем."""
from io import BytesIO

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from .models import Teacher

PHOTO_SIZE = 320
PW_RU = {'password_too_short': 'Пароль слишком короткий — нужно не меньше 8 символов.',
         'password_too_common': 'Этот пароль слишком простой и популярный — придумайте другой.',
         'password_entirely_numeric': 'Пароль не может состоять только из цифр — добавьте буквы.',
         'password_too_similar': 'Пароль слишком похож на ваш логин или имя.'}


def _teacher(user):
    """Профиль учителя. У админа без профиля — создаётся (на права админа не влияет).
    У сотрудника без профиля не создаём: пустой список классов закрыл бы ему всех учеников."""
    t = Teacher.objects.filter(user=user).first()
    if t is None and user.is_superuser:
        t = Teacher.objects.create(user=user, full_name=(user.get_full_name() or user.username)[:150])
    return t


def process_photo(f):
    """Фото → квадрат 320×320 webp (обрезка по центру). ValueError с понятным текстом."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    if f.size > 10 * 1024 * 1024:
        raise ValueError('Фото больше 10 МБ.')
    try:
        im = Image.open(f)
        im.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError('Это не фото (подойдут JPG, PNG, WEBP, HEIC с телефона — сохраните как JPG).')
    im = ImageOps.exif_transpose(im).convert('RGB')
    im = ImageOps.fit(im, (PHOTO_SIZE, PHOTO_SIZE), Image.LANCZOS, centering=(0.5, 0.4))
    out = BytesIO()
    im.save(out, 'WEBP', quality=85)
    return out.getvalue()


def _check_pw(request, pw):
    key = f'tprofile_fail:{request.user.id}'
    if cache.get(key, 0) >= 5:
        messages.error(request, 'Слишком много неверных попыток. Попробуйте через 10 минут.')
        return False
    if not request.user.check_password(pw or ''):
        cache.set(key, cache.get(key, 0) + 1, 600)
        messages.error(request, 'Текущий пароль введён неверно.')
        return False
    cache.delete(key)
    return True


@staff_member_required
def teacher_profile(request):
    t = _teacher(request.user)
    if request.method == 'POST':
        act = request.POST.get('act')
        if act in ('photo', 'name') and t is None:
            messages.error(request, 'Профиль учителя ещё не создан — попросите администратора.')
        elif act == 'photo':
            if request.POST.get('remove'):
                t.photo, t.photo_ver = None, t.photo_ver + 1
                t.save(update_fields=['photo', 'photo_ver'])
                messages.success(request, 'Фото удалено.')
            elif request.FILES.get('photo'):
                try:
                    t.photo = process_photo(request.FILES['photo'])
                except ValueError as e:
                    messages.error(request, str(e))
                else:
                    t.photo_ver += 1
                    t.save(update_fields=['photo', 'photo_ver'])
                    messages.success(request, 'Фото обновлено.')
            else:
                messages.error(request, 'Выберите фото.')
        elif act == 'name':
            name = ' '.join((request.POST.get('full_name') or '').split())[:150]
            if len(name) < 3:
                messages.error(request, 'Введите имя и фамилию.')
            else:
                t.full_name = name
                t.save(update_fields=['full_name'])
                parts = name.split(' ', 1)
                request.user.first_name, request.user.last_name = parts[0][:150], (parts[1] if len(parts) > 1 else '')[:150]
                request.user.save(update_fields=['first_name', 'last_name'])
                messages.success(request, 'Имя сохранено.')
        elif act == 'login':
            new = (request.POST.get('username') or '').strip()
            try:
                UnicodeUsernameValidator()(new)
                ok = 3 <= len(new) <= 30
            except ValidationError:
                ok = False
            if not ok:
                messages.error(request, 'Логин: 3–30 символов — буквы, цифры и знаки @ . + - _ без пробелов.')
            elif new == request.user.username:
                messages.info(request, 'Это ваш текущий логин.')
            elif User.objects.filter(username__iexact=new).exclude(pk=request.user.pk).exists():
                messages.error(request, 'Такой логин уже занят — придумайте другой.')
            elif _check_pw(request, request.POST.get('password')):
                request.user.username = new
                request.user.save(update_fields=['username'])
                messages.success(request, f'Логин изменён. Теперь входите как: {new}')
        elif act == 'password':
            new1, new2 = request.POST.get('new_password1') or '', request.POST.get('new_password2') or ''
            if _check_pw(request, request.POST.get('old_password')):
                if new1 != new2:
                    messages.error(request, 'Новые пароли не совпадают.')
                elif new1 == request.POST.get('old_password'):
                    messages.error(request, 'Новый пароль должен отличаться от старого.')
                else:
                    try:
                        validate_password(new1, request.user)
                    except ValidationError as e:
                        messages.error(request, ' '.join(PW_RU.get(x.code, x.messages[0]) for x in e.error_list))
                    else:
                        request.user.set_password(new1)
                        request.user.save(update_fields=['password'])
                        update_session_auth_hash(request, request.user)
                        messages.success(request, 'Пароль изменён.')
        return redirect('teacher_profile')
    return render(request, 'teacher_profile.html', {'t': t})


@login_required
def teacher_photo(request, user_id):
    t = get_object_or_404(Teacher.objects.only('photo', 'photo_ver'), user_id=user_id)
    if not t.photo:
        raise Http404
    resp = HttpResponse(bytes(t.photo), content_type='image/webp')
    resp['Cache-Control'] = 'private, max-age=31536000, immutable'      # адрес меняется с ?v=
    return resp
