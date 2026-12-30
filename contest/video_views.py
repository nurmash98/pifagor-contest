# -*- coding: utf-8 -*-
"""Видеоуроки: страница учителя (загрузить, привязать к темам, удалить), выдача файла и API.

API (ключ создаётся на странице «Видеоуроки», передаётся в заголовке Authorization: Bearer <ключ>):
  GET    /api/videos/        — темы своих курсов и видеоуроки
  POST   /api/videos/        — multipart: file (.mp4), title, topic (можно несколько), chapters (JSON), duration
  DELETE /api/videos/<id>/   — удалить свой видеоурок"""
import hashlib
import json
import os
import re
import secrets
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt

from .guest import guest_ok
from .models import Course, Topic, VideoApiKey, VideoLesson

MAX_MB = 95                       # Cloudflare не пропускает запросы больше 100 МБ
PIECE = 2 * 1024 * 1024           # отдаём кусками: плеер сам просит следующий, сервер не занят надолго


def folder():
    p = Path(settings.VIDEO_DIR)
    p.mkdir(parents=True, exist_ok=True)
    return p


def my_topics(user):
    """Темы курсов этого учителя (админу — все)."""
    qs = Topic.objects.select_related('course').defer('theory_html').order_by('course__name', 'order', 'name')
    return qs if user.is_superuser else qs.filter(course__in=Course.objects.filter(teachers__user=user))


def my_videos(user):
    """Свои загруженные и те, что уже стоят в темах своих курсов, плюс готовые уроки сайта."""
    from django.db.models import Q
    qs = VideoLesson.objects.prefetch_related('topics__course')
    return qs if user.is_superuser else qs.filter(Q(owner=user) | Q(bundled=True)).distinct()


def _chapters(raw):
    try:
        rows = json.loads(raw) if isinstance(raw, str) and raw.strip() else (raw or [])
    except ValueError:
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and str(r.get('title', '')).strip() and str(r.get('t', '')).split('.')[0].isdigit():
            task = r.get('task')
            out.append({'t': int(float(r['t'])), 'title': str(r['title']).strip()[:120], 'task': task if type(task) is int else None})
    return sorted(out[:40], key=lambda c: c['t'])


def add_video(user, file, title, topic_ids, chapters='', duration=''):
    """Сохраняет файл. Возвращает (урок, '') или (None, текст ошибки)."""
    title = ' '.join((title or '').split())[:200]
    if not title:
        return None, 'Напишите название.'
    if file is None:
        return None, 'Выберите файл с видео.'
    if file.size > MAX_MB * 1024 * 1024:
        return None, f'Файл больше {MAX_MB} МБ. Сожмите видео или поставьте ссылку на YouTube в теме курса.'
    head = file.read(12)
    file.seek(0)
    if head[4:8] != b'ftyp':
        return None, 'Нужен файл MP4.'
    name = uuid.uuid4().hex + '.mp4'
    tmp = folder() / (name + '.part')
    with open(tmp, 'wb') as f:
        for part in file.chunks():
            f.write(part)
    os.replace(tmp, folder() / name)
    dur = str(duration or '').split('.')[0]
    v = VideoLesson.objects.create(title=title, filename=name, owner=user, chapters=_chapters(chapters), duration=min(int(dur), 86400) if dur.isdigit() else 0)
    v.topics.set(my_topics(user).filter(id__in=[i for i in topic_ids if str(i).isdigit()]))
    return v, ''


def remove_video(v):
    name = v.filename
    v.delete()
    (folder() / name).unlink(missing_ok=True)


@staff_member_required
def videos_page(request):
    new_key = ''
    if request.method == 'POST':
        act = request.POST.get('action')
        if act == 'key':
            new_key = secrets.token_urlsafe(30)
            VideoApiKey.objects.update_or_create(user=request.user, defaults={'digest': hashlib.sha256(new_key.encode()).hexdigest()})
        elif act == 'key_off':
            VideoApiKey.objects.filter(user=request.user).delete()
            return redirect('videos')
        elif act == 'add':
            v, err = add_video(request.user, request.FILES.get('file'), request.POST.get('title'), request.POST.getlist('topic'), duration=request.POST.get('duration'))
            messages.error(request, err) if err else messages.success(request, f'Видеоурок «{v.title}» добавлен.')
            return redirect('videos')
        else:
            v = get_object_or_404(my_videos(request.user), id=request.POST.get('id') or 0)
            if act == 'topics':                          # чужие темы не трогаем
                mine = set(my_topics(request.user).values_list('id', flat=True))
                want = {int(i) for i in request.POST.getlist('topic') if i.isdigit()} & mine
                v.topics.set((set(v.topics.values_list('id', flat=True)) - mine) | want)
                messages.success(request, 'Сохранено.')
            elif act == 'delete' and not v.bundled:
                remove_video(v)
                messages.success(request, 'Видеоурок удалён.')
            return redirect('videos')
    videos = list(my_videos(request.user))
    for v in videos:
        v.topic_ids = {t.id for t in v.topics.all()}
    return render(request, 'videos.html', {'videos': videos, 'topics': list(my_topics(request.user)), 'max_mb': MAX_MB, 'new_key': new_key,
                                           'has_key': VideoApiKey.objects.filter(user=request.user).exists(), 'api_url': request.build_absolute_uri('/api/videos/').replace('http://pifagor', 'https://pifagor')})


@guest_ok
def video_file(request, vid):
    """Загруженный файл с поддержкой перемотки (Range) — без неё видео не играет на iPhone."""
    from .views import _course_open_for
    v = get_object_or_404(VideoLesson, id=vid, bundled=False)
    if not request.user.is_staff and not any(_course_open_for(request.user, t.course) for t in v.topics.select_related('course').defer('theory_html')):
        raise Http404
    path = folder() / v.filename
    if not path.is_file():
        raise Http404
    size = path.stat().st_size
    m = re.fullmatch(r'bytes=(\d*)-(\d*)', request.headers.get('Range', '') or '')
    start, end, status = 0, size - 1, 200
    if m and (m[1] or m[2]):
        start = int(m[1]) if m[1] else max(0, size - int(m[2]))
        end = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
        if start >= size or end < start:
            return HttpResponse(status=416, headers={'Content-Range': f'bytes */{size}'})
        end, status = min(end, start + PIECE - 1), 206

    def body():
        with open(path, 'rb') as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                part = f.read(min(65536, left))
                if not part:
                    return
                left -= len(part)
                yield part
    r = StreamingHttpResponse(body(), status=status, content_type='video/mp4')
    r['Content-Length'], r['Accept-Ranges'], r['Cache-Control'] = str(end - start + 1), 'bytes', 'private, max-age=86400'
    if status == 206:
        r['Content-Range'] = f'bytes {start}-{end}/{size}'
    return r


def _row(v):
    return {'id': v.id, 'title': v.title, 'duration': v.duration, 'chapters': v.chapters, 'built_in': v.bundled, 'topics': [t.id for t in v.topics.all()]}


@csrf_exempt
def api(request, vid=None):
    m = re.fullmatch(r'Bearer\s+(\S{20,100})', request.headers.get('Authorization', ''))
    key = VideoApiKey.objects.select_related('user').filter(digest=hashlib.sha256(m[1].encode()).hexdigest()).first() if m else None
    if key is None or not key.user.is_active or not key.user.is_staff:
        return JsonResponse({'error': 'Нужен ключ: Authorization: Bearer <ключ>'}, status=401, json_dumps_params={'ensure_ascii': False})
    js = lambda d, s=200: JsonResponse(d, status=s, json_dumps_params={'ensure_ascii': False})
    if vid is None and request.method == 'GET':
        return js({'topics': [{'id': t.id, 'name': t.name, 'course': t.course.name} for t in my_topics(key.user)], 'videos': [_row(v) for v in my_videos(key.user)]})
    if vid is None and request.method == 'POST':
        v, err = add_video(key.user, request.FILES.get('file'), request.POST.get('title'), request.POST.getlist('topic'), request.POST.get('chapters', ''), request.POST.get('duration'))
        return js({'error': err}, 400) if err else js(_row(v), 201)
    if vid is not None and request.method == 'DELETE':
        v = my_videos(key.user).filter(id=vid, bundled=False).first()
        if v is None:
            return js({'error': 'Не найдено'}, 404)
        remove_video(v)
        return js({'ok': True})
    return js({'error': 'Так нельзя'}, 405)
