# -*- coding: utf-8 -*-
"""Раздел «Новости»: учителя пишут новости (информатика, олимпиады, достижения), все ставят лайки и комментируют."""
from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.admin.views.decorators import staff_member_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import NewsComment, NewsLike, NewsPost

COMMENT_MAX = 1000
COMMENT_GAP = 15            # секунд между комментариями одного человека (защита от спама)


def _posts(request):
    return (NewsPost.objects.select_related('author', 'author__teacher')
            .annotate(n_likes=Count('likes', distinct=True), n_comments=Count('comments', distinct=True),
                      liked=Exists(NewsLike.objects.filter(post=OuterRef('pk'), user=request.user)))
            .order_by('-pinned', '-created_at', '-id'))     # с annotate(Count) Meta.ordering не применяется — задаём явно


def _lang(request):
    return 'kk' if request.session.get('content_lang') == 'kk' else 'ru'


def _author_name(user):
    if user is None:
        return ''
    st = getattr(user, 'student', None)
    if st is not None and getattr(st, 'full_name', ''):
        return st.full_name
    return user.get_full_name() or user.username


def _can_edit(user, post):
    return user.is_superuser or (user.is_staff and post.author_id == user.id)


@login_required
def news_list(request):
    page = Paginator(_posts(request), 10).get_page(request.GET.get('page'))
    lang = _lang(request)
    for p in page:
        p.localize(lang)
        p.author_name = _author_name(p.author)
        p.can_edit = _can_edit(request.user, p)
    cache.set(f'news:seen:{request.user.id}', NewsPost.objects.order_by('-id').values_list('id', flat=True).first() or 0, None)
    return render(request, 'news_list.html', {'page': page})


@login_required
def news_detail(request, post_id):
    post = _posts(request).filter(id=post_id).first()
    if post is None:
        raise Http404
    post.localize(_lang(request))
    post.author_name = _author_name(post.author)
    post.can_edit = _can_edit(request.user, post)
    comments = list(post.comments.select_related('user', 'user__student', 'user__teacher'))
    for c in comments:
        c.name = _author_name(c.user)
        c.can_delete = request.user.is_staff or c.user_id == request.user.id
        c.is_teacher = c.user.is_staff
    likers = None
    if request.user.is_staff:      # учителям: кто лайкнул
        likers = [(_author_name(l.user), getattr(getattr(l.user, 'student', None), 'school_class', '') or '', l.at)
                  for l in post.likes.select_related('user', 'user__student', 'user__teacher').order_by('-at')]
    return render(request, 'news_detail.html', {'post': post, 'comments': comments, 'comment_max': COMMENT_MAX, 'likers': likers})


@login_required
@require_POST
def news_like(request, post_id):
    post = get_object_or_404(NewsPost, id=post_id)
    like, created = NewsLike.objects.get_or_create(post=post, user=request.user)
    if not created:
        like.delete()
    return JsonResponse({'liked': created, 'count': post.likes.count()})


@login_required
@require_POST
def news_comment(request, post_id):
    post = get_object_or_404(NewsPost, id=post_id)
    text = (request.POST.get('text') or '').strip()
    if not post.comments_open and not request.user.is_staff:
        messages.error(request, 'Комментарии к этой новости закрыты.')
    elif not text:
        pass
    elif len(text) > COMMENT_MAX:
        messages.error(request, f'Комментарий слишком длинный — не больше {COMMENT_MAX} символов.')
    elif not request.user.is_staff and not cache.add(f'news:cgap:{request.user.id}', 1, COMMENT_GAP):
        messages.error(request, 'Не так быстро — подождите несколько секунд перед следующим комментарием.')
    else:
        NewsComment.objects.create(post=post, user=request.user, text=text)
    return redirect(f'/news/{post.id}/#comments')


@login_required
@require_POST
def news_comment_delete(request, comment_id):
    c = get_object_or_404(NewsComment, id=comment_id)
    if request.user.is_staff or c.user_id == request.user.id:
        c.delete()
    return redirect(f'/news/{c.post_id}/#comments')


def _process_image(f):
    """Картинка новости → webp до 1280 px по ширине. ValueError с понятным текстом, если файл не подходит."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    if f.size > 8 * 1024 * 1024:
        raise ValueError('Картинка больше 8 МБ.')
    try:
        im = Image.open(f)
        im.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError('Это не картинка (подойдут JPG, PNG, WEBP).')
    im = ImageOps.exif_transpose(im).convert('RGB')
    if im.width > 1280:
        im = im.resize((1280, round(im.height * 1280 / im.width)), Image.LANCZOS)
    out = BytesIO()
    im.save(out, 'WEBP', quality=82)
    return out.getvalue()


@staff_member_required
def news_edit(request, post_id=None):
    post = get_object_or_404(NewsPost, id=post_id) if post_id else None
    if post is not None and not _can_edit(request.user, post):
        messages.error(request, 'Редактировать новость может только её автор или админ.')
        return redirect('news_detail', post_id=post.id)
    if request.method == 'POST':
        if post is not None and request.POST.get('delete'):
            post.delete()
            messages.success(request, 'Новость удалена.')
            return redirect('news_list')
        title = (request.POST.get('title') or '').strip()[:200]
        body = (request.POST.get('body') or '').strip()
        title_kk = (request.POST.get('title_kk') or '').strip()[:200]
        body_kk = (request.POST.get('body_kk') or '').strip()
        form = {'post': post, 'title': title, 'body': body, 'title_kk': title_kk, 'body_kk': body_kk}
        if not (title or title_kk) or not (body or body_kk):
            messages.error(request, 'Заполните заголовок и текст хотя бы на одном языке.')
            return render(request, 'news_edit.html', form)
        post = post or NewsPost(author=request.user)
        post.title, post.body = title or title_kk, body or body_kk
        post.title_kk, post.body_kk = title_kk, body_kk
        post.pinned = bool(request.POST.get('pinned'))
        post.comments_open = not request.POST.get('comments_closed')
        if request.FILES.get('image'):
            try:
                post.image = _process_image(request.FILES['image'])
                post.image_ver += 1
            except ValueError as e:
                messages.error(request, str(e))
                return render(request, 'news_edit.html', form)
        elif request.POST.get('remove_image'):
            post.image, post.image_ver = None, post.image_ver + 1
        post.save()
        cache.delete('news:last')
        messages.success(request, 'Новость опубликована.')
        return redirect('news_detail', post_id=post.id)
    return render(request, 'news_edit.html', {'post': post, 'title': post.title if post else '', 'body': post.body if post else '',
                                              'title_kk': post.title_kk if post else '', 'body_kk': post.body_kk if post else ''})


@login_required
def news_image(request, post_id, ver):
    post = NewsPost.objects.filter(id=post_id).only('image').first()
    if post is None or not post.image:
        raise Http404
    r = HttpResponse(bytes(post.image), content_type='image/webp')
    r['Cache-Control'] = 'private, max-age=31536000, immutable'
    return r


def unseen_news(user):
    """Есть ли новость, которую пользователь ещё не видел (точка у «Новостей» в меню)."""
    if not user.is_authenticated:
        return False
    last = cache.get('news:last')
    if last is None:
        last = NewsPost.objects.order_by('-id').values_list('id', flat=True).first() or 0
        cache.set('news:last', last, 60)
    return last > (cache.get(f'news:seen:{user.id}') or 0)
