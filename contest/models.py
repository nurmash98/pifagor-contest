import re

from django.db import models
from django.utils import timezone
from django.contrib.auth.models import User, Group


# Литер класса — всегда заглавная английская буква, слитно с цифрой: «7F».
# Русские/казахские буквы, похожие на английские, переводим ПО ВИДУ (В→B, С→C, Н→H, Р→P,
# Х→X, М→M, Т→T, К→K…), остальные — по звучанию (Ф→F, Д→D, Г→G, Л→L…).
CYRILLIC_CLASS_LETTERS = {
    'А': 'A', 'В': 'B', 'Е': 'E', 'Ё': 'E', 'К': 'K', 'М': 'M', 'Н': 'H', 'О': 'O',
    'Р': 'P', 'С': 'C', 'Т': 'T', 'Х': 'X', 'У': 'U',
    'Б': 'B', 'Г': 'G', 'Д': 'D', 'З': 'Z', 'И': 'I', 'Й': 'I', 'Л': 'L', 'П': 'P',
    'Ф': 'F', 'Ц': 'C', 'Э': 'E', 'Ы': 'Y',
    'Ә': 'A', 'Ғ': 'G', 'Қ': 'K', 'Ң': 'N', 'Ө': 'O', 'Ұ': 'U', 'Ү': 'U', 'Һ': 'H', 'І': 'I',
}


def normalize_school_class(value):
    """'7f', '7 f', '7 F', '7ф', ' 7 Ф ' → '7F'. Пробелы убираются, буквы — заглавные
    английские. Буквы без понятной английской пары остаются как есть (заглавными)."""
    text = ''.join((value or '').split()).upper()
    return ''.join(CYRILLIC_CLASS_LETTERS.get(ch, ch) for ch in text)


class Student(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    full_name = models.CharField(max_length=150, verbose_name="Имя и Фамилия")
    school_class = models.CharField(max_length=10, verbose_name="Класс (например, 7F)")
    # Блокировка до этого времени (аккаунт user.is_active=False). Пусто при заблокированном
    # аккаунте — блокировка бессрочная, пока учитель не разблокирует.
    blocked_until = models.DateTimeField(null=True, blank=True, verbose_name="Заблокирован до")
    # Рейтинг дуэлей (Эло). Все начинают с 800.
    duel_rating = models.IntegerField(default=800, verbose_name="Рейтинг дуэлей")
    last_seen = models.DateTimeField(null=True, blank=True, db_index=True, verbose_name="Последний раз на сайте")
    duel_games = models.PositiveIntegerField(default=0, verbose_name="Сыграно дуэлей")
    # Тестер дуэлей: пока режим «только тестеры», дуэли видят и могут играть только они.
    duel_tester = models.BooleanField(default=False, verbose_name="Тестер дуэлей")
    # Выбранный аватар (ключ из contest/avatars.py). Пусто — аватар по умолчанию 🎓.
    avatar = models.CharField(max_length=30, blank=True, default='', verbose_name="Аватар")
    # Баннер под именем (ключ из contest/banners.py) и список полученных баннеров через запятую.
    name_banner = models.CharField(max_length=30, blank=True, default='', verbose_name="Баннер под именем")
    owned_banners = models.CharField(max_length=255, blank=True, default='', verbose_name="Полученные баннеры")
    owned_avatars = models.CharField(max_length=255, blank=True, default='', verbose_name="Купленные аватары")
    # «Свой баннер» (покупается за 5000 монет): {"c1": "#hex", "c2": "#hex", "fg": "#hex", "icon": "⭐", "fx": "shine"}
    custom_banner = models.JSONField(default=dict, blank=True, verbose_name="Свой баннер")
    # Обои нового дизайна (contest/walls.py): какие стоят и какие взяты/куплены (ключи через запятую)
    wallpaper = models.CharField(max_length=10, blank=True, default='', verbose_name="Обои")
    owned_walls = models.CharField(max_length=100, blank=True, default='', verbose_name="Полученные обои")
    # Оформление редактора кода (contest/editor_look.py): тема, шрифт, курсор, эффект, размер букв
    editor_look = models.JSONField(default=dict, blank=True, verbose_name="Оформление компилятора")

    def custom_banner_style(self):
        """CSS для «своего баннера» (цвета уже проверены при сохранении)."""
        from .banners import custom_style
        return custom_style(self.custom_banner)

    def save(self, *args, **kwargs):
        self.school_class = normalize_school_class(self.school_class)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.full_name} ({self.school_class})"


# Теги челленджей/праздников: по ним считаются награды (баннеры, челлендж GTA VI), но в фильтрах и выборе тем их не показываем
SPECIAL_TAGS = ('GTA VI', 'Республика күні')


class Tag(models.Model):
    name = models.CharField(max_length=50, unique=True, verbose_name="Название тега")

    @classmethod
    def visible(cls):
        """Теги для фильтров и выбора тем: без олимпиадных (все задачи скрытые) и без тегов челленджей/праздников."""
        olymp_only = cls.objects.filter(tasks__hidden=True).exclude(tasks__hidden=False).values('id')
        return cls.objects.exclude(id__in=olymp_only).exclude(name__in=SPECIAL_TAGS)

    @classmethod
    def for_exams(cls):
        """Теги для выбора задач в СОР/СОЧ: видимые + теги банка задач «только для СОР/СОЧ»."""
        bank = cls.objects.filter(tasks__exam_only=True).values('id')
        return cls.objects.filter(models.Q(id__in=cls.visible().values('id')) | models.Q(id__in=bank)).distinct()

    class Meta:
        verbose_name = "Тег"
        verbose_name_plural = "Теги"
        ordering = ['name']

    def __str__(self):
        return self.name


class Task(models.Model):
    LEVEL_CHOICES = [
        ('A', 'Уровень A (Легкий)'),
        ('B', 'Уровень B (Средний)'),
        ('C', 'Уровень C (Сложный)'),
    ]
    test_cases = models.JSONField(
        default=list, blank=True,
        help_text="Список словарей [{'input': '...', 'output': '...'}] — необязательно, можно добавить позже"
    )
    title = models.CharField(max_length=200, verbose_name="Название задачи")
    level = models.CharField(max_length=1, choices=LEVEL_CHOICES, verbose_name="Уровень")
    description = models.TextField(verbose_name="Описание")
    input_example = models.TextField(verbose_name="Пример ввода")
    output_example = models.TextField(verbose_name="Пример вывода")
    tags = models.ManyToManyField(Tag, related_name='tasks', verbose_name="Теги")
    # Скрытая задача (олимпиадная): её нет в каталоге, дуэлях и случайных СОР/СОЧ —
    # её видят только участники олимпиады, в которую она добавлена.
    hidden = models.BooleanField(default=False, verbose_name="Скрыта (только для олимпиады)")
    # Банк задач для СОР/СОЧ: hidden=True (ученики не видят её в каталоге, курсах, играх),
    # но учитель может поставить её в СОР/СОЧ — там ученик и откроет её впервые.
    exam_only = models.BooleanField(default=False, verbose_name="Только для СОР/СОЧ")
    # Олимпиадная оценка по группам тестов: баллы групп [20, 50, 30] (группа N — test_cases[i]['group'] == N;
    # группа 0 — примеры, без баллов). Баллы группы даются, только если пройдены ВСЕ её тесты.
    test_groups = models.JSONField(default=list, blank=True, verbose_name="Баллы групп тестов")
    time_limit = models.PositiveSmallIntegerField(default=1, verbose_name="Лимит времени на тест (сек)")
    # Олимпиадное оформление: ограничения каждой группы тестов (для таблицы групп) и все примеры
    # [{"input", "output", "note", "note_kk"}] — показываются таблицей под условием.
    group_notes = models.JSONField(default=list, blank=True, verbose_name="Ограничения групп")
    group_notes_kk = models.JSONField(default=list, blank=True, verbose_name="Ограничения групп (қазақша)")
    examples = models.JSONField(default=list, blank=True, verbose_name="Примеры")

    # Казахская версия условия — необязательна. Если не заполнена, сайт
    # показывает русский текст (переключатель RU/KZ в шапке сайта).
    title_kk = models.CharField(max_length=200, blank=True, verbose_name="Атауы (қазақша)")
    description_kk = models.TextField(blank=True, verbose_name="Сипаттамасы (қазақша)")
    input_example_kk = models.TextField(blank=True, verbose_name="Кіріс мысалы (қазақша)")
    output_example_kk = models.TextField(blank=True, verbose_name="Шығыс мысалы (қазақша)")
    hint = models.TextField(blank=True, verbose_name="Подсказка (ассистент в «Компании»)")
    hint_kk = models.TextField(blank=True, verbose_name="Кеңес (қазақша)")

    def get_display_title(self, lang='ru'):
        return self.title_kk if lang == 'kk' and self.title_kk else self.title

    def get_display_description(self, lang='ru'):
        return self.description_kk if lang == 'kk' and self.description_kk else self.description

    def get_display_input_example(self, lang='ru'):
        return self.input_example_kk if lang == 'kk' and self.input_example_kk else self.input_example

    def get_display_output_example(self, lang='ru'):
        return self.output_example_kk if lang == 'kk' and self.output_example_kk else self.output_example

    class Meta:
        # Задачи по умолчанию отсортированы по уровню (легкие → сложные), затем по названию.
        # Это автоматически сортирует задачи ВЕЗДЕ, где они выводятся без своего явного
        # order_by — каталог задач, список задач внутри темы курса и т.п.
        ordering = ['level', 'title']

    def __str__(self):
        label = f"[{self.level}] {self.title}"
        if self.pk:
            tag_names = ", ".join(self.tags.values_list('name', flat=True))
            if tag_names:
                label = f"{label} ({tag_names})"
        return label


class Course(models.Model):
    name = models.CharField(max_length=200, verbose_name="Название курса")
    description = models.TextField(blank=True, verbose_name="Описание")
    is_visible = models.BooleanField(default=False, verbose_name="Видно ученикам",
                                      help_text="Пока не включено — курс виден только учителям/админу")
    created_by = models.ForeignKey('Teacher', null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='created_courses', verbose_name="Кем создан")
    created_at = models.DateTimeField(auto_now_add=True)
    visible_classes = models.CharField(
        max_length=255, blank=True, verbose_name="Классы, которым виден курс",
        help_text="Через запятую, например: 7F, 10A. Пусто — виден всем классам")

    class Meta:
        verbose_name = "Курс"
        verbose_name_plural = "Курсы"
        ordering = ['name']

    def __str__(self):
        return self.name

    def visible_class_list(self):
        return [normalize_school_class(c) for c in self.visible_classes.split(',') if c.strip()]

    def set_visible_classes(self, classes):
        self.visible_classes = ', '.join(dict.fromkeys(normalize_school_class(c) for c in classes if c))

    def visible_to_class(self, school_class):
        """Пустой список классов — курс для всех."""
        classes = self.visible_class_list()
        return not classes or normalize_school_class(school_class) in classes


class Topic(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='topics', verbose_name="Курс")
    name = models.CharField(max_length=200, verbose_name="Название темы")
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок отображения")
    theory_video_url = models.URLField(
        blank=True, verbose_name="Видеоурок (ссылка на YouTube)",
        help_text="Необязательно. Ученик сможет открыть видео отдельной страницей."
    )
    # Теория — HTML-файл, который загружает учитель. Храним его содержимое прямо в базе
    # (а не файлом на диске): на Render диск стирается при каждом деплое.
    theory_html = models.TextField(blank=True, verbose_name="Теория (HTML)")
    theory_filename = models.CharField(max_length=255, blank=True, verbose_name="Имя файла теории")
    tasks = models.ManyToManyField(Task, blank=True, related_name='topics', verbose_name="Задачи")

    class Meta:
        verbose_name = "Тема"
        verbose_name_plural = "Темы"
        ordering = ['course', 'order', 'name']

    def __str__(self):
        return f"{self.course.name} — {self.name}"

    def effective_task_ids(self):
        """Задачи темы для статистики: если у темы есть подтемы — задачи только подтем
        (свои задачи темы тогда не показываются), иначе — задачи самой темы."""
        subs = list(self.subtopics.all())
        if subs:
            ids = []
            for sub in subs:
                ids.extend(t.id for t in sub.tasks.all())
            return list(dict.fromkeys(ids))
        return [t.id for t in self.tasks.all()]

    def youtube_embed_url(self):
        """URL для встраивания ролика (<iframe>), если ссылка похожа на YouTube."""
        if not self.theory_video_url:
            return None
        match = re.search(r'(?:v=|youtu\.be/|embed/|shorts/|live/)([A-Za-z0-9_-]{11})', self.theory_video_url)
        return f'https://www.youtube.com/embed/{match.group(1)}?rel=0' if match else None


class Subtopic(models.Model):
    """Подтема внутри темы курса: название и теория (HTML-файл). Без видео и задач."""
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name='subtopics', verbose_name="Тема")
    name = models.CharField(max_length=200, verbose_name="Название подтемы")
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок отображения")
    theory_html = models.TextField(blank=True, verbose_name="Теория (HTML)")
    theory_filename = models.CharField(max_length=255, blank=True, verbose_name="Имя файла теории")
    tasks = models.ManyToManyField(Task, blank=True, related_name='subtopics', verbose_name="Задачи")

    class Meta:
        verbose_name = "Подтема"
        verbose_name_plural = "Подтемы"
        ordering = ['topic', 'order', 'name']

    def __str__(self):
        return f"{self.topic.name} — {self.name}"


class Teacher(models.Model):
    """Профиль учителя. Создаётся только админом (суперпользователем) в Django admin —
    сами учителя не могут регистрироваться и назначать других учителей."""
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    full_name = models.CharField(max_length=150, verbose_name="Имя и Фамилия")
    classes = models.CharField(
        max_length=255, blank=True,
        verbose_name="Классы",
        help_text="Классы этого учителя через запятую, например: 7F, 10A (пробелы, регистр и русские буквы исправятся сами)"
    )
    courses = models.ManyToManyField(Course, blank=True, related_name='teachers', verbose_name="Курсы")
    photo = models.BinaryField(null=True, blank=True, editable=False)     # webp 320×320 — фото профиля
    photo_ver = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        verbose_name = "Учитель"
        verbose_name_plural = "Учителя"

    def __str__(self):
        return self.full_name

    def class_list(self):
        """Список классов учителя в стандартном виде, например ['7F', '10A']."""
        return [normalize_school_class(c) for c in self.classes.split(',') if c.strip()]

    def save(self, *args, **kwargs):
        self.classes = ', '.join(dict.fromkeys(self.class_list()))
        super().save(*args, **kwargs)
        # Учитель автоматически получает доступ в админку и нужные права,
        # чтобы админу не пришлось настраивать это вручную каждый раз.
        if not self.user.is_staff:
            self.user.is_staff = True
            self.user.save(update_fields=['is_staff'])
        teachers_group, _ = Group.objects.get_or_create(name='Teachers')
        self.user.groups.add(teachers_group)





class ClassBonus(models.Model):
    """Баллы, которые учитель вручную ставит целому классу — за атмосферу/вайб на уроке.
    Это НЕ про успеваемость (та считается по решённым задачам) — учитель ставит баллы
    просто когда ему хочется, без какой-либо строгой методики или обязательных условий."""
    school_class = models.CharField(max_length=10, verbose_name="Класс")
    points = models.IntegerField(verbose_name="Баллы")
    given_by = models.ForeignKey(
        'Teacher', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='class_bonuses', verbose_name="Кто поставил"
    )
    comment = models.CharField(max_length=255, blank=True, verbose_name="Комментарий")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Баллы классу"
        verbose_name_plural = "Баллы классам"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        self.school_class = normalize_school_class(self.school_class)
        super().save(*args, **kwargs)

    def __str__(self):
        sign = '+' if self.points > 0 else ''
        return f"{self.school_class}: {sign}{self.points}"


class Submission(models.Model):
    STATUS_CHOICES = [
        ('TODO', 'В Бэклоге'),
        ('IN_PROGRESS', 'В работе'),
        ('TESTING', 'На проверке'),
        ('DONE', 'Решено'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='submissions')
    task = models.ForeignKey(Task, on_delete=models.CASCADE)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='TODO')
    code = models.TextField(blank=True, null=True, verbose_name="Код ученика")
    score = models.IntegerField(default=0, verbose_name="Баллы (0-10)")
    teacher_comment = models.TextField(blank=True, null=True, help_text="Комментарий преподавателя")
    last_submitted_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Последняя отправка на проверку"
    )
    # Черновик: последний набранный, но ещё не отправленный код (сохраняется сам, пока ученик пишет)
    draft_code = models.TextField(blank=True, null=True, verbose_name="Черновик кода")
    draft_at = models.DateTimeField(null=True, blank=True, verbose_name="Черновик сохранён")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Автоматический прогон кода ученика против Task.test_cases при отправке —
    # ПОДСКАЗКА ученику и преподавателю, не официальная оценка (её всё равно
    # ставит преподаватель вручную, см. score выше). Смотрите contest/autotest.py.
    autotest_passed = models.IntegerField(null=True, blank=True, verbose_name="Автотесты: пройдено")
    autotest_total = models.IntegerField(null=True, blank=True, verbose_name="Автотесты: всего")
    autotest_results = models.JSONField(
        default=list, blank=True,
        verbose_name="Автотесты: детали по каждому тесту",
        help_text="[{'ok': bool, 'error': None|'timeout'|'memory'|str, 'expected': str, 'actual': str}, ...]",
    )
    autotest_checked_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Когда прошёл последний прогон автотестов",
    )

    # Была ли хоть одна попытка проверена учителем. Нужна отдельно от status: когда ученик
    # отправляет новую попытку после проверки, status снова TESTING (чтобы учитель увидел её
    # в очереди), но лучшая оценка за прошлые попытки должна продолжать считаться в
    # лидерборде/профиле. score выше — это ИТОГОВАЯ оценка = максимум среди всех попыток.
    is_graded = models.BooleanField(default=False, verbose_name="Проверено хотя бы раз")

    def save(self, *args, **kwargs):
        if self.status == 'DONE':
            self.is_graded = True
        super().save(*args, **kwargs)

    def recalc_final_score(self):
        """Итоговая оценка = максимальная среди всех проверенных попыток."""
        best = self.attempts.filter(score__isnull=False).aggregate(best=models.Max('score'))['best']
        if best is not None:
            self.score = best
            self.is_graded = True
        return self.score

    def __str__(self):
        return f"{self.student.full_name} - {self.task.title} ({self.status})"


class Attempt(models.Model):
    """Одна отправка кода учеником по задаче (попытка) — с оценкой и комментарием учителя
    именно за эту попытку. Итоговая оценка по задаче (Submission.score) — лучшая из них."""
    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name='attempts')
    number = models.PositiveIntegerField(verbose_name="Номер попытки")
    code = models.TextField(blank=True, verbose_name="Код")
    submitted_at = models.DateTimeField(verbose_name="Отправлено")
    score = models.IntegerField(null=True, blank=True, verbose_name="Оценка (0-10)")
    teacher_comment = models.TextField(blank=True, verbose_name="Комментарий учителя")
    graded_at = models.DateTimeField(null=True, blank=True, verbose_name="Проверено")
    # Оценка выставлена автоматически по автотестам (а не учителем вручную).
    auto_graded = models.BooleanField(default=False, verbose_name="Оценено автоматически")
    tests_passed = models.IntegerField(null=True, blank=True, verbose_name="Тестов пройдено")
    tests_total = models.IntegerField(null=True, blank=True, verbose_name="Тестов всего")
    # Что браузер насчитал на странице задачи (подсказка учителю, подделать можно):
    # нажатия клавиш и касания/движения мыши. 0 и 0 — страницу, похоже, никто не трогал.
    key_count = models.PositiveIntegerField(null=True, blank=True, verbose_name="Нажатий клавиш")
    pointer_count = models.PositiveIntegerField(null=True, blank=True, verbose_name="Движений мыши/касаний")

    class Meta:
        verbose_name = "Попытка"
        verbose_name_plural = "Попытки"
        ordering = ['-number']

    @property
    def is_graded(self):
        return self.score is not None

    def __str__(self):
        return f"Попытка #{self.number} — {self.submission}"

class LoginEvent(models.Model):
    """Успешный вход в аккаунт: с какого устройства (User-Agent) и адреса — для списка
    подозрительных входов у учителя."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='login_events')
    at = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['-at']


class StudentBadge(models.Model):
    """Полученный учеником значок (каталог значков — contest/badges.py). Строка создаётся один
    раз; seen=False — ученик ещё не видел всплывающее «Новый значок!»."""
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='badges')
    key = models.CharField(max_length=40)
    awarded_at = models.DateTimeField()
    seen = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'key'], name='unique_student_badge')]
        ordering = ['awarded_at']

    def __str__(self):
        return f"{self.student} — {self.key}"


class Exam(models.Model):
    """СОР / СОЧ (БЖБ / ТЖБ): учитель выбирает класс, время начала, длительность и задачи.
    Каждая задача — до 10 баллов (по автотестам), оценка за экзамен — средний балл по всем
    задачам экзамена. Сложность задач здесь не влияет на баллы."""
    KIND_CHOICES = [('SOR', 'СОР'), ('SOCH', 'СОЧ'), ('OLYM', 'Олимпиада')]

    kind = models.CharField(max_length=4, choices=KIND_CHOICES, default='SOR', verbose_name="Тип")
    title = models.CharField(max_length=200, verbose_name="Название")
    school_class = models.CharField(max_length=10, verbose_name="Класс")
    start_at = models.DateTimeField(verbose_name="Начало")
    duration_minutes = models.PositiveIntegerField(verbose_name="Длительность (минут)")
    tasks = models.ManyToManyField(Task, related_name='exams', verbose_name="Задачи")
    # 0 — все ученики решают все выбранные задачи; N > 0 — каждому ученику при старте
    # компьютер случайно выбирает N задач из выбранных учителем (у соседей — разные варианты).
    random_count = models.PositiveIntegerField(default=0, verbose_name="Случайных задач каждому (0 — все)")
    # Случайный режим: условия для каждой задачи — [{"tag": id тега или null, "level": "A"/"B"/"C"/""}].
    # Необязательное "tasks": [id, ...] — учитель сам выбрал, какие именно задачи могут выпасть.
    # При старте каждому ученику для каждого условия выпадает своя случайная задача с тестами.
    random_slots = models.JSONField(default=list, blank=True, verbose_name="Условия случайных задач")
    # Четверть (1–4): по ней СОР/СОЧ группируются у учителя; название составляется само.
    quarter = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Четверть")
    # Олимпиада: видят только ученики, которых добавил учитель (из любых классов); класс не нужен.
    participants = models.ManyToManyField('Student', blank=True, related_name='olympiads',
                                          verbose_name="Участники олимпиады")
    # Олимпиада: после окончания (и всего доп. времени) участники могут дорешивать задачи без ограничения времени.
    # Баллы дорешивания хранятся отдельно (UpsolveAnswer) и на места не влияют.
    upsolve = models.BooleanField(default=True, verbose_name="Дорешивание после окончания")
    created_by = models.ForeignKey('Teacher', null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='exams', verbose_name="Кто создал")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "СОР/СОЧ"
        verbose_name_plural = "СОР/СОЧ"
        ordering = ['-start_at']

    def save(self, *args, **kwargs):
        self.school_class = normalize_school_class(self.school_class)
        super().save(*args, **kwargs)

    @property
    def end_at(self):
        from datetime import timedelta
        return self.start_at + timedelta(minutes=self.duration_minutes)

    @property
    def is_random(self):
        return self.random_count > 0

    @property
    def is_olympiad(self):
        return self.kind == 'OLYM'

    def slot_list(self):
        """Условия случайных задач с подписями: [{'tag': id, 'level': 'B', 'label': '#циклы · B'}]."""
        tag_names = dict(Tag.objects.filter(id__in=[sl.get('tag') for sl in self.random_slots if sl.get('tag')])
                         .values_list('id', 'name'))
        out = []
        for sl in self.random_slots:
            parts = []
            if sl.get('tag'):
                parts.append('#' + tag_names.get(sl['tag'], '?'))
            if sl.get('level'):
                parts.append(sl['level'])
            if sl.get('tasks'):
                parts.append(f"выбрано задач: {len(sl['tasks'])}")
            out.append({'tag': sl.get('tag'), 'level': sl.get('level') or '',
                        'label': ' · '.join(parts) or 'любая'})
        return out

    def tasks_per_student(self):
        return self.random_count if self.is_random else len(self.tasks.all())

    def status(self, now=None):
        """'upcoming' — ещё не началось, 'active' — идёт, 'finished' — время вышло."""
        from django.utils import timezone
        now = now or timezone.now()
        if now < self.start_at:
            return 'upcoming'
        return 'active' if now < self.end_at else 'finished'

    def __str__(self):
        return f"{self.get_kind_display()} «{self.title}»" + (f" ({self.school_class})" if self.school_class else "")


class ExamRetake(models.Model):
    """Пересдача СОР/СОЧ: учитель после экзамена выбирает конкретных учеников и назначает им
    своё время. Каждому из них при старте выпадают ДРУГИЕ случайные задачи (не те, что были на
    экзамене). Оценка за пересдачу хранится отдельно — у ученика видны обе: за экзамен и за пересдачу."""
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name='retakes', verbose_name="Экзамен")
    students = models.ManyToManyField('Student', related_name='exam_retakes', verbose_name="Ученики")
    start_at = models.DateTimeField(verbose_name="Начало пересдачи")
    duration_minutes = models.PositiveIntegerField(verbose_name="Длительность (минут)")
    created_by = models.ForeignKey('Teacher', null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='exam_retakes', verbose_name="Кто назначил")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Пересдача СОР/СОЧ"
        verbose_name_plural = "Пересдачи СОР/СОЧ"
        ordering = ['start_at']

    @property
    def end_at(self):
        from datetime import timedelta
        return self.start_at + timedelta(minutes=self.duration_minutes)

    def status(self, now=None):
        """'upcoming' — ещё не началась, 'active' — идёт, 'finished' — время вышло."""
        from django.utils import timezone
        now = now or timezone.now()
        if now < self.start_at:
            return 'upcoming'
        return 'active' if now < self.end_at else 'finished'

    def __str__(self):
        return f"Пересдача {self.exam} — {self.start_at:%d.%m.%Y %H:%M}"


class ExamAttempt(models.Model):
    """Ученик нажал «Начать» на экзамене. Пока попытка идёт (не завершена и время экзамена
    не вышло), Курсы и Все задачи для него закрыты."""
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name='attempts')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='exam_attempts')
    started_at = models.DateTimeField(verbose_name="Начал")
    finished_at = models.DateTimeField(null=True, blank=True, verbose_name="Завершил досрочно")
    # Для СОР/СОЧ со случайными задачами — id задач, выпавших этому ученику (в порядке показа).
    task_ids = models.JSONField(default=list, blank=True, verbose_name="Выпавшие задачи")
    # Пусто — это попытка самого экзамена; иначе — попытка пересдачи (задачи всегда случайные).
    retake = models.ForeignKey(ExamRetake, null=True, blank=True, on_delete=models.CASCADE,
                               related_name='attempts', verbose_name="Пересдача")
    # Полноэкранный режим: каждый выход (Esc, другое окно, другая вкладка, обновление) записывается;
    # на 3-м выходе работа завершается. Попытка привязана к одному браузеру (ключ сессии).
    exits = models.PositiveSmallIntegerField(default=0, verbose_name="Выходов из полного экрана")
    exit_log = models.JSONField(default=list, blank=True, verbose_name="Журнал выходов")
    client = models.CharField(max_length=64, blank=True, default='', verbose_name="Браузер (сессия)")
    finish_reason = models.CharField(max_length=16, blank=True, default='', verbose_name="Причина завершения")

    class Meta:
        verbose_name = "Попытка СОР/СОЧ"
        verbose_name_plural = "Попытки СОР/СОЧ"
        constraints = [
            models.UniqueConstraint(fields=['exam', 'student'], condition=models.Q(retake__isnull=True),
                                    name='unique_exam_attempt'),
            models.UniqueConstraint(fields=['retake', 'student'], condition=models.Q(retake__isnull=False),
                                    name='unique_retake_attempt'),
        ]

    @property
    def window(self):
        """Что задаёт время попытки: пересдача (если это она) или сам экзамен."""
        return self.retake if self.retake_id else self.exam

    def is_active(self, now=None):
        from django.utils import timezone
        now = now or timezone.now()
        return self.finished_at is None and now < self.window.end_at

    def get_absolute_url(self):
        from django.urls import reverse
        if self.retake_id:
            return reverse('retake_detail', args=[self.exam_id, self.retake_id])
        return reverse('exam_detail', args=[self.exam_id])

    def task_list(self):
        """Задачи этого ученика: выпавшие случайно, либо все задачи экзамена."""
        if self.retake_id:
            by_id = {t.id: t for t in Task.objects.defer('test_cases').filter(id__in=self.task_ids)}
            return [by_id[i] for i in self.task_ids if i in by_id]
        if self.exam.is_random and self.task_ids:
            by_id = {t.id: t for t in Task.objects.defer('test_cases').filter(id__in=self.task_ids)}
            return [by_id[i] for i in self.task_ids if i in by_id]
        return list(self.exam.tasks.defer('test_cases'))

    def grade(self):
        """Оценка из 10 — средний балл по ВСЕМ задачам ученика (не сданная задача = 0)."""
        ids = {t.id for t in self.task_list()}
        task_count = len(ids)
        if not task_count:
            return 0
        total = sum(a.best_score for a in self.answers.all() if a.task_id in ids)
        return round(total / task_count, 1)

    def __str__(self):
        return f"{self.student} — {self.exam}"


class ExamAnswer(models.Model):
    """Решение одной задачи экзамена: последний отправленный код и лучший результат."""
    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name='answers')
    task = models.ForeignKey(Task, on_delete=models.CASCADE)
    code = models.TextField(blank=True, verbose_name="Последний код")
    best_code = models.TextField(blank=True, verbose_name="Код с лучшим результатом")
    best_score = models.IntegerField(default=0, verbose_name="Лучший балл (0-10)")
    tests_passed = models.IntegerField(default=0)
    tests_total = models.IntegerField(default=0)
    results = models.JSONField(default=list, blank=True)
    # Язык последней отправки и лучшего решения: на олимпиаде можно писать на Python или C++.
    language = models.CharField(max_length=8, default='python', verbose_name="Язык")
    best_language = models.CharField(max_length=8, default='python', verbose_name="Язык лучшего решения")
    compile_error = models.TextField(blank=True, default='', verbose_name="Ошибка компиляции")
    submissions_count = models.PositiveIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Ответ на СОР/СОЧ"
        verbose_name_plural = "Ответы на СОР/СОЧ"
        unique_together = [('attempt', 'task')]


class StudyRoom(models.Model):
    """3D-коворкинг класса на урок: ученики сидят за столами и решают задачи, выбранные учителем.
    Позиции, сообщения и поднятые руки живут в кеше (не в базе) — см. contest/room.py."""
    school_class = models.CharField(max_length=20, verbose_name="Класс")
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='study_rooms', verbose_name="Учитель")
    title = models.CharField(max_length=120, blank=True, verbose_name="Тема урока")
    tasks = models.ManyToManyField('Task', blank=True, verbose_name="Задачи урока")
    theory_topic = models.ForeignKey('Topic', null=True, blank=True, on_delete=models.SET_NULL, verbose_name="Теория из курса")
    theory_subtopic = models.ForeignKey('Subtopic', null=True, blank=True, on_delete=models.SET_NULL, verbose_name="Подтема курса")
    theory_sel = models.JSONField(default=dict, blank=True, verbose_name="Выбранные темы/подтемы (для теории)")
    swap_limit = models.PositiveSmallIntegerField(null=True, blank=True, default=2, verbose_name="Сколько раз можно поменять задачу (пусто — без ограничений)")
    theory_text = models.TextField(blank=True, verbose_name="Теория / заметки учителя")
    task_order = models.JSONField(default=list, blank=True, verbose_name="Порядок выдачи задач (id)")
    started_at = models.DateTimeField(auto_now_add=True)
    ends_at = models.DateTimeField(null=True, blank=True, verbose_name="Закрыть автоматически")
    closed_at = models.DateTimeField(null=True, blank=True)
    top_awarded = models.BooleanField(default=False, verbose_name="Места награждены монетами")

    class Meta:
        verbose_name = "Коворкинг (урок)"
        verbose_name_plural = "Коворкинги (уроки)"
        ordering = ['-started_at']

    def is_open(self, now=None):
        from django.utils import timezone
        now = now or timezone.now()
        return self.closed_at is None and (self.ends_at is None or now < self.ends_at)

    def __str__(self):
        return f'{self.school_class}: {self.title or "коворкинг"}'


class OfficeDay(models.Model):
    """«Офис выходного дня» (сб/вс 9:00–20:00, без учителя): один рабочий день. После 20:00 топ-3 каждой параллели
    по заработку получают по 20 монет (finalized — награды уже выданы)."""
    day = models.DateField(unique=True)
    finalized = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Офис выходного дня"
        verbose_name_plural = "Офис выходного дня"
        ordering = ['-day']


class OfficePackage(models.Model):
    """Задание руководителя кабинета в офисе выходного дня: 3 нерешённые задачи по выбранной теме
    на уровне, где ученик остановился. Решил все три — премия (bonus) к зарплате дня."""
    day = models.DateField()
    student = models.ForeignKey('Student', on_delete=models.CASCADE, related_name='office_packages')
    grade = models.CharField(max_length=4, blank=True)
    tag_name = models.CharField(max_length=100, blank=True)
    level = models.CharField(max_length=1, blank=True)
    tasks = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    done_at = models.DateTimeField(null=True, blank=True)
    bonus = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Задание руководителя (офис)"
        verbose_name_plural = "Задания руководителя (офис)"
        ordering = ['-created_at']


class OfficeSolve(models.Model):
    """Задача, впервые решённая на 10/10 в офисе выходного дня: двойные монеты и «зарплата» в тенге."""
    day = models.DateField()
    student = models.ForeignKey('Student', on_delete=models.CASCADE, related_name='office_solves')
    task = models.ForeignKey('Task', on_delete=models.CASCADE)
    grade = models.CharField(max_length=4, blank=True, verbose_name="Параллель")
    money = models.PositiveIntegerField(default=0)
    coins = models.PositiveIntegerField(default=0, verbose_name="Доп. монеты (x2)")
    at = models.DateTimeField()

    class Meta:
        verbose_name = "Решение в офисе"
        verbose_name_plural = "Решения в офисе"
        unique_together = [('student', 'task')]
        ordering = ['at']


class RoomAssignment(models.Model):
    """«Компания Пифагор»: задание, которое ученик-сотрудник получил у руководителя (учителя).
    Пока задание не выполнено (задача не решена полностью), нового не дают. За выполненное — зарплата."""
    room = models.ForeignKey(StudyRoom, on_delete=models.CASCADE, related_name='assignments')
    student = models.ForeignKey('Student', on_delete=models.CASCADE, related_name='room_assignments')
    task = models.ForeignKey('Task', on_delete=models.CASCADE)
    pay = models.PositiveIntegerField(default=0, verbose_name="Зарплата за задание, ₸")
    assigned_at = models.DateTimeField(auto_now_add=True)
    done_at = models.DateTimeField(null=True, blank=True)
    # Ученик поменял задание: оно уходит в конец очереди (может попасться снова позже)
    skipped_at = models.DateTimeField(null=True, blank=True, verbose_name="Отложено учеником")
    skips = models.PositiveSmallIntegerField(default=0, verbose_name="Сколько раз меняли")

    class Meta:
        verbose_name = "Задание в компании"
        verbose_name_plural = "Задания в компании"
        unique_together = [('room', 'student', 'task')]
        ordering = ['assigned_at']


class CompanyLedger(models.Model):
    """Личный счёт сотрудника «Компании Пифагор» (тенге игры), продолжается из урока в урок.
    + зарплата за урок (kind='salary', начисляется по окончании урока), − покупки (кофе и т.п.)."""
    student = models.ForeignKey('Student', on_delete=models.CASCADE, related_name='company_ledger')
    room = models.ForeignKey('StudyRoom', null=True, blank=True, on_delete=models.SET_NULL)
    amount = models.IntegerField()
    kind = models.CharField(max_length=16)
    note = models.CharField(max_length=120, blank=True)
    key = models.CharField(max_length=40)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Счёт сотрудника (операция)"
        verbose_name_plural = "Счёт сотрудников компании"
        constraints = [models.UniqueConstraint(fields=['student', 'key'], name='uniq_company_ledger_key')]
        indexes = [models.Index(fields=['student', 'kind'])]


class AiCall(models.Model):
    """Один вызов ИИ-подсказки — для аналитики расходов (/teacher/ai-status/)."""
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    student = models.ForeignKey('Student', null=True, blank=True, on_delete=models.SET_NULL)
    task = models.ForeignKey('Task', null=True, blank=True, on_delete=models.SET_NULL)
    source = models.CharField(max_length=8, default='task')          # task | room
    model = models.CharField(max_length=40, blank=True, default='')
    cached = models.BooleanField(default=False)                       # ответ из кэша — Claude не вызывали
    ok = models.BooleanField(default=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Вызов ИИ"
        verbose_name_plural = "Вызовы ИИ"


class HintUse(models.Model):
    """Платная подсказка (разбор кода / ИИ), открытая учеником в «Компании» или «Офисе» — снижает зарплату за задачу.
    ctx: 'room:<id>' или 'office:<дата>'. Один уровень на задачу оплачивается один раз."""
    student = models.ForeignKey('Student', on_delete=models.CASCADE, related_name='hint_uses')
    task = models.ForeignKey('Task', on_delete=models.CASCADE)
    ctx = models.CharField(max_length=24)
    level = models.PositiveSmallIntegerField()
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Платная подсказка"
        verbose_name_plural = "Платные подсказки"
        constraints = [models.UniqueConstraint(fields=['student', 'task', 'ctx', 'level'], name='uniq_hint_use')]
        indexes = [models.Index(fields=['ctx', 'student'])]


class RoomFine(models.Model):
    """«Компания Пифагор»: штраф, который руководитель (учитель) выписал сотруднику — вычитается из зарплаты."""
    room = models.ForeignKey(StudyRoom, on_delete=models.CASCADE, related_name='fines')
    student = models.ForeignKey('Student', on_delete=models.CASCADE, related_name='room_fines')
    amount = models.PositiveIntegerField(verbose_name="Штраф, ₸")
    reason = models.CharField(max_length=100, blank=True, verbose_name="За что")
    by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Штраф в компании"
        verbose_name_plural = "Штрафы в компании"
        ordering = ['at']


class UpsolveAnswer(models.Model):
    """Дорешивание олимпиады: решение задачи после окончания. На места и итоги олимпиады не влияет."""
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name='upsolve_answers')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='upsolve_answers')
    task = models.ForeignKey(Task, on_delete=models.CASCADE)
    code = models.TextField(blank=True, verbose_name="Последний код")
    best_code = models.TextField(blank=True, verbose_name="Код с лучшим результатом")
    best_score = models.IntegerField(default=0, verbose_name="Лучший балл (0-100)")
    tests_passed = models.IntegerField(default=0)
    tests_total = models.IntegerField(default=0)
    results = models.JSONField(default=list, blank=True)
    language = models.CharField(max_length=8, default='python', verbose_name="Язык")
    best_language = models.CharField(max_length=8, default='python', verbose_name="Язык лучшего решения")
    compile_error = models.TextField(blank=True, default='', verbose_name="Ошибка компиляции")
    submissions_count = models.PositiveIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Дорешивание олимпиады"
        verbose_name_plural = "Дорешивание олимпиад"
        unique_together = [('exam', 'student', 'task')]


class SiteSettings(models.Model):
    """Общие переключатели сайта (одна строка, pk=1). Пока — режим дуэлей."""
    DUEL_MODES = [('off', 'Выключены'), ('testers', 'По классам'), ('all', 'Для всех')]
    duels_mode = models.CharField(max_length=10, choices=DUEL_MODES, default='testers', verbose_name="Режим дуэлей")
    # Классы, которым преподаватели открыли дуэли (через запятую). Работает, пока режим не «выключены».
    duels_classes = models.CharField(max_length=500, blank=True, default='', verbose_name="Классы с доступом к дуэлям")

    # Теги задач для дуэлей по классам: {"7F": [tag_id, ...]}. Нет записи или пусто — задачи любых тегов.
    duels_class_tags = models.JSONField(default=dict, blank=True, verbose_name="Теги дуэлей по классам")
    # Темы дуэлей по параллелям (5-6, 7, 8-9, 10-11): {"7": [tag_id, ...]}. Пусто — все темы. Задаёт админ дуэлей.
    duels_group_tags = models.JSONField(default=dict, blank=True, verbose_name="Темы дуэлей по параллелям")

    # Новый дизайн «рабочий стол»: кому показывать (contest/home.py)
    DESIGN_MODES = [('off', 'Никому (старый дизайн)'), ('admin', 'Только админу'), ('staff', 'Учителям и админу'), ('all', 'Всем')]
    new_design = models.CharField(max_length=10, choices=DESIGN_MODES, default='off', verbose_name="Новый дизайн")
    # Гость: сайт без входа, только просмотр (contest/guest.py)
    guest_open = models.BooleanField(default=True, verbose_name="Гостям открыт просмотр")
    walls_sale = models.BooleanField(default=False, verbose_name="Обои продаются за монеты")

    def duel_class_list(self):
        return [normalize_school_class(c) for c in self.duels_classes.split(',') if c.strip()]

    def set_duel_classes(self, classes):
        self.duels_classes = ', '.join(dict.fromkeys(normalize_school_class(c) for c in classes if c))

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    class Meta:
        verbose_name = "Настройки сайта"
        verbose_name_plural = "Настройки сайта"


class DuelQueueEntry(models.Model):
    """Ученик, который ждёт соперника в очереди «Найти игру»."""
    student = models.OneToOneField(Student, on_delete=models.CASCADE, related_name='duel_queue')
    rating = models.IntegerField()
    # С кем хочет играть: пусто — своя параллель; иначе старшая параллель (например, «8»)
    target_class = models.CharField(max_length=20, blank=True, default='')
    joined_at = models.DateTimeField(auto_now_add=True)


class Duel(models.Model):
    """Дуэль двух учеников: 3 случайные задачи, первое 10/10 на задаче — очко, до 2 очков."""
    STATUS_CHOICES = [('ACTIVE', 'Идёт'), ('FINISHED', 'Завершена')]
    player1 = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='duels_as_p1')
    player2 = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='duels_as_p2')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE')
    p1_points = models.PositiveSmallIntegerField(default=0)
    p2_points = models.PositiveSmallIntegerField(default=0)
    winner = models.ForeignKey(Student, null=True, blank=True, on_delete=models.SET_NULL, related_name='duels_won')
    end_reason = models.CharField(max_length=20, blank=True)   # score / all_closed / resign / inactive
    p1_rating_before = models.IntegerField(default=800)
    p2_rating_before = models.IntegerField(default=800)
    p1_rating_change = models.IntegerField(default=0)
    p2_rating_change = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    last_activity = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def players(self):
        return [self.player1, self.player2]

    def has_player(self, student):
        return student.id in (self.player1_id, self.player2_id)

    def opponent_of(self, student):
        return self.player2 if student.id == self.player1_id else self.player1

    def points_of(self, student):
        return self.p1_points if student.id == self.player1_id else self.p2_points

    def rating_change_of(self, student):
        return self.p1_rating_change if student.id == self.player1_id else self.p2_rating_change


class DuelTask(models.Model):
    duel = models.ForeignKey(Duel, on_delete=models.CASCADE, related_name='duel_tasks')
    task = models.ForeignKey(Task, on_delete=models.CASCADE)
    order = models.PositiveSmallIntegerField(default=0)
    winner = models.ForeignKey(Student, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    solved_at = models.DateTimeField(null=True, blank=True)
    opened_at = models.DateTimeField(null=True, blank=True)    # когда задача стала текущей
    closed_at = models.DateTimeField(null=True, blank=True)    # когда закрылась (очко, попытки или время)
    timed_out = models.BooleanField(default=False)             # закрыта по истечении времени
    gave_up = models.JSONField(default=list, blank=True)       # id игроков, нажавших «Не знаю как решить»

    class Meta:
        ordering = ['order']


class DuelAttempt(models.Model):
    duel_task = models.ForeignKey(DuelTask, on_delete=models.CASCADE, related_name='attempts')
    player = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='+')
    code = models.TextField(blank=True)
    score = models.IntegerField(default=0)
    tests_passed = models.IntegerField(default=0)
    tests_total = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class CoinTransaction(models.Model):
    """Движение монет ученика: начисление (+) или покупка (−). Баланс — сумма amount.
    key уникален для ученика — одно и то же начисление не может прийти дважды
    (например, 'task:15', 'day:2026-10-23', 'm:50', 'exam:7', 'buy:banner:gold')."""
    KIND_CHOICES = [('task', 'Задача 10/10'), ('day', 'Первая задача дня'), ('milestone', 'Каждые 50 задач'),
                    ('exam', 'СОР/СОЧ на 10'), ('award', 'Награда четверти'), ('gift', 'Подарок дня'), ('game', 'Игра'), ('scratch', 'Scratch-тренажёр'), ('office', 'Офис выходного дня'), ('login', 'Вход на сайт'), ('streak', 'Огонёк (дни подряд)'), ('five', 'Каждые 5 задач за день'), ('grant', 'От учителя'), ('aihint', 'ИИ-подсказка'), ('workshop', 'Мастерская игр'), ('case', 'Кейс'), ('buy', 'Покупка')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='coin_transactions')
    key = models.CharField(max_length=60)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    amount = models.IntegerField()
    note = models.CharField(max_length=200, blank=True)
    at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'key'], name='unique_student_coin_key')]
        ordering = ['-at', '-id']
        verbose_name = "Монеты"
        verbose_name_plural = "Монеты"

    def __str__(self):
        return f'{self.student}: {self.amount:+d} ({self.key})'


class QuarterFreeze(models.Model):
    """Отметка: итоги четверти зафиксированы (один раз)."""
    year = models.CharField(max_length=9)
    quarter = models.PositiveSmallIntegerField()
    frozen_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['year', 'quarter'], name='unique_quarter_freeze')]


class HallEntry(models.Model):
    """Строка «Зала славы»: место ученика (топ-10) или класса в параллели за четверть."""
    KIND_CHOICES = [('student', 'Ученик'), ('class', 'Класс')]
    year = models.CharField(max_length=9)
    quarter = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    grade = models.CharField(max_length=10)
    place = models.PositiveSmallIntegerField()
    student = models.ForeignKey(Student, null=True, blank=True, on_delete=models.SET_NULL, related_name='hall_entries')
    name = models.CharField(max_length=150)
    school_class = models.CharField(max_length=10, blank=True)
    score = models.IntegerField(default=0)
    solved = models.IntegerField(default=0)

    class Meta:
        ordering = ['year', 'quarter', 'kind', 'grade', 'place']
        verbose_name = "Зал славы"
        verbose_name_plural = "Зал славы"



class QuarterExclusion(models.Model):
    """Ученик убран из рейтинга четверти (например, за списывание): не показывается в лидерборде
    этой четверти, не попадает в Зал славы и не получает наград. Задачи и монеты у него остаются."""
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='quarter_exclusions')
    year = models.CharField(max_length=9)
    quarter = models.PositiveSmallIntegerField()
    reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey('Teacher', null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'year', 'quarter'], name='unique_quarter_exclusion')]
        verbose_name = "Убран из рейтинга четверти"
        verbose_name_plural = "Убраны из рейтинга четверти"


class StudentNotice(models.Model):
    """Сообщение ученику от учителя/системы (например, убран из рейтинга). Показывается сверху на
    любой странице, пока ученик не нажмёт «Понятно»."""
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='notices')
    text = models.TextField(verbose_name="Текст (рус.)")
    text_kk = models.TextField(blank=True, verbose_name="Текст (қаз.)")
    created_at = models.DateTimeField(auto_now_add=True)
    seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']
        verbose_name = "Уведомление ученику"
        verbose_name_plural = "Уведомления ученикам"


# Любое изменение отправок/попыток/баллов класса сбрасывает кэш рейтинга четверти (contest/quarters.py)
from django.db.models.signals import post_delete, post_save  # noqa: E402


def _invalidate_quarter_cache(sender, **kwargs):
    from .quarters import invalidate
    invalidate()


for _model in (Submission, Attempt, ClassBonus, QuarterExclusion):
    post_save.connect(_invalidate_quarter_cache, sender=_model, dispatch_uid=f'qcache-save-{_model.__name__}')
    post_delete.connect(_invalidate_quarter_cache, sender=_model, dispatch_uid=f'qcache-del-{_model.__name__}')


class CodeGame(models.Model):
    """Игра «Бомба» на задачах «Что выведет код?». Учитель выбирает темы и учеников; mode всегда bomb (Escape Room убран)."""
    MODE_CHOICES = [('escape', 'Escape Room'), ('bomb', 'Бомба')]
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='code_games', verbose_name='Учитель')
    title = models.CharField(max_length=120, verbose_name='Название')
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='bomb', verbose_name='Режим')
    topics = models.CharField(max_length=100, default='@io,@cond', verbose_name='Темы')
    questions = models.PositiveSmallIntegerField(default=4, verbose_name='Модулей')
    time_limit = models.PositiveIntegerField(default=300, verbose_name='Время, секунд')
    coins = models.PositiveSmallIntegerField(default=2, verbose_name='Монет за победу (вход стоит 1)')
    is_active = models.BooleanField(default=True, verbose_name='Открыта')
    students = models.ManyToManyField(Student, blank=True, related_name='code_games', verbose_name='Ученики (старый выбор)')
    classes = models.CharField(max_length=300, blank=True, default='', verbose_name='Классы')   # ',7A,7B,' — игра открыта целым классам
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Игра «Что выведет код?»'
        verbose_name_plural = 'Игры «Что выведет код?»'

    def __str__(self):
        return self.title

    def topic_list(self):
        return [t for t in (self.topics or '').split(',') if t]

    def class_list(self):
        return [c for c in (self.classes or '').split(',') if c]

    def set_classes(self, names):
        names = sorted({c for c in names if c})
        self.classes = (',' + ','.join(names) + ',') if names else ''

    @classmethod
    def open_for(cls, student):
        """Открытые игры, доступные ученику: его классу (или лично — так было раньше)."""
        from django.db.models import Q
        q = Q(students=student) | Q(classes__contains=',*,')          # '*' — открыта всем ученикам
        if student.school_class:
            q |= Q(classes__contains=',' + student.school_class + ',')
        return cls.objects.filter(is_active=True).filter(q).distinct()

    def for_all(self):
        return '*' in self.class_list()


class CodeGameRun(models.Model):
    """Одно прохождение игры учеником. questions — сгенерированные вопросы с ответами (в браузер ответы не уходят)."""
    STATUS_CHOICES = [('playing', 'Играет'), ('won', 'Победа'), ('lost', 'Проигрыш')]
    game = models.ForeignKey(CodeGame, on_delete=models.CASCADE, related_name='runs')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='code_game_runs')
    questions = models.JSONField(default=list)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='playing')
    progress = models.PositiveSmallIntegerField(default=0)
    mistakes = models.PositiveSmallIntegerField(default=0)
    penalty = models.PositiveIntegerField(default=0)
    coins = models.PositiveSmallIntegerField(default=0)
    stake = models.PositiveSmallIntegerField(default=1)       # ставка ученика; победа = ставка × 2
    # Браузер (ключ сессии), где игра началась в полноэкранном режиме: ответы принимаются только из него
    client = models.CharField(max_length=64, blank=True, default='')
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-started_at']

    def duration(self):
        if not self.finished_at:
            return None
        return int((self.finished_at - self.started_at).total_seconds()) + self.penalty


class IslandGame(models.Model):
    """Игра «Битва за остров»: класс на общей карте захватывает клетки, решая задачи.
    Учитель создаёт игру, ученики входят в лобби, учитель делит на команды и запускает."""
    MODE_CHOICES = [('teams', 'Команды'), ('solo', 'Сам за себя')]
    VARIANT_CHOICES = [('island', 'Упрощённая: «Битва за остров»'), ('empire', 'Сложная: «Империя»')]
    STATUS_CHOICES = [('lobby', 'Сбор игроков'), ('running', 'Идёт'), ('finished', 'Завершена')]
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='island_games', verbose_name='Учитель')
    # island — квадратные клетки (как раньше); empire — шестиугольники, ханы, города, союзы (contest/empire.py)
    variant = models.CharField(max_length=10, choices=VARIANT_CHOICES, default='island', verbose_name='Вариант')
    # «Империя»: {'teams': {'0': {'name': 'kazakh', 'khan': id, 'changes': 0, 'capital': [x, y], 'built': True}},
    #             'rel': {'0-1': {'s': 'ally'|'enemy', 'truce': iso}}, 'offers': [[from, to], ...], 'names': {'0': 'kazakh'}}
    empire = models.JSONField(default=dict, blank=True)
    title = models.CharField(max_length=120, verbose_name='Название')
    classes = models.CharField(max_length=300, blank=True, default='', verbose_name='Классы')      # ',7A,7B,'
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='teams', verbose_name='Режим')
    teams_count = models.PositiveSmallIntegerField(default=4, verbose_name='Команд')
    minutes = models.PositiveSmallIntegerField(default=40, verbose_name='Минут')
    topics = models.CharField(max_length=100, default='@io,@cond', verbose_name='Темы «что выведет код»')
    tags = models.ManyToManyField(Tag, blank=True, related_name='island_games', verbose_name='Темы задач на код')
    levels = models.CharField(max_length=3, default='ABC', verbose_name='Уровни задач на код')   # 'A', 'AB', 'ABC' …
    tasks_only = models.BooleanField(default=False, verbose_name='Только задачи на код (без вопросов)')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='lobby')
    # Карта: {'w': 26, 'h': 19, 'rows': ['~~..', ...]}; символы: ~ вода, . трава, f лес, F крепость
    map = models.JSONField(default=dict, blank=True)
    version = models.PositiveIntegerField(default=0)            # растёт при каждом изменении карты/игроков
    scores = models.JSONField(default=dict, blank=True)         # {'0': 12, '1': 7} — очки команд
    started_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Игра «Битва за остров»'
        verbose_name_plural = 'Игры «Битва за остров»'

    def __str__(self):
        return self.title

    def class_list(self):
        return [c for c in (self.classes or '').split(',') if c]

    def set_classes(self, names):
        names = sorted({c for c in names if c})
        self.classes = (',' + ','.join(names) + ',') if names else ''

    def topic_list(self):
        return [t for t in (self.topics or '').split(',') if t]

    @classmethod
    def open_for(cls, student):
        """Игры, которые ученик видит: открыты его классу и ещё не завершены (или он в них играл)."""
        if not student.school_class:
            return cls.objects.none()
        return cls.objects.filter(classes__contains=',' + student.school_class + ',').exclude(status='finished')


class IslandPlayer(models.Model):
    game = models.ForeignKey(IslandGame, on_delete=models.CASCADE, related_name='players')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='island_players')
    team = models.SmallIntegerField(default=-1)                 # номер команды; -1 — ещё не распределён
    x = models.SmallIntegerField(default=0)
    y = models.SmallIntegerField(default=0)
    captured = models.PositiveIntegerField(default=0)           # сколько клеток захватил сам
    points = models.PositiveIntegerField(default=0)             # сколько очков принёс
    exits = models.PositiveSmallIntegerField(default=0)         # выходов из полного экрана
    exit_log = models.JSONField(default=list, blank=True)
    kicked = models.BooleanField(default=False)                 # выбит за выходы
    client = models.CharField(max_length=64, blank=True, default='')   # браузер, где игра вошла в полный экран
    cooldown_until = models.DateTimeField(null=True, blank=True)
    # Текущая задача: {'x','y','kind':'output'|'code','answer'|'task', 'points'} — ответ в браузер не уходит
    challenge = models.JSONField(default=dict, blank=True)
    used_tasks = models.JSONField(default=list, blank=True)     # задачи на код, которые уже выпадали
    coins = models.PositiveSmallIntegerField(default=0)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['game', 'student'], name='unique_island_player')]
        ordering = ['joined_at']


class IslandCell(models.Model):
    """Захваченная клетка. Незахваченных клеток в базе нет."""
    game = models.ForeignKey(IslandGame, on_delete=models.CASCADE, related_name='cells')
    x = models.SmallIntegerField()
    y = models.SmallIntegerField()
    team = models.SmallIntegerField()
    by = models.ForeignKey(IslandPlayer, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    ver = models.PositiveIntegerField(default=0)                # версия игры, на которой клетка изменилась

    class Meta:
        constraints = [models.UniqueConstraint(fields=['game', 'x', 'y'], name='unique_island_cell')]
        indexes = [models.Index(fields=['game', 'ver'])]


class CustomAvatar(models.Model):
    """«Свой аватар»: фото ученика, уже обрезанное до круга 256×256 (webp). Хранится в базе — на Render файлы не живут."""
    student = models.OneToOneField(Student, on_delete=models.CASCADE, related_name='custom_avatar')
    data = models.BinaryField()
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Свой аватар: {self.student}'


class ShopItem(models.Model):
    """Правки магазина от админа. Для аватаров/баннеров из кода — переопределение цены, названий и «скрыт»;
    для аватаров, добавленных админом (key 'x<id>'), — ещё и сама картинка (круг 256×256, webp)."""
    KINDS = [('avatar', 'Аватар'), ('banner', 'Баннер')]
    kind = models.CharField(max_length=10, choices=KINDS)
    key = models.CharField(max_length=40)
    price = models.PositiveIntegerField(null=True, blank=True)
    hidden = models.BooleanField(default=False)
    ru = models.CharField(max_length=60, blank=True)
    kk = models.CharField(max_length=60, blank=True)
    image = models.BinaryField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['kind', 'key'], name='unique_shop_item')]

    def __str__(self):
        return f'{self.kind}:{self.key}'


class ScratchProgress(models.Model):
    """Scratch-тренажёр (1–4 классы): лучший результат ученика на уровне (ключ уровня из contest/scratch_levels.py)."""
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='scratch_progress')
    level = models.CharField(max_length=10)
    stars = models.PositiveSmallIntegerField(default=0)            # 0 — ещё не прошёл
    blocks = models.PositiveSmallIntegerField(default=0)           # блоков в лучшем решении
    attempts = models.PositiveIntegerField(default=0)
    program = models.JSONField(default=list, blank=True)           # лучшее решение — чтобы открыть уровень снова
    solved_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'level'], name='unique_scratch_progress')]

    def __str__(self):
        return f'{self.student} · {self.level} · {self.stars}★'


class NewsPost(models.Model):
    """Новость: информатика, олимпиады, достижения учеников. Пишут учителя, читают все, можно лайкать и комментировать."""
    title = models.CharField(max_length=200, verbose_name='Заголовок')
    body = models.TextField(verbose_name='Текст')
    title_kk = models.CharField(max_length=200, blank=True, default='', verbose_name='Заголовок (қаз.)')
    body_kk = models.TextField(blank=True, default='', verbose_name='Текст (қаз.)')
    image = models.BinaryField(null=True, blank=True)            # webp, до 1280 px по ширине
    image_ver = models.PositiveIntegerField(default=0)
    author = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='news_posts', verbose_name='Автор')
    pinned = models.BooleanField(default=False, verbose_name='Закрепить сверху')
    comments_open = models.BooleanField(default=True, verbose_name='Комментарии открыты')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-pinned', '-created_at']
        verbose_name = 'Новость'
        verbose_name_plural = 'Новости'

    def __str__(self):
        return self.title

    def localize(self, lang):
        """Заголовок/текст на языке сайта: казахский, если он заполнен, иначе русский (и наоборот)."""
        kk = lang == 'kk'
        self.show_title = (self.title_kk if kk else self.title) or self.title or self.title_kk
        self.show_body = (self.body_kk if kk else self.body) or self.body or self.body_kk
        return self


class NewsLike(models.Model):
    post = models.ForeignKey(NewsPost, on_delete=models.CASCADE, related_name='likes')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='news_likes')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['post', 'user'], name='unique_news_like')]


class NewsComment(models.Model):
    post = models.ForeignKey(NewsPost, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='news_comments')
    text = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        verbose_name = 'Комментарий к новости'
        verbose_name_plural = 'Комментарии к новостям'



class WorkshopGame(models.Model):
    """«Мастерская игр»: обучающая игра, которую сделал ученик (один HTML-файл). Публикует администратор."""
    STATUS_CHOICES = [('draft', 'Черновик'), ('pending', 'На проверке'), ('revision', 'На доработке'),
                      ('published', 'Опубликована'), ('rejected', 'Отклонена')]
    author = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='workshop_games')
    title = models.CharField(max_length=80)
    description = models.TextField(max_length=600)
    how_to_play = models.TextField(max_length=1500, blank=True, default='')
    subject = models.CharField(max_length=40)
    grade = models.CharField(max_length=20, blank=True, default='')
    KIND_CHOICES = [('html', 'HTML-файл'), ('zip', 'ZIP-архив'), ('scratch', 'Scratch-файл .sb3'),
                     ('scratchurl', 'Ссылка на Scratch'), ('python', 'Python'), ('link', 'Ссылка на игру')]
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='html')
    html = models.TextField(blank=True, default='')       # HTML-код игры или код Python
    url = models.CharField(max_length=400, blank=True, default='')        # ссылка Scratch / внешняя игра
    blob = models.BinaryField(null=True, blank=True, editable=False)      # .sb3 или .zip
    blob_name = models.CharField(max_length=120, blank=True, default='')
    blob_ver = models.PositiveIntegerField(default=0)
    upd_blob = models.BinaryField(null=True, blank=True, editable=False)  # новый файл в обновлении (ждёт проверки)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft', db_index=True)
    review_comment = models.TextField(blank=True, default='')
    checks = models.CharField(max_length=60, blank=True, default='')        # отмеченные критерии при проверке
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    # обновление опубликованной игры: новая версия ждёт проверки, а игроки пока играют в текущую
    upd = models.JSONField(null=True, blank=True)        # {title, description, how_to_play, subject, grade, html}
    upd_status = models.CharField(max_length=10, blank=True, default='')   # '' | draft | pending | revision | rejected
    upd_comment = models.TextField(blank=True, default='')
    upd_at = models.DateTimeField(null=True, blank=True)
    members = models.ManyToManyField(Student, blank=True, related_name='workshop_team')   # участники команды

    class Meta:
        ordering = ['-published_at', '-updated_at']
        verbose_name = 'Игра мастерской'
        verbose_name_plural = 'Мастерская игр'

    def __str__(self):
        return self.title


class Startup(models.Model):
    """«Стартап-движение»: проект команды учеников 8–11 классов. Публикует учитель класса автора (или админ)."""
    STAGE_CHOICES = [('idea', '💡 Идея'), ('prototype', '🛠 Прототип'), ('mvp', '🚀 MVP'), ('launched', '🌍 Запущен')]
    STATUS_CHOICES = WorkshopGame.STATUS_CHOICES
    author = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='startups')
    members = models.ManyToManyField(Student, blank=True, related_name='startup_team')
    title = models.CharField(max_length=100)
    description = models.TextField(max_length=2000)          # что делает проект, для кого, какую проблему решает
    stage = models.CharField(max_length=10, choices=STAGE_CHOICES, default='idea')
    project_url = models.URLField(max_length=400, blank=True, default='')
    presentation_url = models.URLField(max_length=400, blank=True, default='')
    pdf = models.BinaryField(null=True, blank=True, editable=False)      # презентация PDF, до 15 МБ
    pdf_name = models.CharField(max_length=120, blank=True, default='')
    pdf_ver = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft', db_index=True)
    review_comment = models.TextField(blank=True, default='')
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-published_at', '-updated_at']
        verbose_name = 'Стартап'
        verbose_name_plural = 'Стартапы'

    def __str__(self):
        return self.title


class WorkshopLike(models.Model):
    game = models.ForeignKey(WorkshopGame, on_delete=models.CASCADE, related_name='likes')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='workshop_likes')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['game', 'student'], name='unique_workshop_like')]


class WorkshopPlay(models.Model):
    """Ученик сыграл в игру (один раз на пару — за это автор получает монету)."""
    game = models.ForeignKey(WorkshopGame, on_delete=models.CASCADE, related_name='plays')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='workshop_plays')
    at = models.DateTimeField(auto_now_add=True)
    stars = models.PositiveSmallIntegerField(null=True, blank=True)        # оценка 0–5 (необязательна)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['game', 'student'], name='unique_workshop_play')]



class McpToken(models.Model):
    """Секретный адрес MCP-сервера учителя (коннектор Claude): /mcp/<key>/."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='mcp_token')
    key = models.CharField(max_length=64, unique=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)


class StartupVote(models.Model):
    """Оценка стартапа учеником (1–5 звёзд), одна на ученика; команда свой стартап не оценивает."""
    startup = models.ForeignKey(Startup, on_delete=models.CASCADE, related_name='votes')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='startup_votes')
    stars = models.PositiveSmallIntegerField()
    at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['startup', 'student'], name='unique_startup_vote')]


class LootCase(models.Model):
    """Кейс-награда за челлендж: один на ученика; при открытии выпадает случайный приз (contest/cases.py)."""
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='cases')
    key = models.CharField(max_length=20)                       # челлендж: 'kz35'
    earned_at = models.DateTimeField(auto_now_add=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    rarity = models.CharField(max_length=10, blank=True, default='')      # common|rare|epic|legend|jackpot
    prize_kind = models.CharField(max_length=10, blank=True, default='')  # coins|banner|avatar|pick
    prize_key = models.CharField(max_length=30, blank=True, default='')
    amount = models.PositiveIntegerField(default=0)            # монеты (в т.ч. замена уже имеющегося приза)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'key'], name='unique_case_per_challenge')]


class GameGenWork(models.Model):
    """Game Generator: код ученика. key: 'урок:шаг', 'game:раздел-номер' (готовая игра), 'my:…' (своя игра)."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='gamegen_works', verbose_name="Кто")
    key = models.CharField(max_length=60, verbose_name="Что")
    title = models.CharField(max_length=80, blank=True, default='', verbose_name="Название")
    code = models.TextField(blank=True, default='', verbose_name="Код")
    attempts = models.PositiveIntegerField(default=0, verbose_name="Проверок")
    checked = models.CharField(max_length=20, blank=True, default='', verbose_name="Отпечаток последнего проверенного кода")
    solved_at = models.DateTimeField(null=True, blank=True, verbose_name="Решено")
    updated_at = models.DateTimeField(auto_now=True, db_index=True, verbose_name="Изменено")

    class Meta:
        verbose_name = "Работа в Game Generator"
        verbose_name_plural = "Работы в Game Generator"
        constraints = [models.UniqueConstraint(fields=['user', 'key'], name='gamegen_user_key')]

    def __str__(self):
        return f'{self.user_id} {self.key}'


class Follow(models.Model):
    """Подписка ученика на другого ученика (contest/people_views.py). seen — видел ли тот нового подписчика."""
    follower = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='follows')
    target = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='followers')
    at = models.DateTimeField(auto_now_add=True)
    seen = models.BooleanField(default=False)

    class Meta:
        ordering = ['-at']
        verbose_name = 'Подписка'
        verbose_name_plural = 'Подписки'
        constraints = [models.UniqueConstraint(fields=['follower', 'target'], name='unique_follow')]


class VideoLesson(models.Model):
    """Видеоурок темы курса (contest/video_views.py). bundled — файл лежит в static/video/, иначе загружен учителем в VIDEO_DIR."""
    title = models.CharField(max_length=200, verbose_name="Название")
    filename = models.CharField(max_length=120, unique=True)
    bundled = models.BooleanField(default=False)
    duration = models.PositiveIntegerField(default=0, verbose_name="Длина, секунд")
    chapters = models.JSONField(default=list, blank=True)      # [{'t': секунда, 'title': '…', 'task': id или None}]
    topics = models.ManyToManyField(Topic, blank=True, related_name='videos', verbose_name="Темы курсов")
    owner = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='video_lessons')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name = "Видеоурок"
        verbose_name_plural = "Видеоуроки"

    def __str__(self):
        return self.title

    @property
    def url(self):
        from django.templatetags.static import static
        from django.urls import reverse
        return static(f'video/{self.filename}') if self.bundled else reverse('video_file', args=[self.id])

    @property
    def poster(self):
        from django.templatetags.static import static
        return static(f'video/{self.filename[:-4]}.jpg') if self.bundled else ''

    @property
    def length(self):
        return f'{self.duration // 60}:{self.duration % 60:02d}' if self.duration else ''


class VideoApiKey(models.Model):
    """Ключ учителя для API видеоуроков (/api/videos/). Хранится только отпечаток."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='video_api_key')
    digest = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now=True)
