/*
 * Цвета и координаты в редакторе, как в VS Code:
 *  - рядом с (255, 220, 0) стоит цветной квадратик, клик открывает палитру;
 *  - рядом с (400, 300) стоит метка: клик — и точку можно указать на экране игры;
 *  - курсор на координатах — точка, круг или прямоугольник видны поверх игры.
 */
(function () {
  "use strict";
  const canvas = document.getElementById("canvas");
  const screenBox = document.getElementById("screen");
  if (!canvas || !screenBox) return;
  const E = window.ggEditor;

  // ------------------------------------------------------ слой поверх игры
  const layer = document.createElement("canvas");
  layer.className = "xy-layer";
  screenBox.appendChild(layer);
  const g = layer.getContext("2d");
  // сетка с координатами включена сразу; если ученик её выключил — запоминаем
  let grid = true, shape = null, picking = null, drag = null;

  // где внутри <canvas> на самом деле картинка (object-fit: contain) и её масштаб
  function area() {
    const r = canvas.getBoundingClientRect(), b = screenBox.getBoundingClientRect();
    const bw = canvas.clientLeft || 0, w = r.width - bw * 2, h = r.height - bw * 2;
    const k = Math.min(w / canvas.width, h / canvas.height) || 1;
    return {
      k, left: r.left + bw + (w - canvas.width * k) / 2, top: r.top + bw + (h - canvas.height * k) / 2,
      bx: b.left + screenBox.clientLeft, by: b.top + screenBox.clientTop,
    };
  }
  function toGame(e) {
    const a = area();
    return [Math.round((e.clientX - a.left) / a.k), Math.round((e.clientY - a.top) / a.k)];
  }
  const inside = (p) => p[0] >= 0 && p[1] >= 0 && p[0] <= canvas.width && p[1] <= canvas.height;

  function paint() {
    const a = area(), dpr = window.devicePixelRatio || 1;
    const w = canvas.width * a.k, h = canvas.height * a.k;
    Object.assign(layer.style, { left: a.left - a.bx + "px", top: a.top - a.by + "px", });
    layer.style.setProperty("--w", w + "px");
    layer.style.setProperty("--h", h + "px");
    layer.width = w * dpr; layer.height = h * dpr;
    layer.classList.toggle("picking", !!picking);
    g.setTransform(a.k * dpr, 0, 0, a.k * dpr, 0, 0);
    const px = 1 / a.k;
    if (grid || picking) {
      g.strokeStyle = "rgba(255,255,255,.35)"; g.lineWidth = px;
      g.fillStyle = "#fff"; g.font = 12 * px + "px sans-serif"; g.textBaseline = "top";
      g.shadowColor = "#000"; g.shadowBlur = 3 * dpr;
      for (let x = 0; x < canvas.width; x += 100) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, canvas.height); g.stroke(); g.fillText(x, x + 3 * px, 3 * px); }
      for (let y = 100; y < canvas.height; y += 100) { g.beginPath(); g.moveTo(0, y); g.lineTo(canvas.width, y); g.stroke(); g.fillText(y, 3 * px, y + 3 * px); }
      g.shadowBlur = 0;
    }
    const s = drag || shape;
    if (!s) return;
    const [x, y, w2, h2] = s.n;
    const both = (f) => {   // светлая линия с тёмным краем видна на любом фоне
      g.strokeStyle = "#1b1f2b"; g.lineWidth = 5 * px; f(); g.strokeStyle = "#ffe14d"; g.lineWidth = 2 * px; f();
    };
    if (s.kind === "rect") both(() => g.strokeRect(x, y, w2, h2));
    else {
      if (s.radius) both(() => { g.beginPath(); g.arc(x, y, s.radius, 0, 7); g.stroke(); });
      both(() => { g.beginPath(); g.moveTo(x - 12 * px, y); g.lineTo(x + 12 * px, y); g.moveTo(x, y - 12 * px); g.lineTo(x, y + 12 * px); g.stroke(); });
    }
  }
  new ResizeObserver(paint).observe(canvas);
  window.addEventListener("scroll", paint, { passive: true });
  // set_mode меняет размер холста во время игры
  new MutationObserver(paint).observe(canvas, { attributes: true, attributeFilter: ["width", "height"] });

  const read = document.getElementById("xy-read");
  const showXY = (e) => { const p = toGame(e); read.textContent = inside(p) ? "x " + p[0] + "  y " + p[1] : ""; };
  canvas.addEventListener("mousemove", showXY);
  canvas.addEventListener("mouseleave", () => (read.textContent = ""));
  const gridBtn = document.getElementById("btn-grid");
  function setGrid(on) {
    grid = on;
    gridBtn.setAttribute("aria-pressed", String(grid));
    gridBtn.classList.toggle("on", grid);
    paint();
  }
  gridBtn.addEventListener("click", () => {
    setGrid(!grid);
    try { localStorage.setItem("gg-grid", grid ? "1" : "0"); } catch (e) { /* хранилище закрыто */ }
  });
  let saved = null;
  try { saved = localStorage.getItem("gg-grid"); } catch (e) { /* хранилище закрыто */ }
  const lesson = JSON.parse(document.getElementById("gg-data").textContent).mode === "task";   // в готовых играх сетка мешает играть
  setGrid(lesson ? saved !== "0" : saved === "1");
  if (!E) return;   // запасной редактор без CodeMirror: остаются сетка и x/y

  const { cm, t } = E;
  const Pos = window.CodeMirror.Pos;

  // -------------------------------------------------------- ищем в коде
  const N = "\\s*(-?\\d+)\\s*";
  const RE_COLOR = new RegExp("(?<![\\w.\\])])\\(\\s*(\\d{1,3})\\s*,\\s*(\\d{1,3})\\s*,\\s*(\\d{1,3})\\s*\\)", "g");
  const RE_HEX = /(["'])(#[0-9a-fA-F]{6})\1/g;
  const RE_PAIR = new RegExp("(?<![\\w.\\])])\\(" + N + "," + N + "\\)", "g");
  const RE_RECT = new RegExp("(?:(?<=\\bRect)|(?<![\\w.\\])]))\\(" + N + "," + N + "," + N + "," + N + "\\)", "g");

  function scan() {
    const found = [];
    cm.eachLine((h) => {
      const line = cm.getLineNumber(h), s = h.text;
      if (found.length > 300 || !/[(#]/.test(s)) return;
      const code = (ch) => !/comment|string/.test(cm.getTokenTypeAt(Pos(line, ch + 1)) || "");
      let m;
      RE_COLOR.lastIndex = RE_HEX.lastIndex = RE_PAIR.lastIndex = RE_RECT.lastIndex = 0;
      while ((m = RE_COLOR.exec(s))) {
        const rgb = m.slice(1, 4).map(Number);
        if (code(m.index) && rgb.every((v) => v < 256)) found.push({ type: "color", line, from: m.index, to: m.index + m[0].length, rgb });
      }
      while ((m = RE_HEX.exec(s))) {
        if (!/comment/.test(cm.getTokenTypeAt(Pos(line, m.index + 2)) || "")) {
          found.push({ type: "color", hex: true, line, from: m.index + 1, to: m.index + 8, rgb: fromHex(m[2]) });
        }
      }
      if (/set_mode|Surface|size/i.test(s)) return;   // это размер, а не место на экране
      while ((m = RE_RECT.exec(s))) if (code(m.index)) found.push({ type: "rect", line, from: m.index, to: m.index + m[0].length, n: m.slice(1, 5).map(Number) });
      while ((m = RE_PAIR.exec(s))) {
        if (!code(m.index)) continue;
        const to = m.index + m[0].length;
        const r = /draw\.circle/.test(s) ? s.slice(to).match(/^\s*,\s*(\d+)/) : null;
        found.push({ type: "point", line, from: m.index, to, n: m.slice(1, 3).map(Number), radius: r ? Number(r[1]) : 0 });
      }
    });
    return found;
  }

  let items = [], marks = [], sig = "", timer = null;
  function refresh() {
    items = scan();
    const next = JSON.stringify(items);
    if (next === sig) return;
    sig = next;
    cm.operation(() => {
      marks.forEach((m) => m.clear());
      marks = items.map((it) => {
        const b = document.createElement("button");
        b.type = "button"; b.tabIndex = -1;
        if (it.type === "color") {
          b.className = "cm-swatch"; b.style.background = css(it.rgb); b.title = t("ide.color_pick");
          b.setAttribute("aria-label", t("ide.color_pick"));
        } else {
          b.className = "cm-pt" + (it.type === "rect" ? " cm-pt-rect" : ""); b.title = t("ide.pt_pick");
          b.setAttribute("aria-label", t("ide.pt_pick"));
          b.addEventListener("mouseenter", () => show(it));
          b.addEventListener("mouseleave", caret);
        }
        b.addEventListener("mousedown", (e) => e.preventDefault());
        b.addEventListener("click", (e) => {
          e.preventDefault(); e.stopPropagation();
          if (E.readOnly) return;
          if (it.type === "color") openPicker(it, b.getBoundingClientRect()); else startPick(it);
        });
        return cm.setBookmark(Pos(it.line, it.from), { widget: b, insertLeft: true });
      });
    });
    caret();
  }
  function show(it) {
    shape = it ? { kind: it.type, n: it.n, radius: it.radius } : null;
    paint();
  }
  function caret() {
    const c = cm.getCursor();
    show(cm.hasFocus() ? items.find((i) => i.type !== "color" && i.line === c.line && c.ch >= i.from && c.ch <= i.to) : null);
  }
  cm.on("cursorActivity", caret);
  cm.on("blur", () => { if (!picking) show(null); });
  cm.on("change", (_, ch) => {
    if (pop && ch.origin !== "*color") closePicker();
    if (picking) stopPick();
    clearTimeout(timer);
    timer = setTimeout(refresh, 120);
  });

  // ------------------------------------------- точка или рамка мышью на игре
  const tip = document.createElement("div");
  tip.className = "xy-tip"; tip.hidden = true;
  screenBox.appendChild(tip);
  function startPick(it) {
    picking = it; drag = null;
    tip.textContent = t(it.type === "rect" ? "ide.rect_tip" : "ide.pt_tip");
    tip.hidden = false;
    screenBox.scrollIntoView({ block: "nearest" });
    show(it);
  }
  function stopPick() { picking = drag = null; tip.hidden = true; caret(); }
  const clamp = (p) => [Math.max(0, Math.min(canvas.width, p[0])), Math.max(0, Math.min(canvas.height, p[1]))];
  let start = null;
  layer.addEventListener("pointerdown", (e) => {
    if (!picking) return;
    e.preventDefault();
    start = clamp(toGame(e));
    layer.setPointerCapture(e.pointerId);
    drag = { kind: picking.type, n: picking.type === "rect" ? [start[0], start[1], 0, 0] : start, radius: picking.radius };
    paint();
  });
  layer.addEventListener("pointermove", (e) => {
    showXY(e);
    if (!picking) return;
    const p = clamp(toGame(e));
    if (!start) { if (picking.type === "point") { drag = { kind: "point", n: p, radius: picking.radius }; paint(); } return; }
    drag.n = picking.type === "rect"
      ? [Math.min(p[0], start[0]), Math.min(p[1], start[1]), Math.abs(p[0] - start[0]), Math.abs(p[1] - start[1])] : p;
    paint();
  });
  layer.addEventListener("pointerup", () => {
    if (!picking || !start) return;
    const it = picking;
    let n = drag.n;
    start = null;
    if (it.type === "rect" && n[2] < 3 && n[3] < 3) n = [n[0], n[1], it.n[2], it.n[3]];   // просто клик — двигаем
    const text = "(" + n.join(", ") + ")";
    stopPick();
    cm.replaceRange(text, Pos(it.line, it.from), Pos(it.line, it.to), "+pick");
    cm.setCursor(Pos(it.line, it.from + 1));
    cm.focus();
    refresh();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (picking) { start = null; stopPick(); }
    if (pop) { closePicker(); cm.focus(); }
  });

  // ------------------------------------------------------------- палитра
  const css = (c) => "rgb(" + c.join(",") + ")";
  function fromHex(h) { return [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)); }
  const toHex = (c) => "#" + c.map((v) => v.toString(16).padStart(2, "0")).join("");
  function hsv2rgb(h, s, v) {
    const f = (n) => { const k = (n + h / 60) % 6; return Math.round(255 * v * (1 - s * Math.max(0, Math.min(k, 4 - k, 1)))); };
    return [f(5), f(3), f(1)];
  }
  function rgb2hsv([r, g2, b]) {
    r /= 255; g2 /= 255; b /= 255;
    const mx = Math.max(r, g2, b), d = mx - Math.min(r, g2, b);
    let h = 0;
    if (d) h = mx === r ? ((g2 - b) / d) % 6 : mx === g2 ? (b - r) / d + 2 : (r - g2) / d + 4;
    return [(h * 60 + 360) % 360, mx ? d / mx : 0, mx];
  }
  const PRESET = [[255, 0, 0], [255, 140, 0], [255, 220, 0], [0, 200, 80], [0, 175, 202], [60, 120, 255], [155, 92, 240], [255, 95, 174],
    [255, 255, 255], [190, 195, 205], [110, 115, 130], [0, 0, 0], [139, 90, 43], [135, 206, 235], [20, 24, 80], [255, 220, 181]];
  let pop = null;
  function closePicker() { if (pop) { pop.el.remove(); pop = null; } }
  function openPicker(it, box) {
    closePicker();
    const el = document.createElement("div");
    el.className = "cp"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", t("ide.color_pick"));
    el.innerHTML = '<div class="cp-sv" tabindex="0"><i></i></div><input class="cp-hue" type="range" min="0" max="359" aria-label="Hue">' +
      '<div class="cp-row"><span class="cp-now"></span>' + ["R", "G", "B"].map((c) => "<label>" + c + '<input type="number" min="0" max="255"></label>').join("") + "</div>" +
      '<div class="cp-pre"></div><button type="button" class="btn btn-green btn-sm"></button>';
    document.body.appendChild(el);
    const sv = el.querySelector(".cp-sv"), dot = sv.firstChild, hue = el.querySelector(".cp-hue");
    const nums = [...el.querySelectorAll('input[type="number"]')], now = el.querySelector(".cp-now");
    let [h, s, v] = rgb2hsv(it.rgb), to = it.to;
    pop = { el };
    function ui(rgb, skip) {
      sv.style.background = "linear-gradient(to top,#000,transparent),linear-gradient(to right,#fff,hsl(" + h + ",100%,50%))";
      dot.style.left = s * 100 + "%"; dot.style.top = (1 - v) * 100 + "%";
      hue.value = Math.round(h); now.style.background = css(rgb);
      nums.forEach((n, i) => { if (n !== skip) n.value = rgb[i]; });
    }
    function write(rgb, skip) {
      const text = it.hex ? toHex(rgb) : "(" + rgb.join(", ") + ")";
      cm.replaceRange(text, Pos(it.line, it.from), Pos(it.line, to), "*color");
      to = it.from + text.length;
      ui(rgb, skip);
    }
    const move = (e) => {
      const r = sv.getBoundingClientRect();
      s = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
      v = 1 - Math.max(0, Math.min(1, (e.clientY - r.top) / r.height));
      write(hsv2rgb(h, s, v));
    };
    sv.addEventListener("pointerdown", (e) => { sv.setPointerCapture(e.pointerId); move(e); sv.onpointermove = move; });
    sv.addEventListener("pointerup", () => (sv.onpointermove = null));
    sv.addEventListener("keydown", (e) => {
      const d = { ArrowLeft: [-.02, 0], ArrowRight: [.02, 0], ArrowUp: [0, .02], ArrowDown: [0, -.02] }[e.key];
      if (!d) return;
      e.preventDefault();
      s = Math.max(0, Math.min(1, s + d[0])); v = Math.max(0, Math.min(1, v + d[1]));
      write(hsv2rgb(h, s, v));
    });
    hue.addEventListener("input", () => { h = Number(hue.value); write(hsv2rgb(h, s, v)); });
    nums.forEach((n) => n.addEventListener("input", () => {
      const rgb = nums.map((x) => Math.max(0, Math.min(255, Math.round(Number(x.value) || 0))));
      [h, s, v] = rgb2hsv(rgb);
      write(rgb, n);
    }));
    PRESET.forEach((c) => {
      const b = document.createElement("button");
      b.type = "button"; b.style.background = css(c); b.title = "(" + c.join(", ") + ")"; b.setAttribute("aria-label", b.title);
      b.addEventListener("click", () => { [h, s, v] = rgb2hsv(c); write(c); });
      el.querySelector(".cp-pre").appendChild(b);
    });
    const done = el.querySelector(".btn");
    done.textContent = t("ide.color_done");
    done.addEventListener("click", () => { closePicker(); cm.focus(); });
    ui(it.rgb);
    const r = el.getBoundingClientRect();
    el.style.left = Math.max(8, Math.min(box.left, innerWidth - r.width - 8)) + "px";
    el.style.top = (box.bottom + r.height + 14 > innerHeight ? Math.max(8, box.top - r.height - 8) : box.bottom + 8) + "px";
    sv.focus({ preventScroll: true });
  }
  document.addEventListener("pointerdown", (e) => { if (pop && !pop.el.contains(e.target) && !e.target.closest(".cm-swatch")) closePicker(); });
  cm.on("scroll", closePicker);

  refresh();
})();
