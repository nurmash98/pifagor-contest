from django.views.generic import RedirectView
from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    # Вход в админку — через общую страницу входа (там защита от подбора пароля), а не через форму Django-админки.
    path('admin/login/', RedirectView.as_view(url='/login/?next=/admin/', permanent=False)),
    path('admin/', admin.site.urls),
    path('', include('contest.urls')), # Все пути приложения contest
]