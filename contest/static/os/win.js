/* Окна рабочего стола (компьютер): раздел открывается окном поверх главной. Окно можно закрыть, свернуть, развернуть,
   перетащить, растянуть, прижать к краю. Внутри окна — обычная страница сайта (в рамке, класс in-win).
   На телефоне и планшете разделы открываются как обычные страницы. */
(function () {
    var H = document.documentElement, big = matchMedia('(min-width:992px)');
    if (H.classList.contains('in-win') || H.classList.contains('in-frame') || !H.classList.contains('has-dock')) return;
    var home = H.classList.contains('os-home'), KEY = 'os-win', uid = H.dataset.uid || '', kk = H.lang === 'kk', host = location.origin;
    var T = kk ? {close: 'Жабу', min: 'Жию', max: 'Толық экран', back: 'Артқа', re: 'Жаңарту', ask: 'Енгізген деректер сақталмаған. Терезені жабу керек пе?', wait: 'Ашылып жатыр'}
        : {close: 'Закрыть', min: 'Свернуть', max: 'Развернуть', back: 'Назад', re: 'Обновить', ask: 'Введённое не сохранено. Закрыть окно?', wait: 'Открываем'};
    // Эти страницы занимают весь экран: работа СОР/СОЧ, игры, вход, рекап
    var FULL = /^\/(login|register|logout|lang|room|office|recap|admin)(\/|$)|^\/exams\/\d+\/(retake\/\d+\/)?run\/|^\/games\/(island|run)\/\d+|^\/duels\/\d+|^\/scratch\/[^/]+\/|^\/teacher\/games\/island\/\d+\/control/;
    function path(u) { return new URL(u, host).pathname; }
    function keyOf(p) {                              // какому разделу принадлежит адрес
        if (/^\/task\//.test(p)) return '/tasks/all/';
        var best = '';
        document.querySelectorAll('.os-dock a[href], a.app[href]').forEach(function (a) { var k = path(a.href); if (k !== '/' && p.indexOf(k) === 0 && k.length > best.length) best = k; });
        return best || p;
    }
    function load() { try { var s = JSON.parse(sessionStorage.getItem(KEY) || 'null'); return s && s.uid === uid ? s : {uid: uid, w: []}; } catch (e) { return {uid: uid, w: []}; } }
    function store(s) { try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch (e) {} }

    // Клик по значку, нижней панели, календарю, монетам, меню профиля → окно
    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('a[href]');
        if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || !big.matches) return;
        if (a.target && a.target !== '_self' || a.hasAttribute('download') || a.origin !== host || !a.closest('.os-top,.os-dock,.hm,.site-promo')) return;
        var p = a.pathname;
        if (p === '/logout/') { sessionStorage.removeItem(KEY); return; }
        if (FULL.test(p)) return;
        if (p === '/') { if (home && !a.search) { e.preventDefault(); showDesk(); } return; }
        e.preventDefault();
        if (home) { open(a.href, !!a.closest('.os-dock')); return; }
        var s = load(); s.open = a.href; store(s); location.href = '/';
    });
    if (!home) return;

    var box = document.createElement('div'); box.className = 'wins'; document.body.appendChild(box);
    var dock = document.querySelector('.os-dock'), hot = document.createElement('button');
    hot.type = 'button'; hot.className = 'os-hot'; hot.setAttribute('aria-label', kk ? 'Панельді көрсету' : 'Показать панель'); document.body.appendChild(hot);
    var MAX = 2, ask = null, wins = [], z = 1, ghost = document.createElement('div'); ghost.className = 'w-ghost'; ghost.hidden = true; box.appendChild(ghost);
    function top0() { return document.querySelector('.os-top').offsetHeight; }
    function vis() { return wins.filter(function (w) { return !w.min; }); }
    function front() { return vis().sort(function (a, b) { return b.z - a.z; })[0]; }
    function save() {
        store({uid: uid, w: wins.slice().sort(function (a, b) { return a.z - b.z; }).map(function (w) { return {u: w.url, k: w.key, r: w.r, max: w.max, min: w.min, t: w.title, i: w.icon, a: w.a, b: w.b}; })});
    }
    function paint() {
        var f = front();
        wins.forEach(function (w) { w.el.classList.toggle('back', w !== f); });
        // точки на панели; для раздела, которого нет на панели, — временный значок
        dock.querySelectorAll('a.tmp').forEach(function (a) { a.remove(); });
        dock.querySelectorAll('a').forEach(function (a) { a.classList.remove('cur', 'run'); });
        wins.forEach(function (w) {
            var a = [].filter.call(dock.querySelectorAll('a'), function (x) { return path(x.href) === w.key && !x.classList.contains('m'); })[0];
            if (!a) {
                a = document.createElement('a'); a.className = 'd tmp'; a.href = w.key;
                var t = tile(w), s = document.createElement('span'); s.className = 't'; s.textContent = w.title; a.append(t, s); dock.appendChild(a);
            }
            a.classList.add(w === f ? 'cur' : 'run');
        });
        autoHide(); save();
    }
    function autoHide() {
        dock.classList.remove('peek');
        var d = innerHeight - dock.offsetHeight - 16, over = vis().some(function (w) { return w.max || w.el.offsetTop + w.el.offsetHeight > d; });
        dock.classList.toggle('off', over); hot.hidden = !over;
    }
    hot.addEventListener('pointerenter', function () { dock.classList.add('peek'); });
    hot.addEventListener('click', function () { dock.classList.add('peek'); });
    dock.addEventListener('pointerleave', function () { dock.classList.remove('peek'); });
    function tile(w) {
        var t = document.createElement('span'), i = document.createElement('i'); t.className = 'os-tile';
        t.style.setProperty('--a', w.a || '#7d8bb8'); t.style.setProperty('--b', w.b || '#3c4877'); i.className = 'bi bi-' + (w.icon || 'window'); t.appendChild(i); return t;
    }
    function known(w) {                             // значок и имя раздела берём с рабочего стола, пока страница не загрузилась
        var a = [].filter.call(document.querySelectorAll('a.app, .os-dock a.d'), function (x) { return path(x.href) === w.key; })[0];
        if (!a) return;
        var t = a.querySelector('.os-tile');
        w.a = t.style.getPropertyValue('--a'); w.b = t.style.getPropertyValue('--b');
        w.icon = (t.querySelector('i.bi').className.match(/bi-([\w-]+)/) || [])[1];
        w.title = w.title || (a.querySelector('.t') || a).textContent.trim();
    }
    function place(w) {
        var r = w.r, W = innerWidth, t = top0(), Hh = innerHeight;
        w.el.classList.toggle('max', !!w.max);
        if (w.max) { w.el.style.cssText = 'left:0;top:' + t + 'px;width:100%;height:' + (Hh - t) + 'px;z-index:' + w.z; return; }
        r.w = Math.max(420, Math.min(r.w, W)); r.h = Math.max(300, Math.min(r.h, Hh - t));
        r.x = Math.max(120 - r.w, Math.min(r.x, W - 120)); r.y = Math.max(t, Math.min(r.y, Hh - 60));
        w.el.style.cssText = 'left:' + r.x + 'px;top:' + r.y + 'px;width:' + r.w + 'px;height:' + r.h + 'px;z-index:' + w.z;
    }
    function focus(w) { if (w.min) { w.min = false; w.el.hidden = false; } if (!w.loaded) go(w, w.url); w.z = ++z; place(w); paint(); }
    function go(w, u) { w.loaded = true; w.el.classList.add('load'); w.fr.src = u; w.url = path(u) + new URL(u, host).search; }
    function mini(w) { w.min = true; w.el.hidden = true; paint(); }
    function close(w) {
        if (w.dirty && !confirm(T.ask)) return;
        wins.splice(wins.indexOf(w), 1); w.el.classList.add('bye'); w.fr.remove(); setTimeout(function () { w.el.remove(); }, 160); paint();
    }
    function toggleMax(w) { w.max = !w.max; w.el.classList.add('anim'); focus(w); setTimeout(function () { w.el.classList.remove('anim'); }, 260); }
    function showDesk() { var v = vis(); if (v.length) v.forEach(function (w) { w.min = true; w.el.hidden = true; }); paint(); }

    function open(u, dockClick) {
        var p = path(u), k = keyOf(p), w = wins.filter(function (x) { return x.key === k; })[0];
        if (w) {
            if (dockClick && w === front()) { mini(w); return; }
            if (w.min && vis().length >= MAX) { choose(u, k); return; }
            if (p !== k && path(w.url) !== p) go(w, u);
            focus(w); return;
        }
        if (vis().length >= MAX) { choose(u, k); return; }
        if (wins.length >= 8) { var old = wins.filter(function (x) { return x.min && !x.dirty; }).sort(function (a, b) { return a.z - b.z; })[0]; if (old) close(old); }   // свёрнутые не копятся без конца
        var t = top0(), off = (wins.length % 5) * 28, tall = innerHeight - t >= 780, ww = Math.min(1720, innerWidth - 72), hh = innerHeight - t - 14 - (tall ? 100 : 12) - (tall ? 0 : Math.min(off, 60));
        w = make({u: u, k: k, r: {x: Math.max(12, Math.round((innerWidth - ww) / 2) - 40) + off, y: t + 14 + (tall ? off / 2 : Math.min(off, 60)), w: ww, h: hh}});
        focus(w);
    }
    // На экране уже MAX окон: новое откроется, когда ученик свернёт или закроет одно из них (свёрнутые не считаются)
    function unask() { if (ask) { ask.remove(); ask = null; } }
    function choose(u, k) {
        unask(); var n = {key: k}; known(n);
        ask = document.createElement('div'); ask.className = 'w-ask';
        var b = document.createElement('div'), h = document.createElement('b'), t = document.createElement('p'), no = document.createElement('button');
        b.setAttribute('role', 'dialog'); b.setAttribute('aria-modal', 'true'); h.textContent = kk ? MAX + ' терезе ашық тұр' : 'Уже открыто ' + MAX + ' окна';
        t.textContent = n.title ? (kk ? '«' + n.title + '» ашу үшін біреуін жиып қой немесе жап:' : 'Чтобы открыть «' + n.title + '», сверни или закрой одно из них:') : (kk ? 'Жаңасын ашу үшін біреуін жиып қой немесе жап:' : 'Чтобы открыть новое, сверни или закрой одно из них:');
        b.append(h, t);
        vis().sort(function (x, y) { return x.z - y.z; }).forEach(function (w) {
            var x = document.createElement('div'), s = document.createElement('span'); x.className = 'w-pick'; s.textContent = w.title; x.append(tile(w), s);
            [[T.min, mini, 'mi'], [T.close, close, 'cl']].forEach(function (q) {
                var c = document.createElement('button'); c.type = 'button'; c.className = q[2]; c.textContent = q[0]; c.setAttribute('aria-label', q[0] + ': ' + w.title);
                c.onclick = function () { unask(); q[1](w); if (vis().length < MAX) open(u); }; x.appendChild(c);
            });
            b.appendChild(x);
        });
        no.type = 'button'; no.className = 'w-no'; no.textContent = kk ? 'Ашпау' : 'Не открывать'; no.onclick = unask; b.appendChild(no);
        ask.appendChild(b); ask.addEventListener('click', function (e) { if (e.target === ask) unask(); });
        document.body.appendChild(ask); b.querySelector('.w-pick button').focus();
    }
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') unask(); });
    function btn(c, ic, label, fn) {
        var b = document.createElement('button'); b.type = 'button'; b.className = c; b.title = label; b.setAttribute('aria-label', label);
        b.innerHTML = '<i class="bi bi-' + ic + '"></i>'; b.addEventListener('click', fn); return b;
    }
    function make(o) {
        var w = {key: o.k, url: path(o.u) + new URL(o.u, host).search, r: o.r, max: o.max, min: o.min, title: o.t || '', icon: o.i, a: o.a, b: o.b, hist: [], z: ++z};
        known(w);
        var el = w.el = document.createElement('section'); el.className = 'os-win load'; el.hidden = !!w.min; el.setAttribute('aria-label', w.title);
        var bar = document.createElement('div'); bar.className = 'w-bar';
        w.back = btn('w-b', 'chevron-left', T.back, function () { if (w.hist.length > 1) { w.hist.pop(); w.going = true; go(w, w.hist[w.hist.length - 1]); } }); w.back.disabled = true;
        w.head = document.createElement('div'); w.head.className = 'w-t';
        bar.append(btn('w-l c', 'x-lg', T.close, function () { close(w); }), btn('w-l m', 'dash-lg', T.min, function () { mini(w); }), btn('w-l z', 'arrows-angle-expand', T.max, function () { toggleMax(w); }),
            w.back, w.head, btn('w-b', 'arrow-clockwise', T.re, function () { try { w.fr.contentWindow.location.reload(); w.el.classList.add('load'); } catch (e) {} }));
        w.fr = document.createElement('iframe'); w.fr.name = 'oswin-' + Date.now() + '-' + z; w.fr.title = w.title; w.fr.allow = 'fullscreen; clipboard-write; autoplay; encrypted-media';
        var body = document.createElement('div'); body.className = 'w-body'; body.innerHTML = '<div class="w-wait"><span class="spinner-border"></span>' + T.wait + '</div>'; body.appendChild(w.fr);
        el.append(bar, body);
        ['r', 'b', 'l', 'rb', 'lb'].forEach(function (d) { var h = document.createElement('i'); h.className = 'w-h ' + d; h.addEventListener('pointerdown', function (e) { size(w, d, e); }); el.appendChild(h); });
        bar.addEventListener('pointerdown', function (e) { if (!e.target.closest('button')) move(w, e); });
        bar.addEventListener('dblclick', function (e) { if (!e.target.closest('button')) toggleMax(w); });
        el.addEventListener('pointerdown', function () { if (front() !== w) focus(w); });
        w.fr.addEventListener('load', function () { onload(w); });
        head(w); box.appendChild(el); wins.push(w); place(w); return w;
    }
    function head(w) { w.head.textContent = ''; var s = document.createElement('span'); s.textContent = w.title; w.head.append(tile(w), s); w.el.setAttribute('aria-label', w.title); w.fr.title = w.title; }

    // «Мой прогресс» и «Продолжить» на рабочем столе — заново с сервера, без перезагрузки окон
    function fresh() {
        fetch('/', {credentials: 'same-origin'}).then(function (r) { return r.ok ? r.text() : ''; }).then(function (t) {
            var d = new DOMParser().parseFromString(t, 'text/html');
            if (!d.documentElement.classList.contains('os-home') || (d.documentElement.dataset.uid || '') !== uid) return;
            ['a.pg', 'a.go'].forEach(function (q) { var a = document.querySelector('.hm ' + q), b = d.querySelector('.hm ' + q); if (a && b) { a.innerHTML = b.innerHTML; a.setAttribute('href', b.getAttribute('href')); } });
        }).catch(function () {});
    }

    function onload(w) {
        var d, L;
        try { d = w.fr.contentDocument; L = w.fr.contentWindow.location; if (!d || L.href === 'about:blank') return; } catch (e) { w.el.classList.remove('load'); return; }
        var h = d.documentElement;
        if (FULL.test(L.pathname)) { if (L.pathname === '/login/') sessionStorage.removeItem(KEY); location.href = L.href; return; }                 // работа, игра или вход — на весь экран
        if (h.classList.contains('os-home')) { if ((h.dataset.uid || '') !== uid) location.reload(); else { w.dirty = false; close(w); } return; }
        if (w.shown && w.url === L.pathname + L.search && /^\/task\//.test(L.pathname)) fresh();        // задачу отправили: прогресс на главной уже другой
        w.shown = true;
        w.el.classList.remove('load'); w.dirty = false; w.url = L.pathname + L.search;
        if (w.going) { w.going = false; if (w.hist.length) w.hist[w.hist.length - 1] = w.url; } else if (w.hist[w.hist.length - 1] !== w.url) w.hist.push(w.url);
        w.back.disabled = w.hist.length < 2;
        w.title = (d.title || '').replace(/\s*[-—]\s*Pifagor Contest\s*$/, '') || w.title;
        if (h.dataset.icon) { w.icon = h.dataset.icon; w.a = h.dataset.c1; w.b = h.dataset.c2; }
        head(w); sync(d); paint();
        d.addEventListener('pointerdown', function () { if (front() !== w) focus(w); }, true);
        d.addEventListener('input', function (e) { var f = e.target.closest && e.target.closest('form'); if (f && /post/i.test(f.method) && f.id !== 'task-form' && !e.target.closest('.CodeMirror')) w.dirty = true; }, true);
        d.addEventListener('submit', function () { w.dirty = false; });
        d.addEventListener('click', function (e) {                                     // чужие сайты в рамке не открываются — новая вкладка
            var a = e.target.closest && e.target.closest('a[href]');
            if (a && /^http/.test(a.protocol) && a.origin !== host) { a.target = '_blank'; a.rel = 'noopener'; }
            else if (a && a.origin === host && (!a.target || a.target === '_top') && FULL.test(a.pathname)) { a.target = '_top'; if (a.pathname === '/logout/') sessionStorage.removeItem(KEY); }
        }, true);
        var tick = 0;                                                                 // активность в окне не даёт сработать автовыходу
        ['mousemove', 'keydown', 'scroll', 'touchstart'].forEach(function (n) { d.addEventListener(n, function () { var t = Date.now(); if (t - tick > 20000) { tick = t; document.dispatchEvent(new Event('mousemove')); } }, {passive: true, capture: true}); });
        var c = d.querySelector('.os-top .coin-num'); if (c) new MutationObserver(function () { sync(d); }).observe(c, {childList: true, characterData: true, subtree: true});
    }
    function sync(d) {                              // монеты, огонёк, аватар и обои на рабочем столе — как в только что открытой странице
        ['.os-top .coin-num', '.os-top .fire-chip', '.os-me'].forEach(function (q) { var a = document.querySelector(q), b = d.querySelector(q); if (a && b && a.innerHTML !== b.innerHTML) { a.innerHTML = b.innerHTML; if (q === '.os-top .fire-chip') a.className = b.className; } });
        var m = document.querySelector('.os-menu .os-hd'), v = d.querySelector('.os-menu .os-hd'); if (m && v && m.outerHTML !== v.outerHTML) m.replaceWith(document.importNode(v, true));   // баннер в меню
        var ch = document.querySelector('button.cheer');                               // и под приветствием
        if (ch && v) {
            var bc = (v.className.match(/(^| )(b-[\w-]+|fx-[\w-]+)(?= |$)/g) || []).join('');
            ch.className = 'cheer' + (bc ? ' bnr nb ' + bc.trim() : ''); ch.style.cssText = v.style.cssText;
        }
        var n = (d.documentElement.className.match(/(^| )(w\d+)( |$)/) || [])[2];
        if (n && !H.classList.contains(n)) { H.className = H.className.replace(/(^| )w\d+( |$)/, '$1' + n + '$2'); H.classList.toggle('w-dark', d.documentElement.classList.contains('w-dark')); }
    }
    new MutationObserver(function () { wins.forEach(function (w) { try { w.fr.contentDocument.documentElement.setAttribute('data-bs-theme', H.getAttribute('data-bs-theme')); } catch (e) {} }); }).observe(H, {attributes: true, attributeFilter: ['data-bs-theme']});

    function drag(e, on, end) {
        if (e.button) return; e.preventDefault(); document.body.classList.add('w-drag');
        var t = e.target; try { t.setPointerCapture(e.pointerId); } catch (x) {}
        function mv(v) { on(v); }
        function up(v) { t.removeEventListener('pointermove', mv); t.removeEventListener('pointerup', up); t.removeEventListener('pointercancel', up); document.body.classList.remove('w-drag'); end(v); paint(); }
        t.addEventListener('pointermove', mv); t.addEventListener('pointerup', up); t.addEventListener('pointercancel', up);
    }
    function snapAt(v) { var t = top0(); return v.clientY <= t + 3 ? 'max' : v.clientX <= 3 ? 'l' : v.clientX >= innerWidth - 4 ? 'r' : ''; }
    function half(s) { var t = top0(), W = innerWidth / 2; return {x: s === 'r' ? W : 0, y: t, w: W, h: innerHeight - t}; }
    function move(w, e) {
        focus(w); var sx = e.clientX, sy = e.clientY, r = w.r, x = r.x, y = r.y, moved = false;
        drag(e, function (v) {
            if (!moved && Math.abs(v.clientX - sx) + Math.abs(v.clientY - sy) < 5) return;
            if (!moved && w.max) { w.max = false; x = sx - r.w * (sx / innerWidth); y = top0(); }
            moved = true; r.x = x + v.clientX - sx; r.y = y + v.clientY - sy; place(w);
            var s = snapAt(v); ghost.hidden = !s;
            if (s) { var g = s === 'max' ? {x: 0, y: top0(), w: innerWidth, h: innerHeight - top0()} : half(s); ghost.style.cssText = 'left:' + (g.x + 6) + 'px;top:' + (g.y + 6) + 'px;width:' + (g.w - 12) + 'px;height:' + (g.h - 12) + 'px;z-index:' + (w.z - 1); }
        }, function (v) {
            ghost.hidden = true; if (!moved) return;
            var s = snapAt(v); if (s === 'max') { r.x = x; r.y = y + 14; w.max = true; } else if (s) w.r = half(s); place(w);
        });
    }
    function size(w, d, e) {
        focus(w); var sx = e.clientX, sy = e.clientY, r = w.r, o = {x: r.x, w: r.w, h: r.h};
        drag(e, function (v) {
            var dx = v.clientX - sx, dy = v.clientY - sy;
            if (d.indexOf('r') >= 0) r.w = o.w + dx;
            if (d.indexOf('l') >= 0) { r.w = Math.max(420, o.w - dx); r.x = o.x + o.w - r.w; }
            if (d.indexOf('b') >= 0) r.h = o.h + dy;
            place(w);
        }, function () {});
    }
    addEventListener('resize', function () { wins.forEach(place); autoHide(); });
    big.addEventListener('change', function () { box.hidden = !big.matches; }); box.hidden = !big.matches;
    // После обновления страницы окна возвращаются на место
    var s = load();
    if (big.matches) { var n = s.w.filter(function (o) { return !o.min; }).length; s.w.forEach(function (o) { try { if (!o.min && n-- > MAX) o.min = true; var w = make(o); if (!w.min) go(w, w.url); } catch (e) {} }); if (s.open) open(s.open); }
    paint();
})();
