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
    function draw() {
        var from = small.matches ? T : mon, off = (from.getDay() + 6) % 7;
        var days = small.matches ? 7 : Math.ceil((off + new Date(mon.getFullYear(), mon.getMonth() + 1, 0).getDate()) / 7) * 7;
        var box = $('.days'); box.textContent = ''; $('.mname').textContent = M[mon.getMonth()];
        for (var i = 0; i < days; i++) {
            var d = new Date(from.getFullYear(), from.getMonth(), from.getDate() - off + i), k = iso(d), li = document.createElement('li');
            var ev = D.events.filter(function (e) { return e.d === k; }), x = document.createElement(ev.length ? 'a' : 'span');
            if (ev.length) { x.href = ev[0].u; x.style.setProperty('--e', ev[0].c); x.title = ev.map(function (e) { return e.t + ', ' + e.time; }).join('\n'); }
            x.textContent = d.getDate(); li.appendChild(x);
            if (!small.matches && d.getMonth() !== mon.getMonth()) li.classList.add('out');
            if (k === D.today) li.classList.add('now');
            if (D.fire.indexOf(k) >= 0) li.classList.add('fire');
            box.appendChild(li);
        }
    }
    draw(); small.addEventListener('change', draw);
    document.querySelectorAll('[data-mon]').forEach(function (b) { b.addEventListener('click', function () { mon = new Date(mon.getFullYear(), mon.getMonth() + (+b.dataset.mon), 1); draw(); }); });
    var up = D.events.filter(function (e) { return e.d >= D.today; }).slice(0, small.matches ? 1 : 2), list = $('.ev');
    up.forEach(function (e) {
        var a = document.createElement('a'), i = document.createElement('i'), s = document.createElement('span'), t = document.createElement('small'), d = day(e.d);
        a.href = e.u; i.style.background = e.c; s.textContent = e.t; t.textContent = e.d === D.today ? e.time : d.getDate() + ' ' + G[d.getMonth()];
        a.append(i, s, t); list.appendChild(a);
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
