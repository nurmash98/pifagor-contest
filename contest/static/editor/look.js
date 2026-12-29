/* Оформление редактора кода: применяет настройки ко всем редакторам страницы, кнопка с палитрой у «Запустить», эффекты при наборе.
   Данные — <script id="ed-look"> в code_editor.html; список и цены — contest/editor_look.py; полная страница — /profile/compiler/. */
(function () {
    var tag = document.getElementById('ed-look'); if (!tag) return;
    var D; try { D = JSON.parse(tag.textContent); } catch (e) { return; }
    var H = document.documentElement, kk = H.lang === 'kk', url = tag.dataset.url, look = D.look, cms = [], min = H.classList.contains('touch') ? Math.max(16, D.min) : D.min, pop = null, timer = null, ch = null;
    var calm = window.matchMedia && matchMedia('(prefers-reduced-motion:reduce)').matches;
    var T = kk ? {btn: 'Компилятор көрінісі', size: 'Әріп өлшемі', wrap: 'Ұзын жолды тасымалдау', line: 'Ағымдағы жолды белгілеу', theme: 'Түстер', all: 'Барлық баптаулар', less: 'Кішірейту', more: 'Үлкейту'}
        : {btn: 'Вид компилятора', size: 'Размер букв', wrap: 'Переносить длинные строки', line: 'Подсвечивать строку', theme: 'Цвета', all: 'Все настройки', less: 'Меньше', more: 'Больше'};
    function paint(l) {
        H.dataset.edTheme = l.theme; H.dataset.edFont = l.font; H.dataset.edCursor = l.cursor;
        H.style.setProperty('--ed-size', (l.font === 'pixel' ? Math.round(l.size * .8) : l.size) + 'px');
        cms.forEach(function (cm) { cm.setOption('lineWrapping', l.wrap); if (CodeMirror.optionHandlers.styleActiveLine) cm.setOption('styleActiveLine', l.line); cm.refresh(); });
        if (document.fonts && l.font !== 'std') document.fonts.load('16px "' + {jet: 'Ed Jet', fira: 'Ed Fira', pixel: 'Ed Pixel'}[l.font] + '"', 'aЖ').then(function () { cms.forEach(function (cm) { cm.refresh(); }); });
    }
    function post(body) {
        return fetch(url, {method: 'POST', credentials: 'same-origin', keepalive: true, headers: {'Content-Type': 'application/json', 'X-CSRFToken': tag.dataset.csrf}, body: JSON.stringify(body)})
            .then(function (r) { if (!r.ok) throw 0; return r.json(); });
    }
    function tell() { try { if (ch) ch.postMessage(look); } catch (e) {} }
    function set(patch) {                            // бесплатное и своё: сразу видно, через полсекунды сохраняется
        look = Object.assign({}, look, patch); api.look = look; paint(look); tell();
        clearTimeout(timer); if (url) timer = setTimeout(function () { timer = null; post({look: look}).catch(function () {}); }, 500);
    }
    addEventListener('pagehide', function () { if (timer) { clearTimeout(timer); post({look: look}).catch(function () {}); } });
    if (window.BroadcastChannel) {                   // открытая рядом задача меняется вместе с настройками
        ch = new BroadcastChannel('ed-look-' + (H.dataset.uid || ''));
        ch.onmessage = function (e) { look = api.look = e.data; paint(look); };
    }
    var COL = {sparks: ['#ffb02e', '#ff6b3d', '#ffe27a'], stars: ['#ffd34d', '#7fd4ff', '#ff8ad4', '#8dffb8']};
    function burst(cm, fx) {
        var c = cm.cursorCoords(null, 'window'), n = fx === 'stars' ? 3 : 6;
        if (calm || document.querySelectorAll('.ed-p').length > 60) return;
        for (var i = 0; i < n; i++) {
            var p = document.createElement('span'), a = Math.random() * 6.28, r = 18 + Math.random() * 26;
            p.className = 'ed-p' + (fx === 'stars' ? ' st' : ''); p.style.cssText = 'left:' + c.left + 'px;top:' + (c.top + 6) + 'px;background:' + COL[fx][Math.floor(Math.random() * COL[fx].length)] + ';--x:' + (Math.cos(a) * r) + 'px;--y:' + (Math.sin(a) * r - 12) + 'px';
            document.body.appendChild(p); setTimeout(p.remove.bind(p), 720);
        }
    }
    function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
    function sizer() {
        var s = el('span', 'ed-size'), a = el('button', '', '−'), n = el('b', '', Math.max(min, look.size)), b = el('button', '', '+');
        a.type = b.type = 'button'; a.setAttribute('aria-label', T.less); b.setAttribute('aria-label', T.more);
        function go(d) { set({size: Math.min(D.max, Math.max(min, Math.max(min, look.size) + d))}); n.textContent = look.size; }
        a.onclick = function () { go(-1); }; b.onclick = function () { go(1); };
        s.append(a, n, b); return s;
    }
    function check(key) { var i = el('input'); i.type = 'checkbox'; i.checked = look[key]; i.onchange = function () { var p = {}; p[key] = i.checked; set(p); }; return i; }
    function close() { if (pop) { pop.remove(); pop = null; } }
    function open(btn) {
        if (pop) { close(); return; }
        pop = el('div', 'ed-pop'); pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', T.btn);
        var r = el('div', 'r'); r.append(el('span', '', T.size), sizer()); pop.append(r);
        ['wrap', 'line'].forEach(function (k) { var l = el('label', 'r'); l.append(el('span', '', T[k]), check(k)); pop.append(l); });
        pop.append(el('div', 'fw-semibold mt-1', T.theme));
        var box = el('div', 'ed-dots');
        D.themes.forEach(function (t) {
            var b = el('button', look.theme === t[0] ? 'on' : '', 'if'); b.type = 'button'; b.dataset.edTheme = t[0]; b.title = t[kk ? 2 : 1]; b.setAttribute('aria-label', b.title);
            b.onclick = function () { set({theme: t[0]}); box.querySelectorAll('button').forEach(function (x) { x.classList.toggle('on', x === b); }); }; box.append(b);
        });
        pop.append(box);
        if (tag.dataset.link) { var a = el('a', '', T.all); a.href = url; pop.append(a); }
        document.body.appendChild(pop);
        var q = btn.getBoundingClientRect(), h = pop.offsetHeight;
        pop.style.left = Math.max(10, Math.min(q.left, innerWidth - 300)) + 'px';
        pop.style.top = Math.max(10, q.top - h - 8 > 0 ? q.top - h - 8 : Math.min(q.bottom + 8, innerHeight - h - 10)) + 'px';
    }
    document.addEventListener('pointerdown', function (e) { if (pop && !pop.contains(e.target) && !e.target.closest('.ed-btn')) close(); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    var api = window.edLook = {look: look, set: set, paint: paint, post: post, sizer: sizer, check: check, burst: burst, back: function () { paint(look); },
        took: function (l) { look = api.look = l; paint(l); tell(); },
        add: function (cm, box) {
            cms.push(cm); cm.setOption('lineWrapping', look.wrap); if (CodeMirror.optionHandlers.styleActiveLine) cm.setOption('styleActiveLine', look.line);
            cm.on('inputRead', function (c, e) { var fx = api.fx || look.fx; if (e.origin === '+input' && fx !== 'none' && !tag.dataset.quiet) burst(c, fx); });
            var row = box && url && box.querySelector('.d-flex'); if (!row) return;
            var b = el('button', 'ed-btn'); b.type = 'button'; b.title = T.btn; b.setAttribute('aria-label', T.btn); b.innerHTML = '<svg width="17" height="17" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 1a7 7 0 1 0 0 14c1.1 0 1.6-.8 1.6-1.6 0-1-.8-1.300-.8-2.100 0-.7.6-1.200 1.300-1.200H12A3 3 0 0 0 15 7c0-3.300-3.100-6-7-6ZM4 8.500a1.200 1.200 0 1 1 0-2.400 1.200 1.200 0 0 1 0 2.400Zm2.300-3.200a1.200 1.200 0 1 1 0-2.400 1.200 1.200 0 0 1 0 2.400Zm3.800 0a1.200 1.200 0 1 1 0-2.400 1.200 1.200 0 0 1 0 2.400Zm2.200 3a1.200 1.200 0 1 1 0-2.400 1.200 1.200 0 0 1 0 2.400Z"/></svg>';
            b.onclick = function () { open(b); }; row.insertBefore(b, row.querySelector('.run-st'));
        }};
    paint(look);
})();
