"""Тексты результатов проверок и подсказок к ошибкам на русском и казахском."""

MESSAGES = {
    "ru": {
        "ok": "Выполнено",
        "syntax_error": "Синтаксическая ошибка в строке {line}: {msg}",
        "ast_call_missing": "В коде нет вызова {name}",
        "ast_call_count": "{name} вызывается {found} раз(а), нужно не меньше {need}",
        "ast_contains_missing": "В коде нет конструкции «{node}»{name_part}",
        "ast_contains_count": "Конструкция «{node}»{name_part} встречается {found} раз(а), нужно не меньше {need}",
        "name_part": " с именем {name}",
        "no_window": "Окно игры не создано (нет pygame.display.set_mode)",
        "screen_size_wrong": "Размер окна {got}, а нужен {need}",
        "pixel_wrong": "В точке ({x}, {y}) цвет {got}, а ожидался {need}",
        "pixel_outside": "Точка ({x}, {y}) за пределами окна {size}",
        "not_yet": "Программа пока делает не то, что просит задание. Запусти её и сравни с условием",
        "nothing_drawn": "На экране пока пусто — нарисуй картинку. Цвета и места выбирай сам",
        "condition_false": "Условие не выполнилось: {expr}",
        "expr_error": "Не удалось проверить «{expr}»: {err}",
        "output_missing": "В консоли нет текста «{text}»",
        "timeout": "Игра не дошла до кадра {need} (показано кадров: {got}). Вызываешь pygame.display.flip() в цикле?",
        "ended_early": "Игра закончилась раньше кадра {need} — проверка не успела выполниться",
        "runtime_error": "Ошибка в строке {line}: {err}",
        "runtime_error_noline": "Ошибка: {err}",
        "manual": "Проверит учитель",
        "loop_too_long": "Цикл работает слишком долго без обновления экрана. Проверь условие выхода из цикла.",
        "hint_NameError": "Имя не найдено — проверь написание переменной или функции и что она создана выше.",
        "hint_IndentationError": "Проблема с отступами — внутри блоков используй 4 пробела.",
        "hint_SyntaxError": "Проверь двоеточия, скобки и кавычки.",
        "hint_TypeError": "Неподходящий тип данных — например, число складывается со строкой или функции передано не то.",
        "hint_AttributeError": "У объекта нет такого свойства или метода — проверь написание после точки.",
        "hint_ZeroDivisionError": "Деление на ноль.",
        "hint_IndexError": "Индекс за пределами списка.",
        "hint_KeyError": "В словаре нет такого ключа.",
        "hint_ValueError": "Неподходящее значение — например, int('abc').",
        "hint_FileNotFoundError": "Файл не найден — проверь имя картинки или звука (например, assets/player.png).",
        "hint_pygame_error": "Ошибка pygame — возможно, не вызван pygame.init() или окно уже закрыто.",
    },
    "kk": {
        "ok": "Орындалды",
        "syntax_error": "{line}-жолда синтаксистік қате: {msg}",
        "ast_call_missing": "Кодта {name} шақыруы жоқ",
        "ast_call_count": "{name} {found} рет шақырылады, кемінде {need} рет керек",
        "ast_contains_missing": "Кодта «{node}» құрылымы жоқ{name_part}",
        "ast_contains_count": "«{node}» құрылымы{name_part} {found} рет кездеседі, кемінде {need} рет керек",
        "name_part": " ({name} атауымен)",
        "no_window": "Ойын терезесі жасалмаған (pygame.display.set_mode жоқ)",
        "screen_size_wrong": "Терезе өлшемі {got}, ал керегі {need}",
        "pixel_wrong": "({x}, {y}) нүктесінде түс {got}, ал күтілгені {need}",
        "pixel_outside": "({x}, {y}) нүктесі {size} терезесінің сыртында",
        "not_yet": "Бағдарлама әзірге тапсырмадағыны істемейді. Оны іске қосып, шартпен салыстыр",
        "nothing_drawn": "Экран әзірге бос — сурет сал. Түстер мен орындарды өзің таңда",
        "condition_false": "Шарт орындалмады: {expr}",
        "expr_error": "«{expr}» тексеру мүмкін болмады: {err}",
        "output_missing": "Консольде «{text}» мәтіні жоқ",
        "timeout": "Ойын {need}-кадрға жетпеді (көрсетілген кадрлар: {got}). Циклде pygame.display.flip() шақырасың ба?",
        "ended_early": "Ойын {need}-кадрға дейін аяқталды — тексеру орындалып үлгермеді",
        "runtime_error": "{line}-жолда қате: {err}",
        "runtime_error_noline": "Қате: {err}",
        "manual": "Мұғалім тексереді",
        "loop_too_long": "Цикл экранды жаңартпай тым ұзақ жұмыс істеп тұр. Циклден шығу шартын тексер.",
        "hint_NameError": "Атау табылмады — айнымалы немесе функция атауының жазылуын және оның жоғарыда жасалғанын тексер.",
        "hint_IndentationError": "Шегініс қатесі — блок ішінде 4 бос орын қолдан.",
        "hint_SyntaxError": "Қос нүктелерді, жақшаларды және тырнақшаларды тексер.",
        "hint_TypeError": "Деректер түрі сәйкес емес — мысалы, сан жолмен қосылып тұр немесе функцияға басқа нәрсе берілген.",
        "hint_AttributeError": "Объектіде мұндай қасиет не әдіс жоқ — нүктеден кейінгі жазуды тексер.",
        "hint_ZeroDivisionError": "Нөлге бөлу.",
        "hint_IndexError": "Индекс тізімнің шегінен тыс.",
        "hint_KeyError": "Сөздікте мұндай кілт жоқ.",
        "hint_ValueError": "Мән сәйкес емес — мысалы, int('abc').",
        "hint_FileNotFoundError": "Файл табылмады — сурет немесе дыбыс атауын тексер (мысалы, assets/player.png).",
        "hint_pygame_error": "pygame қатесі — мүмкін, pygame.init() шақырылмаған немесе терезе жабылған.",
    },
}

NODE_NAMES = {
    "ru": {
        "while": "цикл while", "for": "цикл for", "if": "условие if", "def": "функция def",
        "class": "класс", "import": "import", "assign": "присваивание", "list": "список",
        "dict": "словарь", "return": "return", "try": "try/except", "with": "with",
        "lambda": "lambda", "fstring": "f-строка",
    },
    "kk": {
        "while": "while циклі", "for": "for циклі", "if": "if шарты", "def": "def функциясы",
        "class": "класс", "import": "import", "assign": "меншіктеу", "list": "тізім",
        "dict": "сөздік", "return": "return", "try": "try/except", "with": "with",
        "lambda": "lambda", "fstring": "f-жол",
    },
}


def msg(lang, key, **kwargs):
    table = MESSAGES.get(lang) or MESSAGES["ru"]
    text = table.get(key) or MESSAGES["ru"].get(key, key)
    try:
        return text.format(**kwargs)
    except (KeyError, IndexError):
        return text


def node_name(lang, node):
    return (NODE_NAMES.get(lang) or NODE_NAMES["ru"]).get(node, node)


def error_hint(lang, exc_name):
    key = "hint_" + exc_name
    table = MESSAGES.get(lang) or MESSAGES["ru"]
    return table.get(key, "")


# ---------------------------------------------------------------------------
# Понятные подсказки к частым ошибкам новичков (по тексту ошибки и строке кода)
# ---------------------------------------------------------------------------

SMART = {
    "ru": {
        "fill_args": "screen.fill ждёт цвет одним значением — в двойных скобках: screen.fill((135, 206, 235))",
        "rect_args": "Прямоугольник пишется одним значением в скобках: pygame.draw.rect(screen, цвет, (x, y, ширина, высота))",
        "color": "Цвет — это три числа от 0 до 255 в скобках: (255, 0, 0) — красный, (0, 0, 0) — чёрный",
        "set_mode": "Размер окна пишется в двойных скобках: pygame.display.set_mode((800, 600))",
        "no_pygame": "Python не знает, что такое pygame. Первой строкой напиши: import pygame",
        "no_screen": "Окна ещё нет. Создай его до цикла: screen = pygame.display.set_mode((800, 600))",
        "no_clock": "Часов ещё нет. Создай их до цикла: clock = pygame.time.Clock()",
        "no_name": "Python не знает имени «{name}». Проверь, нет ли опечатки, и создана ли переменная выше этой строки. Большие и маленькие буквы различаются.",
        "did_you_mean": "Возможно, ты имел в виду «{name}»?",
        "no_init": "Сначала вызови pygame.init() — сразу после import pygame",
        "after_quit": "pygame.quit() должен стоять в самом конце программы, после цикла",
        "colon": "В конце строки с while, for, if, else, def нужно двоеточие «:»",
        "indent_expected": "После строки с двоеточием «:» следующая строка должна быть сдвинута на 4 пробела вправо",
        "indent_unexpected": "Лишний отступ: эта строка сдвинута, хотя не должна. Выровняй её с соседними",
        "indent_mismatch": "Отступы не совпадают — выровняй строку по строкам этого же блока (по 4 пробела)",
        "unclosed": "Не закрыта скобка «{ch}» — посчитай открывающие и закрывающие скобки",
        "unmatched": "Лишняя закрывающая скобка «{ch}»",
        "string": "Не закрыта кавычка — строка должна начинаться и заканчиваться одинаковой кавычкой",
        "eq": "Для сравнения пиши ==, а одно = — это присваивание",
        "args_count": "Функции передано не то количество значений. Проверь скобки и запятые в этой строке",
        "str_plus": "Нельзя сложить текст и число. Превращай число в текст: str(score)",
        "not_callable": "Скобки () после имени — это вызов функции, а «{name}» не функция. Может, лишние скобки?",
        "font_init": "Перед созданием шрифта нужен pygame.init()",
    },
    "kk": {
        "fill_args": "screen.fill түсті бір мән ретінде күтеді — қос жақшада: screen.fill((135, 206, 235))",
        "rect_args": "Тіктөртбұрыш жақшадағы бір мәнмен жазылады: pygame.draw.rect(screen, түс, (x, y, ені, биіктігі))",
        "color": "Түс — жақшадағы 0-ден 255-ке дейінгі үш сан: (255, 0, 0) — қызыл, (0, 0, 0) — қара",
        "set_mode": "Терезе өлшемі қос жақшада жазылады: pygame.display.set_mode((800, 600))",
        "no_pygame": "Python pygame дегенді білмейді. Бірінші жолға жаз: import pygame",
        "no_screen": "Терезе әлі жоқ. Оны циклге дейін жаса: screen = pygame.display.set_mode((800, 600))",
        "no_clock": "Сағат әлі жоқ. Оны циклге дейін жаса: clock = pygame.time.Clock()",
        "no_name": "Python «{name}» атын білмейді. Қате жазылмағанын және айнымалы осы жолдан жоғары жасалғанын тексер. Бас және кіші әріптер әртүрлі.",
        "did_you_mean": "Мүмкін, «{name}» деп жазғың келген шығар?",
        "no_init": "Алдымен pygame.init() шақыр — import pygame-нен кейін бірден",
        "after_quit": "pygame.quit() бағдарламаның ең соңында, циклден кейін тұруы керек",
        "colon": "while, for, if, else, def жолының соңында «:» қос нүкте керек",
        "indent_expected": "«:» бар жолдан кейінгі жол оңға 4 бос орынға жылжуы керек",
        "indent_unexpected": "Артық шегініс: бұл жол жылжымауы керек. Оны көршілерімен теңесте",
        "indent_mismatch": "Шегіністер сәйкес емес — жолды осы блоктың жолдарымен теңесте (4 бос орын)",
        "unclosed": "«{ch}» жақшасы жабылмаған — ашылатын және жабылатын жақшаларды сана",
        "unmatched": "Артық жабылатын жақша «{ch}»",
        "string": "Тырнақша жабылмаған — мәтін бірдей тырнақшамен басталып, аяқталуы керек",
        "eq": "Салыстыру үшін == жаз, ал бір = — бұл меншіктеу",
        "args_count": "Функцияға мәндер саны дұрыс берілмеген. Осы жолдағы жақшалар мен үтірлерді тексер",
        "str_plus": "Мәтін мен санды қосуға болмайды. Санды мәтінге айналдыр: str(score)",
        "not_callable": "Аттан кейінгі () — функцияны шақыру, ал «{name}» функция емес. Жақша артық болуы мүмкін",
        "font_init": "Қаріп жасамас бұрын pygame.init() керек",
    },
}


def _smart(lang, key, **kw):
    table = SMART.get(lang) or SMART["ru"]
    return (table.get(key) or SMART["ru"][key]).format(**kw)


def smart_hint(lang, exc_name, message, code_line="", suggestion=None):
    """Подсказка для конкретной ситуации; пустая строка, если ничего не узнали."""
    import re  # noqa: PLC0415

    m = (message or "").lower()
    line = code_line or ""
    if "rectstyle" in m or ("invalid" in m and "rect" in m):
        if ".fill(" in line:
            return _smart(lang, "fill_args")
        return _smart(lang, "rect_args")
    if "color" in m and ("invalid" in m or "argument" in m):
        if ".fill(" in line and line.count(",") >= 2 and "((" not in line.replace(" ", ""):
            return _smart(lang, "fill_args")
        return _smart(lang, "color")
    if "set_mode" in line and ("size" in m or "argument" in m or "sequence" in m):
        return _smart(lang, "set_mode")
    if exc_name == "NameError":
        found = re.search(r"name '([^']+)' is not defined", message or "")
        name = found.group(1) if found else "?"
        if name == "pygame":
            return _smart(lang, "no_pygame")
        if name == "screen":
            return _smart(lang, "no_screen")
        if name == "clock":
            return _smart(lang, "no_clock")
        text = _smart(lang, "no_name", name=name)
        if suggestion:
            text += " " + _smart(lang, "did_you_mean", name=suggestion)
        return text
    if exc_name == "AttributeError" and suggestion:
        return _smart(lang, "did_you_mean", name=suggestion)
    if "video system not initialized" in m or "font not initialized" in m:
        return _smart(lang, "font_init" if "font" in m else "no_init")
    if "display surface quit" in m:
        return _smart(lang, "after_quit")
    if exc_name in ("SyntaxError", "IndentationError", "TabError"):
        if "expected ':'" in m:
            return _smart(lang, "colon")
        if "expected an indented block" in m:
            return _smart(lang, "indent_expected")
        if "unexpected indent" in m:
            return _smart(lang, "indent_unexpected")
        if "unindent does not match" in m or "inconsistent" in m:
            return _smart(lang, "indent_mismatch")
        found = re.search(r"'(.)' was never closed", message or "")
        if found:
            return _smart(lang, "unclosed", ch=found.group(1))
        found = re.search(r"unmatched '(.)'", message or "")
        if found:
            return _smart(lang, "unmatched", ch=found.group(1))
        if "unterminated string" in m or "eol while scanning" in m:
            return _smart(lang, "string")
        if "maybe you meant '=='" in m or ("cannot assign to" in m and re.search(r"\b(if|while)\b", line)):
            return _smart(lang, "eq")
    if exc_name == "TypeError":
        if "positional argument" in m or ("takes" in m and "given" in m):
            return _smart(lang, "args_count")
        if "can only concatenate str" in m or ("unsupported operand" in m and "str" in m):
            return _smart(lang, "str_plus")
        found = re.search(r"'(\w+)' object is not callable", message or "")
        if found:
            return _smart(lang, "not_callable", name=found.group(1))
    return ""
