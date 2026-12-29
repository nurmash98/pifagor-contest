/* Новый дизайн: нижняя панель, клавиатура телефона, главный экран (календарь, слова поддержки, подарок). */
(function () {
    var H = document.documentElement;
    // Нижняя панель прячется при прокрутке вниз и возвращается при прокрутке вверх (на главной стоит всегда)
    var dock = document.querySelector('.os-dock'), last = window.scrollY;
    if (dock && !H.classList.contains('os-home')) {
        window.addEventListener('scroll', function () {
            var y = window.scrollY, end = y + innerHeight > document.body.scrollHeight - 60;
            if (Math.abs(y - last) < 12 && !end) return;
            dock.classList.toggle('off', y > last && y > 80 && !end); last = y;
        }, {passive: true});
    }
    if (window.visualViewport) {
        visualViewport.addEventListener('resize', function () { H.classList.toggle('kbd', innerHeight - visualViewport.height > 140); });
    }
    document.querySelectorAll('[data-theme-click]').forEach(function (b) {
        b.addEventListener('click', function (e) { e.stopPropagation(); document.querySelector('.os-top [data-theme-toggle]').click(); });
    });
    var el = document.getElementById('home-data');
    if (!el) return;
    var D = JSON.parse(el.textContent), kk = D.lang === 'kk', $ = function (s) { return document.querySelector(s); };
    // Слова поддержки
    var ch = $('.cheer');
    if (ch && D.cheers.length) {
        var span = ch.querySelector('span'), n = -1;
        var next = function () { var i; do { i = Math.random() * D.cheers.length | 0; } while (i === n && D.cheers.length > 1); n = i; var t = D.cheers[i]; span.textContent = t.charAt(0).toLowerCase() + t.slice(1); };
        next(); ch.addEventListener('click', next);
    }
    // Календарь
    var M = kk ? ['қаңтар', 'ақпан', 'наурыз', 'сәуір', 'мамыр', 'маусым', 'шілде', 'тамыз', 'қыркүйек', 'қазан', 'қараша', 'желтоқсан']
        : ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь'];
    var G = kk ? M : ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
    var W = kk ? ['Жексенбі', 'Дүйсенбі', 'Сейсенбі', 'Сәрсенбі', 'Бейсенбі', 'Жұма', 'Сенбі'] : ['Воскресенье', 'Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота'];
    var day = function (s) { var p = s.split('-'); return new Date(+p[0], p[1] - 1, +p[2]); };
    var iso = function (d) { return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); };
    var T = day(D.today), mon = new Date(T.getFullYear(), T.getMonth(), 1), small = matchMedia('(max-width:991.98px)');
    $('.wd').textContent = W[T.getDay()]; $('.td').textContent = T.getDate() + ' ' + G[T.getMonth()];
    var SC = D.school || [], CL = {q: '#1459ba', v: '#0a8f4a', h: '#d0293f', t: '#d0293f'}, wide = false, pick = '';
    var week = function () { return small.matches && !wide; };
    function when(e) {                                              // «28 декабря», «1–2 января», «до 10 января»
        var a = day(e.d), b = day(e.b || e.d), f = function (d) { return d.getDate() + ' ' + G[d.getMonth()]; };
        if (e.d === (e.b || e.d)) return e.time && e.d === D.today ? e.time : f(a);
        if (e.d < D.today && e.b >= D.today) return kk ? f(b) + ' дейін' : 'до ' + f(b);
        return a.getMonth() === b.getMonth() ? a.getDate() + '–' + f(b) : f(a) + ' – ' + f(b);
    }
    function list() {
        var L = $('.ev'), from = iso(mon), to = iso(new Date(mon.getFullYear(), mon.getMonth() + 1, 0)), rows;
        var hit = function (x, y) { return function (e) { return e.d <= y && (e.b || e.d) >= x; }; };
        if (pick) rows = D.events.filter(hit(pick, pick)).concat(SC.filter(hit(pick, pick)));
        else if (!week() && D.today.slice(0, 7) !== from.slice(0, 7)) rows = D.events.filter(hit(from, to)).concat(SC.filter(hit(from, to)));
        else rows = D.events.filter(function (e) { return e.d >= D.today; }).slice(0, small.matches ? 1 : 2)
            .concat(SC.filter(function (e) { return e.b >= D.today && e.k !== 't'; }).slice(0, small.matches ? 1 : 2));
        rows.sort(function (x, y) { return x.d < y.d ? -1 : x.d > y.d ? 1 : 0; });
        L.textContent = '';
        rows.forEach(function (e) {
            var a = document.createElement(e.u ? 'a' : 'div'), i = document.createElement('i'), s = document.createElement('span'), t = document.createElement('small');
            if (e.u) a.href = e.u; i.style.background = e.c || CL[e.k]; s.textContent = e.t; t.textContent = when(e); a.append(i, s, t); L.appendChild(a);
        });
    }
    function draw() {
        var from = week() ? T : mon, off = (from.getDay() + 6) % 7;
        var days = week() ? 7 : Math.ceil((off + new Date(mon.getFullYear(), mon.getMonth() + 1, 0).getDate()) / 7) * 7;
        var box = $('.days'); box.textContent = ''; $('.mname').textContent = M[mon.getMonth()] + (mon.getFullYear() !== T.getFullYear() ? ' ' + mon.getFullYear() : '');
        for (var i = 0; i < days; i++) (function (d) {
            var k = iso(d), li = document.createElement('li');
            var ev = D.events.filter(function (e) { return e.d === k; }), sc = SC.filter(function (e) { return e.d <= k && e.b >= k; });
            var x = document.createElement(ev.length ? 'a' : sc.length ? 'button' : 'span');
            if (ev.length) { x.href = ev[0].u; x.style.setProperty('--e', ev[0].c); }
            else if (sc.length) { x.type = 'button'; x.setAttribute('aria-pressed', pick === k); x.onclick = function () { pick = pick === k ? '' : k; draw(); var n = document.querySelector('.days .pick button'); if (n) n.focus({preventScroll: true}); }; }
            x.title = ev.map(function (e) { return e.t + ', ' + e.time; }).concat(sc.map(function (e) { return e.t; })).join('\n');
            x.textContent = d.getDate(); li.appendChild(x);
            sc.forEach(function (e) { li.classList.add('k-' + (e.k === 't' ? 'h' : e.k)); });
            if (d.getDay() % 6 === 0) li.classList.add('we');
            if (!week() && d.getMonth() !== mon.getMonth()) li.classList.add('out');
            if (k === D.today) li.classList.add('now');
            if (k === pick) li.classList.add('pick');
            if (D.fire.indexOf(k) >= 0) li.classList.add('fire');
            box.appendChild(li);
        })(new Date(from.getFullYear(), from.getMonth(), from.getDate() - off + i));
        list();
    }
    draw(); small.addEventListener('change', draw);
    document.querySelectorAll('[data-mon]').forEach(function (b) { b.addEventListener('click', function () { mon = new Date(mon.getFullYear(), mon.getMonth() + (+b.dataset.mon), 1); pick = ''; draw(); }); });
    var cm = $('.cal-m');                                            // телефон: неделя ↔ весь месяц
    if (cm) cm.addEventListener('click', function () {
        wide = !wide; pick = ''; mon = new Date(T.getFullYear(), T.getMonth(), 1); $('.cal').classList.toggle('wide', wide);
        cm.setAttribute('aria-expanded', wide); cm.querySelector('span').textContent = wide ? (kk ? 'Тек осы апта' : 'Только неделя') : (kk ? 'Бүкіл ай' : 'Весь месяц'); draw();
    });
    // Подарок дня
    var g = $('.gift');
    if (g) g.addEventListener('click', function () {
        g.disabled = true;
        var fd = new FormData(); fd.append('csrfmiddlewaretoken', document.querySelector('#home-csrf input').value);
        fetch(g.dataset.url, {method: 'POST', body: fd, credentials: 'same-origin', headers: {'X-Requested-With': 'XMLHttpRequest'}})
            .then(function (r) { if (!r.ok) throw 0; return r.json(); })
            .then(function (r) {
                g.textContent = kk ? 'Сыйлық алынды. Келесісі ертең' : 'Подарок получен. Следующий завтра';
                if (r.ok && window.pfCoinBurst) pfCoinBurst(+g.dataset.amount, g.getBoundingClientRect(), r.balance);
            }).catch(function () { g.disabled = false; });
    });
})();
