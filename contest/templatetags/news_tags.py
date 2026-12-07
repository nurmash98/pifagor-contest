"""Текст новости: ссылки, абзацы и упоминания учеников @[Фамилия Имя] —
показываются с аватаром и баннером, как в рейтинге."""
import re

from django import template
from django.template.defaultfilters import linebreaks_filter, urlize
from django.template.loader import render_to_string
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

MENTION = re.compile(r'@\[([^\]\n]{2,80})\]')


KZ = str.maketrans('қғәөұүһіңё', 'кгаоуухинe'.replace('e', 'е'))


def _norm(s):
    """Имя без учёта порядка слов, регистра и казахских букв (Қанибек = Канибек)."""
    return ' '.join(sorted((s or '').lower().translate(KZ).split()))


def find_students(names):
    """{имя как написано: Student} — совпадение по словам имени в любом порядке."""
    from ..models import Student
    found = {}
    for name in names:
        words = name.split()
        if not words:
            continue
        key = _norm(name)
        qs = Student.objects.none()
        for w in words:                        # кандидаты по любому слову (регистр как написан)
            qs = qs | Student.objects.filter(full_name__icontains=w)
        for st in qs[:50]:
            if _norm(st.full_name) == key:
                found[name] = st
                break
    return found


@register.simple_tag(takes_context=True)
def news_body(context, body):
    names = list(dict.fromkeys(m.strip() for m in MENTION.findall(body or '')))
    html = str(linebreaks_filter(urlize(body or '', autoescape=True), autoescape=True))
    if not names:
        return mark_safe(html)
    found = find_students(names)
    from ..badge_art import solved_counts
    totals = solved_counts([st.id for st in found.values()]) if found else {}
    lang = context.get('content_lang', 'ru')
    chips = {}
    for i, name in enumerate(names):
        st = found.get(name)
        if st is None:
            chips[name] = f'<b>{escape(name)}</b>'
        else:
            chips[name] = render_to_string('news_mention.html', {
                'st': st, 'solved': totals.get(st.id, 0), 'uid': f'nm{st.id}x{i}', 'content_lang': lang})

    def repl(m):
        from html import unescape
        raw = unescape(m.group(1)).strip()
        return chips.get(raw, m.group(0))
    # в уже экранированном тексте скобки и @ не меняются, а имя могло экранироваться
    return mark_safe(MENTION.sub(repl, html))


@register.simple_tag
def user_photo(user, size=32, fallback=''):
    """Круглое фото учителя (если загружено), иначе — буква имени."""
    from django.urls import reverse
    t = None
    try:
        t = user.teacher
    except Exception:
        t = None
    name = (t.full_name if t else '') or (user.get_full_name() if user else '') or (user.username if user else '?')
    if t is not None and t.photo_ver and t.photo:
        url = reverse('teacher_photo', args=[user.id]) + f'?v={t.photo_ver}'
        return mark_safe(f'<img src="{url}" alt="" class="u-photo" style="width:{int(size)}px;height:{int(size)}px;'
                         f'border-radius:50%;object-fit:cover;flex:0 0 {int(size)}px;vertical-align:middle">')
    if fallback == 'none':
        return ''
    return mark_safe(f'<span class="u-photo u-letter" style="width:{int(size)}px;height:{int(size)}px;flex:0 0 {int(size)}px;'
                     f'border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-weight:800;'
                     f'font-size:{int(size) * 0.45:.0f}px;background:#059669;color:#fff;vertical-align:middle">{escape(name[:1].upper())}</span>')
