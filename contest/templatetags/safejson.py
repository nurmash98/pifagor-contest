"""Фильтр |jsonsafe: JSON-строка для вставки внутрь <script>.
Обычный |safe опасен: название курса или команды вида «</script><script>…» вырвалось бы из скрипта (XSS).
Символы < > & заменяются на \\u003c \\u003e \\u0026 — для JSON это те же символы, но HTML их не видит."""
from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def jsonsafe(value):
    s = '' if value is None else str(value)
    return mark_safe(s.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
                     .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))
