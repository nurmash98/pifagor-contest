/*
 * Game Generator — IDE в браузере.
 * Редактор (CodeMirror 5) + Python (Pyodide) + pygame-ce на <canvas id="canvas">.
 * Код ученика запускает ggruntime/harness.py (см. серверную папку ggruntime).
 */
(function () {
  "use strict";

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const D = JSON.parse(document.getElementById("gg-data").textContent);
  const S = D.strings || {};
  const $ = (id) => document.getElementById(id);
  const t = (key, vars) =>
    (S[key] || key).replace(/\{(\w+)\}/g, (m, k) => (vars && k in vars ? vars[k] : m));
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const icon = (name) =>
    '<svg class="i" aria-hidden="true" focusable="false"><use href="#i-' + name + '"></use></svg>';

  // ------------------------------------------------------------------ сеть
  function csrf() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  async function post(url, body, keepalive) {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify(body || {}),
      credentials: "same-origin",
      keepalive: !!keepalive,
    });
    let data = null;
    try { data = await resp.json(); } catch (e) { /* не JSON */ }
    return { ok: resp.ok, data: data || {} };
  }

  function updateCoins(balance) {
    if (typeof balance !== "number") return;
    document.querySelectorAll("[data-coins]").forEach((el) => {
      el.textContent = balance;
      el.closest(".coins-pill")?.classList.remove("bump");
      void el.offsetWidth;
      el.closest(".coins-pill")?.classList.add("bump");
    });
  }

  // ------------------------------------------------- быстрый ввод (как Emmet)
  // Набери сокращение (loop, fill, rect…) и нажми Tab — вставится готовый код.
  // $0 в шаблоне — где окажется курсор.
  let SNIPPETS = [];
  try { SNIPPETS = JSON.parse(($("gg-snippets") || {}).textContent || "[]"); } catch (e) { SNIPPETS = []; }
  const SNIP = Object.fromEntries(SNIPPETS.map((x) => [x.abbr, x]));

  function snippetAt(lineText, ch) {
    const m = lineText.slice(0, ch).match(/([A-Za-z_]\w*)$/);
    if (!m || !SNIP[m[1]]) return null;
    const before = lineText.slice(0, ch - m[1].length);
    if (/[.\w"']$/.test(before)) return null; // pygame.rect, "loop — не сокращения
    return { abbr: m[1], snip: SNIP[m[1]], indent: (lineText.match(/^\s*/) || [""])[0] };
  }
  function snippetText(found) {
    const text = found.snip.code.replace(/\n/g, "\n" + found.indent);
    const caret = text.indexOf("$0");
    return { text: text.replace("$0", ""), caret: caret < 0 ? text.length : caret };
  }
  function expandSnippet(ed) {
    const cur = ed.getCursor();
    const type = ed.getTokenTypeAt(cur) || "";
    if (/string|comment/.test(type)) return false;
    const found = snippetAt(ed.getLine(cur.line), cur.ch);
    if (!found) return false;
    const from = { line: cur.line, ch: cur.ch - found.abbr.length };
    const { text, caret } = snippetText(found);
    ed.operation(() => {
      ed.replaceRange(text, from, cur, "+snippet");
      ed.setCursor(ed.posFromIndex(ed.indexFromPos(from) + caret));
    });
    return true;
  }
  function expandPlain(ta) {
    const pos = ta.selectionStart;
    const lineStart = ta.value.lastIndexOf("\n", pos - 1) + 1;
    const found = snippetAt(ta.value.slice(lineStart, pos), pos - lineStart);
    if (!found) return false;
    const { text, caret } = snippetText(found);
    const from = pos - found.abbr.length;
    ta.setRangeText(text, from, pos, "start");
    ta.selectionStart = ta.selectionEnd = from + caret;
    return true;
  }

  // Подсказки при наборе: pygame, Python и слова из твоего кода.
  const WORDS = [
    "import pygame", "import random", "pygame.init()", "pygame.quit()", "pygame.display.set_mode", "pygame.display.flip()",
    "pygame.display.update()", "pygame.display.set_caption", "pygame.time.Clock()", "pygame.time.get_ticks()",
    "pygame.event.get()", "pygame.QUIT", "pygame.KEYDOWN", "pygame.KEYUP", "pygame.MOUSEBUTTONDOWN", "pygame.MOUSEBUTTONUP",
    "pygame.MOUSEMOTION", "pygame.K_LEFT", "pygame.K_RIGHT", "pygame.K_UP", "pygame.K_DOWN", "pygame.K_SPACE",
    "pygame.K_RETURN", "pygame.K_ESCAPE", "pygame.K_a", "pygame.K_d", "pygame.K_w", "pygame.K_s",
    "pygame.key.get_pressed()", "pygame.mouse.get_pos()", "pygame.mouse.get_pressed()", "pygame.draw.rect",
    "pygame.draw.circle", "pygame.draw.line", "pygame.draw.ellipse", "pygame.draw.polygon", "pygame.Rect",
    "pygame.Surface", "pygame.font.Font", "pygame.font.SysFont", "pygame.image.load", "pygame.transform.scale",
    "pygame.transform.rotate", "pygame.mixer.Sound", "screen.fill", "screen.blit", "screen.get_width()",
    "screen.get_height()", "clock.tick", "font.render", "event.type", "event.key", "event.pos", "random.randint",
    "random.choice", "colliderect", "collidepoint", "running", "print", "range", "len", "str", "int", "float",
    "abs", "min", "max", "True", "False", "None", "while", "for", "elif", "else", "return", "break", "continue",
    "global", "import", "append",
  ];
  function completions(ed) {
    const cur = ed.getCursor();
    const line = ed.getLine(cur.line);
    let start = cur.ch;
    while (start > 0 && /[\w.]/.test(line.charAt(start - 1))) start--;
    const word = line.slice(start, cur.ch);
    if (!word) return null;
    const lower = word.toLowerCase();
    const list = [];
    const seen = new Set();
    const add = (item, key) => { if (!seen.has(key)) { seen.add(key); list.push(item); } };
    if (!word.includes(".")) {
      SNIPPETS.forEach((sn) => {
        if (sn.abbr.startsWith(lower)) {
          add({
            text: sn.abbr, displayText: sn.abbr + "  ⇥  " + sn.desc, className: "hint-snip",
            hint: (e, data) => { e.replaceRange(sn.abbr, data.from, data.to); expandSnippet(e); },
          }, "snip:" + sn.abbr);
        }
      });
    }
    WORDS.forEach((w) => {
      if (!w.toLowerCase().startsWith(lower) || w === word) return;
      const f = FN[w.replace(/\(\)$/, "")];
      add(f && f.args.length ? { text: w, displayText: w + "(" + f.args.join(", ") + ")" } : w, w);
    });
    const own = ed.getValue().match(/[A-Za-z_][\w.]{2,}/g) || [];
    own.forEach((w) => { if (w.startsWith(word) && w !== word) add(w, w); });
    if (!list.length) return null;
    return { list: list.slice(0, 40), from: { line: cur.line, ch: start }, to: cur };
  }
  function showCompletions(ed, manual) {
    if (!ed.showHint || D.mode === "play") return;
    ed.showHint({ hint: completions, completeSingle: false, closeCharacters: /[\s()\[\]{};:>,=]/ });
  }

  // --------------------------------------------------------------- редактор
  // Если CodeMirror не загрузился (школьная сеть режет CDN) — работаем в обычном textarea:
  // на СОР/СОЧ ученик всё равно сможет писать код, а таймер и сдача не сломаются.
  function plainEditor(ta) {
    const handlers = [];
    ta.classList.add("code-plain");
    ta.spellcheck = false;
    ta.readOnly = D.mode === "play";
    if (D.mode !== "play") ta.placeholder = t("ide.placeholder");
    ta.addEventListener("input", () => handlers.forEach((f) => f()));
    ta.addEventListener("keydown", (e) => {
      const mod = e.ctrlKey || e.metaKey;
      if (e.key === "Tab" && !mod) {
        e.preventDefault();
        const a = ta.selectionStart;
        if (a !== ta.selectionEnd || !expandPlain(ta)) ta.setRangeText("    ", a, ta.selectionEnd, "end");
        handlers.forEach((f) => f());
      } else if (mod && e.key === "Enter") {
        e.preventDefault();
        run();
      } else if (mod && (e.key === "s" || e.key === "S")) {
        e.preventDefault();
        save(true);
      }
    });
    const lineStart = (n) => ta.value.split("\n").slice(0, n).reduce((acc, l) => acc + l.length + 1, 0);
    return {
      getValue: () => ta.value,
      setValue: (v) => { ta.value = v; },
      clearHistory() {},
      focus: () => ta.focus(),
      on: (ev, f) => { if (ev === "change") handlers.push(f); },
      addLineClass: (line) => {
        const start = lineStart(line);
        ta.setSelectionRange(start, start);
        return line;
      },
      removeLineClass() {},
      scrollIntoView() {},
      refresh() {},
    };
  }

  const cm = !window.CodeMirror ? plainEditor($("code")) : CodeMirror.fromTextArea($("code"), {
    mode: { name: "python", version: 3 },
    theme: "gg",
    lineNumbers: true,
    indentUnit: 4,
    tabSize: 4,
    indentWithTabs: false,
    matchBrackets: true,
    autoCloseBrackets: true,
    styleActiveLine: true,
    readOnly: D.mode === "play",
    placeholder: D.mode === "play" ? "" : t("ide.placeholder"),
    extraKeys: {
      Tab: (ed) => {
        if (ed.somethingSelected()) ed.indentSelection("add");
        else if (!expandSnippet(ed)) ed.replaceSelection("    ", "end");
      },
      "Ctrl-Space": (ed) => showCompletions(ed, true),
      "Shift-Tab": (ed) => ed.indentSelection("subtract"),
      "Ctrl-Enter": () => run(),
      "Cmd-Enter": () => run(),
      "Ctrl-S": () => save(true),
      "Cmd-S": () => save(true),
    },
  });
  // для ide-tools.js: палитра цветов и координаты
  if (window.CodeMirror) window.ggEditor = { cm, t, readOnly: D.mode === "play" };
  cm.setValue(D.code || "");
  cm.clearHistory();
  // Видимые отступы: каждые 4 пробела в начале строки — цветная полоска, лишние пробелы — красные.
  if (window.CodeMirror && cm.addOverlay) {
    cm.addOverlay({
      token(stream) {
        if (stream.sol() || stream.string.slice(0, stream.pos).trim() === "") {
          const rest = stream.string.slice(stream.pos);
          if (rest.startsWith("    ")) {
            const level = Math.floor(stream.pos / 4) % 3;
            stream.pos += 4;
            return "indent-guide" + (level ? " indent-guide-" + level : "");
          }
          if (/^ {1,3}\S/.test(rest) && stream.string.trim()) { stream.match(/^ +/); return "indent-bad"; }
        }
        stream.skipToEnd();
        return null;
      },
    });
  }

  if (window.CodeMirror && D.mode !== "play") {
    cm.on("inputRead", (ed, change) => {
      if (change.origin !== "+input" || ed.state.completionActive) return;
      const ch = change.text.join("");
      if (!/^[\w.]$/.test(ch)) return;
      const cur = ed.getCursor();
      if (/string|comment/.test(ed.getTokenTypeAt(cur) || "")) return;
      const before = ed.getLine(cur.line).slice(0, cur.ch).match(/[\w.]*$/)[0];
      if (before.length >= 2 || ch === ".") showCompletions(ed, false);
    });
  }
  // Шпаргалка открывается поверх всего и не обрезается краем панели.
  document.querySelectorAll("details.pop-fixed").forEach((menu) => {
    menu.addEventListener("toggle", () => {
      if (!menu.open) return;
      const list = menu.querySelector(".menu-list");
      const r = menu.querySelector("summary").getBoundingClientRect();
      const w = Math.min(menu.classList.contains("snip-menu") ? 380 : 260, window.innerWidth - 16);
      list.style.width = w + "px";
      list.style.left = Math.max(8, Math.min(menu.classList.contains("snip-menu") ? r.left : r.right - w, window.innerWidth - w - 8)) + "px";
      list.style.top = r.bottom + 8 + "px";
      list.style.maxHeight = Math.max(200, window.innerHeight - r.bottom - 24) + "px";
    });
  });
  if ($("screen-idle")) $("screen-idle").addEventListener("click", () => { if (!$("btn-run").disabled) run(); });
  document.querySelectorAll("details.tool-menu .menu-item").forEach((btn) =>
    btn.addEventListener("click", () => { btn.closest("details").open = false; }));
  document.querySelectorAll(".snip-row").forEach((btn) => {
    btn.addEventListener("click", () => {
      const menu = btn.closest("details");
      if (menu) menu.open = false;
      if (window.CodeMirror && cm.replaceSelection) {
        cm.focus();
        const cur = cm.getCursor();
        const line = cm.getLine(cur.line);
        const prefix = cur.ch > 0 && /[\w.]/.test(line.charAt(cur.ch - 1)) ? "\n" + (line.match(/^\s*/) || [""])[0] : "";
        cm.replaceSelection(prefix + btn.dataset.abbr, "end");
        expandSnippet(cm);
      } else {
        const ta = $("code");
        ta.focus();
        ta.setRangeText(btn.dataset.abbr, ta.selectionStart, ta.selectionEnd, "end");
        expandPlain(ta);
        ta.dispatchEvent(new Event("input"));
      }
    });
  });

  // -------------------------------------------------- инструкция (сайдбар)
  const guide = $("guide");
  const guideBtn = $("btn-guide");
  if (guide && guideBtn) {
    const ideGrid = $("ide-grid");
    const narrowGuide = window.matchMedia("(max-width: 1180px)");
    const seenKey = "gg-guide-seen-" + (D.stepId || D.taskId || "x");
    let pref = null;
    let seen = false;
    try { pref = localStorage.getItem("gg-guide"); seen = !!localStorage.getItem(seenKey); localStorage.setItem(seenKey, "1"); } catch (e) { /* приватный режим */ }
    const setGuide = (open, remember) => {
      ideGrid.classList.toggle("guide-closed", !open);
      const drawer = open && narrowGuide.matches;
      document.body.classList.toggle("guide-drawer", drawer);
      $("guide-backdrop").hidden = !drawer;
      guideBtn.setAttribute("aria-expanded", open ? "true" : "false");
      guideBtn.classList.toggle("on", open);
      if ($("guide-now")) $("guide-now").hidden = open;
      if (remember) { try { localStorage.setItem("gg-guide", open ? "1" : "0"); } catch (e) { /* ничего */ } }
      setTimeout(() => { if (cm.refresh) cm.refresh(); }, 230);
    };
    // Новый шаг — инструкция открыта; дальше — как ученик оставил в прошлый раз.
    setGuide((!seen && D.mode === "task") || (pref === null ? !narrowGuide.matches : pref === "1"), false);
    guideBtn.addEventListener("click", () => setGuide(ideGrid.classList.contains("guide-closed"), true));
    $("guide-close").addEventListener("click", () => { setGuide(false, true); cm.focus(); });
    $("guide-backdrop").addEventListener("click", () => setGuide(false, true));
    if ($("guide-now")) $("guide-now").addEventListener("click", () => setGuide(true, true));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && document.body.classList.contains("guide-drawer")) setGuide(false, true);
    });
    narrowGuide.addEventListener("change", () => setGuide(!ideGrid.classList.contains("guide-closed"), false));
  }

  // ------------------------------------------------------------- план шага
  // Пункты плана отмечаются сами, когда их код появляется в редакторе.
  // Сравниваем без имён, цветов и координат: canonLine — та же функция, что в ggruntime/canon.py.
  let planItems = [];
  let planData = [];
  const planKey = "gg-plan-" + (D.stepId || "x");
  let planManual = {};
  try { planManual = JSON.parse(localStorage.getItem(planKey) || "{}"); } catch (e) { planManual = {}; }
  let planAst = {};
  let planAstMod = null;
  let planTimer = null;
  let planCurrent = null;

  const KEEP = new Set(("import from while for in if elif else and or not True False None def return class break continue global pass " +
    "lambda try except with as range len print str int float abs min max round sum list dict set tuple enumerate zip sorted " +
    "input pygame random math time sys os").split(" "));
  const COLLAPSE = new Set(("circle rect line lines aaline ellipse polygon arc fill blit set_mode set_caption SysFont Font render " +
    "randint choice uniform Rect Surface tick scale load").split(" "));
  const TOKEN = /([fFrRbBuU]{0,2}(?:"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?))|(\d+\.?\d*)|([\p{L}_][\p{L}\p{N}_]*)|(\S)/gu;
  function canonLine(line) {
    const toks = [];
    for (const m of line.matchAll(TOKEN)) {
      if (m[4] === "#") break;
      toks.push(m[1] ? ["s", '"'] : m[2] ? ["n", "0"] : m[3] ? ["w", m[3]] : ["c", m[4]]);
    }
    let out = "", i = 0;
    while (i < toks.length) {
      const [kind, v] = toks[i];
      if (kind === "w") {
        const attr = i > 0 && toks[i - 1][1] === ".";
        out += attr || KEEP.has(v) ? v : "V";
        if (((attr && COLLAPSE.has(v)) || v === "range") && toks[i + 1] && toks[i + 1][1] === "(") {
          let depth = 0;
          i++;
          while (i < toks.length) {
            if (toks[i][1] === "(") depth++;
            if (toks[i][1] === ")") depth--;
            i++;
            if (!depth) break;
          }
          out += "()";
          continue;
        }
      } else out += v;
      i++;
    }
    if (!out) return [];
    if (out.startsWith("while")) return ["while:"];
    out = out.replaceAll(">=", ">").replaceAll("<=", "<").replace(/([=(,[])-0/g, "$10").replace(/^V=V([+-])/, "V$1=");
    if (/^V(,V)+=0(,0)+$/.test(out)) return Array(out.split("V").length - 1).fill("V=0");
    return [out];
  }
  function lineMark(norm) {
    let a = 0xdeadbeef, b = 0x41c6ce57;
    for (let i = 0; i < norm.length; i++) {
      const ch = norm.charCodeAt(i);
      a = Math.imul(a ^ ch, 2654435761) >>> 0;
      b = Math.imul(b ^ ch, 1597334677) >>> 0;
    }
    return a.toString(16).padStart(8, "0") + b.toString(16).padStart(8, "0");
  }
  window.ggCanon = (code) => code.split("\n").flatMap(canonLine).map(lineMark);   // для тестов

  function savePlan() {
    try { localStorage.setItem(planKey, JSON.stringify(planManual)); } catch (e) { /* приватный режим */ }
  }
  function planAllDone() {   // шаг решён — все пункты закрыты
    planData.forEach((_, i) => (planManual[i] = true));
    savePlan();
    updatePlan();
  }
  // Пункт закрывает только ученик. Код лишь подсказывает: «на месте» или «не видно».
  function updatePlan() {
    if (!planItems.length) return;
    // сколько каких строк есть в коде; каждый пункт «забирает» свои
    const pool = {};
    window.ggCanon(cm.getValue()).forEach((m) => (pool[m] = (pool[m] || 0) + 1));
    let done = 0;
    let current = -1;
    const state = planItems.map((li, i) => {
      const item = planData[i] || {};
      const need = {};
      (item.marks || []).forEach((m) => (need[m] = (need[m] || 0) + 1));
      const keys = Object.keys(need);
      let ok = keys.length > 0 && keys.every((k) => (pool[k] || 0) >= need[k]);
      if (ok) keys.forEach((k) => (pool[k] -= need[k]));
      if (!ok && item.check && planAst[i]) ok = true;
      const known = keys.length > 0 || !!item.check;
      const mine = !!planManual[i];
      if (mine) done++; else if (current < 0) current = i;
      return { mine, seen: known && ok, missing: known && !ok };
    });
    planItems.forEach((li, i) => {
      li.classList.toggle("done", state[i].mine);
      li.classList.toggle("seen", !state[i].mine && state[i].seen);
      li.classList.toggle("current", i === current);
      li.classList.toggle("lost", state[i].mine && state[i].missing);
      li.querySelector(".plan-tick input").checked = state[i].mine;
    });
    if (current !== planCurrent) {
      if (planCurrent !== null && current >= 0 && !document.body.classList.contains("live-typing")) {
        planItems[current].scrollIntoView({ block: "nearest", behavior: reducedMotion ? "auto" : "smooth" });
      }
      planCurrent = current;
    }
    $("plan-count").textContent = done + "/" + planItems.length;
    if ($("guide-count")) $("guide-count").textContent = done + "/" + planItems.length;
    if ($("guide-now-text")) {
      const li = planItems[current];
      $("guide-now-text").textContent = li
        ? current + 1 + ". " + li.querySelector(".plan-text").textContent.trim()
        : t("ide.guide_all_done");
      $("guide-now").classList.toggle("all-done", current < 0);
    }
    $("plan-fill").style.width = (100 * done) / planItems.length + "%";
    $("plan-done").hidden = done < planItems.length;
  }
  function planAstCheck() {
    if (!planAstMod || !planData.some((p) => p.check)) return;
    try {
      const res = JSON.parse(planAstMod.plan_status(cm.getValue(), JSON.stringify(planData.map((p) => p.check || null))));
      planAst = {};
      res.forEach((v, i) => { if (v !== null) planAst[i] = v; });
    } catch (e) { planAst = {}; }
    updatePlan();
  }
  cm.on("change", () => {
    if (!planItems.length) return;
    updatePlan();
    clearTimeout(planTimer);
    planTimer = setTimeout(planAstCheck, 500);
  });
  function noCopy(box) {
    ["copy", "cut", "contextmenu", "dragstart", "selectstart"].forEach((ev) => box.addEventListener(ev, (e) => e.preventDefault()));
  }
  function initPlan(data) {
    planData = data || [];
    planItems = [...document.querySelectorAll("#plan .plan-item")];
    if (!planItems.length) return;
    if (document.querySelector(".tag-ok") && !Object.keys(planManual).length) planData.forEach((_, i) => (planManual[i] = true));
    planItems.forEach((li, i) => {
      const box = li.querySelector(".plan-tick input");
      box.addEventListener("change", () => {
        planManual[i] = box.checked;
        li.classList.remove("peek");
        li.querySelector(".plan-toggle")?.setAttribute("aria-expanded", "false");
        savePlan();
        updatePlan();
      });
      li.querySelector(".plan-ok").addEventListener("click", () => box.click());
      const codeBox = li.querySelector(".plan-code");
      if (codeBox) noCopy(codeBox);
      // вернуться к любому пункту, даже если он уже сделан
      const tgl = li.querySelector(".plan-toggle");
      if (tgl) tgl.addEventListener("click", () => {
        const open = li.classList.toggle("peek");
        tgl.setAttribute("aria-expanded", String(open));
      });
    });
    $("plan-all").addEventListener("click", () => {
      const open = $("plan-all").getAttribute("aria-pressed") !== "true";
      $("plan-all").setAttribute("aria-pressed", String(open));
      $("plan-all").textContent = t(open ? "ide.plan_hide_all" : "ide.plan_show_all");
      planItems.forEach((li) => { li.classList.toggle("peek", open); li.querySelector(".plan-toggle")?.setAttribute("aria-expanded", String(open)); });
    });
    if ($("guide-count")) $("guide-count").hidden = false;
    updatePlan();
    planAstCheck();
  }
  initPlan(D.plan);

  // Помощь за монеты: сервер списывает монеты и только потом отдаёт код.
  async function buyHelp(body, btn) {
    btn.disabled = true;
    try {
      const r = await post(D.helpUrl, body);
      if (!r.ok || !r.data.ok) return { error: r.data.error || t("ide.server_error") };
      updateCoins(r.data.balance);
      return r.data;
    } catch (e) {
      return { error: t("ide.server_error") };
    } finally {
      btn.disabled = false;
    }
  }
  // --------------------------------------------- лестница помощи: подсказки → инструкция → полный код
  let help = D.help || null;
  const rowError = (row, text) => {
    let e = row.querySelector(".full-err");
    if (!e) { e = document.createElement("p"); e.className = "full-err"; e.setAttribute("role", "alert"); row.append(e); }
    e.textContent = text;
  };
  async function openPlan() {
    const row = $("lad-plan");
    if (!row) return true;
    const r = await buyHelp({ kind: "plan" }, $("open-plan"));
    if (r.error) { rowError(row, r.error); return false; }
    $("plan-box").innerHTML = r.html;
    row.remove();
    initPlan(r.plan);
    return true;
  }
  if ($("open-plan")) $("open-plan").addEventListener("click", async () => {
    if (await openPlan()) $("plan-box").scrollIntoView({ block: "start", behavior: reducedMotion ? "auto" : "smooth" });
  });
  function hintsFree() {
    document.querySelectorAll(".hint [data-help-price]").forEach((e) => e.remove());
    document.querySelectorAll(".hint [data-help-free]").forEach((e) => (e.hidden = false));
  }
  // После проверки сервер говорит, что открылось. Возвращает строку для ученика.
  function updateHelp(next) {
    if (!next || !$("ladder")) return "";
    let news = "";
    ["hints", "plan", "full"].forEach((kind) => {
      const row = $("lad-" + kind), now = next[kind], was = help && help[kind];
      if (!now || !row) return;
      const wait = row.querySelector(".lad-wait"), ready = row.querySelector(".lad-ready");
      if (wait) { wait.textContent = t("ide.lad_wait", { n: now.left }); wait.hidden = now.earned; }
      if (ready) ready.hidden = !now.earned;
      row.classList.toggle("open", now.open);
      const btn = row.querySelector(".lad-btn");
      if (btn && now.open) {
        btn.classList.add("btn-green");
        btn.querySelector("[data-lad-open]").hidden = false;
        btn.querySelector("[data-lad-buy]").hidden = true;
      }
      if (now.earned && was && !was.earned) {
        news = t("ide.lad_new_" + kind);
        row.classList.add("fresh");
        if (kind === "hints") hintsFree();
        if (kind === "full") document.querySelectorAll("#full-yes [data-help-price]").forEach((e) => e.remove());
        if (kind === "plan") openPlan();
      }
    });
    help = next;
    return news;
  }

  // Шаг решён — вся помощь становится бесплатной: убираем ценники.
  function helpIsFree() {
    if ($("help-free")) $("help-free").hidden = false;
    planAllDone();
    document.querySelectorAll("[data-help-price]").forEach((e) => e.remove());
    document.querySelectorAll("[data-help-free]").forEach((e) => (e.hidden = false));
    document.querySelectorAll(".hint-btn").forEach((e) => (e.hidden = false));
    document.querySelectorAll(".hint-locked").forEach((e) => e.remove());
  }

  // ------------------------------------------------------ подсказки функций
  const FUNCS = D.functions || [];
  const FN = Object.fromEntries(FUNCS.map((f) => [f.name, f]));
  function findFn(path) {
    if (FN[path]) return FN[path];
    const tail = path.includes(".") ? "." + path.split(".").pop() : "";
    return tail ? FN[tail] || FN["screen" + tail] || FN["clock" + tail] || null : null;
  }
  function sigNodes(f, active) {
    const box = document.createElement("code");
    box.className = "sig";
    box.append(f.name.replace(/^\./, "") + "(");
    f.args.forEach((a, i) => {
      if (i) box.append(", ");
      const s = document.createElement("span");
      s.className = "sig-arg" + (i === active ? " on" : "");
      s.textContent = a;
      box.append(s);
    });
    box.append(")");
    return box;
  }
  document.querySelectorAll(".func-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const card = $("func-card"), f = FN[chip.dataset.fn];
      const same = chip.classList.contains("on");
      document.querySelectorAll(".func-chip").forEach((c) => { c.classList.remove("on"); c.setAttribute("aria-expanded", "false"); });
      card.hidden = same || !f;
      if (card.hidden) return;
      chip.classList.add("on");
      chip.setAttribute("aria-expanded", "true");
      const p = document.createElement("p");
      p.textContent = f.desc;
      const ex = document.createElement("code");
      ex.className = "func-ex";
      ex.textContent = f.example;
      card.replaceChildren(sigNodes(f, -1), p, ex);
      if (cm.replaceSelection && D.mode !== "play") {
        const b = document.createElement("button");
        b.type = "button"; b.className = "btn btn-sm"; b.textContent = t("ide.func_insert");
        b.addEventListener("click", () => {
          const cur = cm.getCursor(), line = cm.getLine(cur.line), ind = (line.match(/^\s*/) || [""])[0];
          if (line.trim()) cm.replaceRange("\n" + ind + f.example, { line: cur.line, ch: line.length });
          else cm.replaceRange(f.example, { line: cur.line, ch: line.length });
          cm.focus();
        });
        card.append(b);
      }
    });
  });
  // Курсор внутри скобок функции: показываем, что в них писать, и где ты сейчас.
  const sigBar = $("sig-bar");
  function signature() {
    if (!sigBar || !cm.getCursor) return;
    const cur = cm.getCursor(), left = cm.getLine(cur.line).slice(0, cur.ch);
    let depth = 0, commas = 0, found = null;
    if (!/comment/.test(cm.getTokenTypeAt(cur) || "")) {
      for (let i = left.length - 1; i >= 0 && !found; i--) {
        const ch = left[i];
        if (")]".includes(ch)) depth++;
        else if ("([".includes(ch)) {
          if (depth) depth--;
          else {
            const name = ch === "(" ? (left.slice(0, i).match(/[\w.]+$/) || [""])[0] : "";
            const f = name && findFn(name);
            if (f) found = { f, arg: commas };
            else commas = 0;
          }
        } else if (ch === "," && !depth) commas++;
      }
    }
    sigBar.hidden = !found;
    if (!found) return;
    const d = document.createElement("span");
    d.className = "sig-desc";
    d.textContent = found.f.desc;
    sigBar.replaceChildren(sigNodes(found.f, Math.min(found.arg, found.f.args.length - 1)), d);
  }
  if (window.CodeMirror && FUNCS.length && D.mode !== "play") cm.on("cursorActivity", signature);

  // «Показать полный код»: решение шага (solution). Сначала окно спрашивает «точно?»,
  // потом показывает код без копирования. Работает и без плана, из инструкции и из меню «Ещё».
  const fullModal = $("full-code-modal");
  if (fullModal) {
    const ask = $("full-ask"), show = $("full-show");
    let opener = null;
    const open = (btn) => {
      opener = btn;
      ask.hidden = false; show.hidden = true;
      fullModal.hidden = false;
      $("full-yes").focus();
    };
    const close = () => { fullModal.hidden = true; if (opener) opener.focus(); };
    ["plan-full", "menu-full"].forEach((id) => {
      const b = $(id);
      if (b) b.addEventListener("click", (e) => {
        e.preventDefault();
        const menu = b.closest("details"); if (menu) menu.open = false;
        open(b);
      });
    });
    const pre = show.querySelector(".no-copy");
    $("full-yes").addEventListener("click", async () => {
      const err = $("full-err");
      err.hidden = true;
      if (!pre.dataset.open) {
        const r = await buyHelp({ kind: "full" }, $("full-yes"));
        if (r.error) { err.textContent = r.error; err.hidden = false; return; }
        pre.innerHTML = r.html;
        pre.dataset.open = "1";
        document.querySelectorAll("#full-yes [data-help-price]").forEach((e) => e.remove());
        const row = $("lad-full");
        if (row) { row.classList.add("open"); row.querySelector("[data-lad-buy]").hidden = true; row.querySelector("[data-lad-open]").hidden = false; }
      }
      ask.hidden = true; show.hidden = false; $("full-code-close").focus();
    });
    $("full-no").addEventListener("click", close);
    $("full-code-close").addEventListener("click", close);
    fullModal.addEventListener("click", (e) => { if (e.target === fullModal) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !fullModal.hidden) close(); });
    ["copy", "cut", "contextmenu", "dragstart", "selectstart"].forEach((ev) => pre.addEventListener(ev, (e) => e.preventDefault()));
  }

  // Нажатия в редакторе не должны доходить до игры (SDL слушает клавиатуру).
  const editorWrap = document.querySelector(".editor-wrap");
  ["keydown", "keyup", "keypress"].forEach((type) =>
    editorWrap.addEventListener(type, (e) => e.stopPropagation())
  );

  // ----------------------------------------------------------- автосохранение
  const saveState = $("save-state");
  let lastSaved = D.code || "";
  let saving = false;

  function setSave(text, cls) {
    saveState.textContent = text || "";
    saveState.className = "save-state" + (cls ? " " + cls : "");
  }

  async function save(force, keepalive) {
    if (!D.saveUrl || saving) return;
    const code = cm.getValue();
    if (!force && code === lastSaved) return;
    saving = true;
    setSave(t("ide.saving"));
    try {
      const r = await post(D.saveUrl, { code }, keepalive);
      if (!r.ok) throw new Error("save");
      lastSaved = code;
      setSave(t("ide.saved"), "ok");
    } catch (e) {
      setSave(t("ide.save_failed"), "err");
    } finally {
      saving = false;
    }
  }

  cm.on("change", () => {
    clearErrorMark();
    setSave("");
  });
  setInterval(() => save(false), 8000);
  window.addEventListener("pagehide", () => {
    if (cm.getValue() !== lastSaved) save(false, true);
  });

  // ---------------------------------------------------------------- консоль
  const out = $("console");
  const consoleCount = $("console-count");
  function bump() {
    if (consoleCount) consoleCount.textContent = out.querySelectorAll(".c-line").length || "";
  }
  function log(text, cls) {
    const span = document.createElement("span");
    span.className = "c-line" + (cls ? " " + cls : "");
    const time = new Date();
    span.dataset.t = String(time.getMinutes()).padStart(2, "0") + ":" + String(time.getSeconds()).padStart(2, "0");
    span.textContent = String(text).endsWith("\n") ? text : text + "\n";
    out.appendChild(span);
    while (out.childNodes.length > 400) out.removeChild(out.firstChild);
    out.scrollTop = out.scrollHeight;
    bump();
    return span;
  }
  $("btn-clear").addEventListener("click", () => { out.textContent = ""; bump(); });

  // «Спросить у нейросети»: собираем понятный промпт (задание + ошибка + код) и копируем.
  function aiPrompt(err) {
    const task = (document.querySelector(".brief-title, .ide-title, h1") || {}).textContent || "";
    const instr = ((document.querySelector(".instruction, .brief-text") || {}).textContent || "").trim().slice(0, 600);
    return t("ide.ai_prompt", {
      task: task.trim(), instruction: instr, error: (err.text || err.message || "") + (err.line ? " (" + t("ide.error_in_line", { line: err.line }) + ")" : ""),
      code: cm.getValue(),
    });
  }
  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) {
      const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
      let ok = false; try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
      ta.remove(); return ok;
    }
  }
  function errorCard(err) {
    const card = document.createElement("div");
    card.className = "c-card";
    const title = document.createElement("b");
    title.textContent = err.text || err.message || "Error";
    card.appendChild(title);
    if (err.hint) { const h = document.createElement("p"); h.className = "c-hint"; h.textContent = err.hint; card.appendChild(h); }
    const btns = document.createElement("div");
    btns.className = "c-btns";
    if (err.line) {
      const go = document.createElement("button");
      go.type = "button"; go.className = "c-btn";
      go.textContent = t("ide.go_line", { line: err.line });
      go.addEventListener("click", () => { cm.focus(); cm.setCursor({ line: err.line - 1, ch: 0 }); cm.scrollIntoView({ line: err.line - 1, ch: 0 }, 80); });
      btns.appendChild(go);
    }
    const ai = document.createElement("button");
    ai.type = "button"; ai.className = "c-btn c-ai";
    ai.textContent = t("ide.ask_ai");
    ai.addEventListener("click", async () => {
      const ok = await copyText(aiPrompt(err));
      ai.textContent = ok ? t("ide.ai_copied") : t("ide.ai_copy_failed");
      ai.classList.add("done");
      setTimeout(() => { ai.textContent = t("ide.ask_ai"); ai.classList.remove("done"); }, 4000);
    });
    btns.appendChild(ai);
    card.appendChild(btns);
    out.appendChild(card);
    out.scrollTop = out.scrollHeight;
  }

  // ----------------------------------------------------------------- статус
  const led = $("led");
  const statusEl = $("run-status");
  function setStatus(text, state) {
    statusEl.textContent = text;
    led.className = "led" + (state ? " led-" + state : "");
  }

  const btnRun = $("btn-run");
  const btnStop = $("btn-stop");
  const btnCheck = $("btn-check");
  let harness = null;
  let busy = false;
  let liveRunning = false;
  let bootFailed = false;
  let finishing = false;
  let hasRun = false;

  function setButtons() {
    const ready = !!harness;
    const block = busy && !liveRunning;
    btnRun.disabled = !ready || block;
    btnStop.disabled = !busy;
    if (btnCheck) btnCheck.disabled = !ready || block || finishing || (D.mode === "assessment" && D.checksLeft === 0);
    if (finishing) btnRun.disabled = true;
  }

  // ------------------------------------------------------------ ошибки в коде
  let errorLine = null;
  function clearErrorMark() {
    if (errorLine !== null) {
      cm.removeLineClass(errorLine, "background", "cm-error-line");
      errorLine = null;
    }
  }

  function showError(err, quiet) {
    if (!err) return;
    errorCard(err);
    if (err.trace && !quiet) log(err.trace, "trace");
    if (err.line) {
      clearErrorMark();
      errorLine = cm.addLineClass(err.line - 1, "background", "cm-error-line");
      if (!quiet) cm.scrollIntoView({ line: err.line - 1, ch: 0 }, 80);
      setStatus(t("ide.error_in_line", { line: err.line }), "error");
    } else {
      setStatus(err.text || "Error", "error");
    }
  }

  // ---------------------------------------------------------------- Pyodide
  const canvas = $("canvas");
  const overlay = $("screen-overlay");
  const loaderFill = $("loader-fill");
  const loaderText = $("loader-text");
  const screenHint = $("screen-hint");

  function progress(pct, text) {
    loaderFill.style.width = pct + "%";
    if (text) loaderText.textContent = text;
  }

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = resolve;
      s.onerror = () => reject(new Error("Не удалось загрузить " + src));
      document.head.appendChild(s);
    });
  }

  async function fetchOk(url) {
    const r = await fetch(url, { credentials: "same-origin" });
    if (!r.ok) throw new Error(url + " -> " + r.status);
    return r;
  }

  async function boot() {
    setStatus(t("ide.loading_python"), "loading");
    try {
      progress(8, t("ide.loading_python"));
      await loadScript(D.pyodideUrl + "pyodide.js");
      progress(25);
      const py = await loadPyodide({
        indexURL: D.pyodideUrl,
        stdout: (s) => log(s),
        stderr: (s) => log(s, "err"),
      });
      try { py._api._skip_unwind_fatal_error = true; } catch (e) { /* старые версии */ }
      py.canvas.setCanvas2D(canvas);

      progress(50, t("ide.loading_pygame"));
      await py.loadPackage("pygame-ce", { messageCallback: () => {} });

      progress(80);
      py.FS.mkdirTree("/home/pyodide/ggruntime");
      py.FS.mkdirTree("/home/pyodide/assets");
      await Promise.all(
        D.runtime.map(async (f) => {
          const text = await (await fetchOk(f.url)).text();
          py.FS.writeFile("/home/pyodide/ggruntime/" + f.name, text);
        })
      );
      await Promise.all(
        (D.assets || []).map(async (a) => {
          const buf = new Uint8Array(await (await fetchOk(a.url)).arrayBuffer());
          py.FS.writeFile("/home/pyodide/assets/" + a.name, buf);
        })
      );
      py.runPython(
        [
          "import os, sys",
          "os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'",
          "os.environ['SDL_EMSCRIPTEN_KEYBOARD_ELEMENT'] = '#canvas'",
          "os.chdir('/home/pyodide')",
          "sys.path.insert(0, '/home/pyodide') if '/home/pyodide' not in sys.path else None",
          "import pygame",
        ].join("\n")
      );
      harness = py.pyimport("ggruntime.harness");
      planAstMod = py.pyimport("ggruntime.ast_checks");
      planAstCheck();
      progress(100);
      overlay.hidden = true;
      setStatus(t("ide.ready"), "ready");
      if ($("screen-idle") && !hasRun && D.mode !== "play") $("screen-idle").hidden = false;
      setButtons();
      if ($("btn-snap")) $("btn-snap").hidden = false;
      if (D.autoRun) run();
      else liveSoon(0);
    } catch (e) {
      console.error(e);
      bootFailed = true;
      overlay.classList.add("failed");
      loaderText.textContent = t("ide.python_failed");
      log(String(e && e.message ? e.message : e), "err");
      setStatus(t("ide.python_failed"), "error");
    }
  }

  // ---------------------------------------------------------- запуск и стоп
  function focusGame() {
    try { canvas.focus({ preventScroll: true }); } catch (e) { canvas.focus(); }
  }

  canvas.addEventListener("mousedown", focusGame);
  canvas.addEventListener("focus", () => (screenHint.hidden = true));
  canvas.addEventListener("blur", () => (screenHint.hidden = !busy));
  canvas.addEventListener("keydown", (e) => {
    if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", " ", "Tab"].includes(e.key)) e.preventDefault();
  });

  async function run(opts) {
    const live = !!(opts && opts.live === true);
    if (!harness) return;
    if (liveRunning && !live) await stopLive();
    if (busy) return;
    if ($("screen-idle")) $("screen-idle").hidden = true;
    busy = true;
    liveRunning = live;
    setButtons();
    clearErrorMark();
    save(false);
    if (live) {
      out.textContent = ""; bump();
      setStatus(t("ide.live_on"), "running");
    } else {
      hideResults();
      setStatus(t("ide.running"), "running");
      log("$ python main.py", "sys");
      focusGame();
    }
    hasRun = true;
    let res;
    try {
      res = JSON.parse(await harness.run(cm.getValue(), D.lang));
    } catch (e) {
      res = { status: "error", error: { text: String(e) } };
    }
    busy = false;
    liveRunning = false;
    screenHint.hidden = true;
    setButtons();
    if (res.status === "error") {
      showError(res.error, live);
    } else if (!(live && livePending)) {
      setStatus(res.status === "stopped" ? t("ide.stopped") : t("ide.finished"), "ready");
    }
    if (livePending) { livePending = false; liveSoon(0); }
  }

  // ---------------------------------------------------------- live-режим
  // Пока ученик пишет, игра перезапускается сама. Недописанный код ждёт: прошлая картинка остаётся.
  const liveBtn = $("btn-live");
  let liveOn = false, liveTimer = null, livePending = false;
  if (liveBtn) {
    liveOn = true;
    try { liveOn = localStorage.getItem("gg-live") !== "0"; } catch (e) { /* приватный режим */ }
    const paintLive = () => { liveBtn.classList.toggle("on", liveOn); liveBtn.setAttribute("aria-pressed", String(liveOn)); };
    paintLive();
    liveBtn.addEventListener("click", () => {
      liveOn = !liveOn;
      try { localStorage.setItem("gg-live", liveOn ? "1" : "0"); } catch (e) { /* ничего */ }
      paintLive();
      if (liveOn) liveSoon(0); else if (liveRunning) stop();
    });
    cm.on("change", () => liveSoon(700));
  }
  function liveSoon(ms) {
    clearTimeout(liveTimer);
    if (!liveOn || !harness) return;
    liveTimer = setTimeout(() => {
      if (!liveOn || (busy && !liveRunning) || (modal && !modal.hidden)) return;
      const code = cm.getValue();
      if (!code.trim()) return;
      if (!harness.syntax_ok(code)) { setStatus(t("ide.live_wait"), "loading"); return; }
      if (liveRunning) { livePending = true; harness.request_stop(); } else run({ live: true });
    }, ms);
  }
  async function stopLive() {
    clearTimeout(liveTimer);
    livePending = false;
    if (!liveRunning) return;
    harness.request_stop();
    for (let i = 0; i < 120 && busy; i++) await sleep(25);
  }

  // Учитель: снять картинку результата с готового решения.
  if ($("btn-snap")) $("btn-snap").addEventListener("click", async () => {
    await stopLive();
    if (busy || !harness) return;
    busy = true; setButtons();
    const going = harness.run(D.solution, D.lang);
    await sleep(1200);
    hasRun = true;
    const image = thumbnail();
    harness.request_stop();
    await going;
    busy = false; setButtons();
    const r = await post(D.previewUrl, { image });
    setStatus(r.ok ? t("ide.snap_done") : r.data.error || t("ide.server_error"), r.ok ? "ok" : "error");
    if (r.ok) {
      let img = document.querySelector("#goal img");
      if (img) img.src = image;
    }
  });

  function stop() {
    if (harness) harness.request_stop();
  }

  // ------------------------------------------------------------- проверка
  const resultsBox = $("results");
  const resultsList = $("results-list");
  const resultsTitle = $("results-title");

  function hideResults() {
    resultsBox.hidden = true;
  }
  $("results-close").addEventListener("click", hideResults);

  function showResults(list, passed) {
    resultsList.textContent = "";
    (list || []).forEach((r) => {
      const li = document.createElement("li");
      const state = r.ok === null || r.ok === undefined ? "manual" : r.ok ? "ok" : "fail";
      li.className = "res res-" + state;
      const ico = document.createElement("span");
      ico.className = "res-ico";
      ico.innerHTML = icon(state === "ok" ? "check" : state === "fail" ? "x" : "pencil");
      const msg = document.createElement("span");
      msg.className = "res-msg";
      msg.textContent = r.msg || "";
      li.append(ico, msg);
      resultsList.appendChild(li);
    });
    resultsBox.hidden = false;
    resultsBox.className = "results " + (passed === true ? "passed" : passed === false ? "failed" : "");
    resultsTitle.textContent =
      passed === true ? t("ide.all_passed") : passed === false ? t("ide.some_failed") : t("ide.results");
  }

  async function check() {
    if ($("screen-idle")) $("screen-idle").hidden = true;
    if (D.mode === "assessment") return examCheck();
    await stopLive();
    if (!harness || busy || !D.submitUrl) return;
    busy = true;
    setButtons();
    clearErrorMark();
    hideResults();
    setStatus(t("ide.checking"), "running");
    const code = cm.getValue();
    let res;
    try {
      res = JSON.parse(await harness.check(code, JSON.stringify(D.checks || []), D.lang));
    } catch (e) {
      res = { cancelled: false, results: [], error: String(e) };
      log(String(e), "err");
    }
    if (res.cancelled) {
      busy = false;
      setButtons();
      setStatus(t("ide.stopped"), "ready");
      return;
    }
    let server = null;
    try {
      const r = await post(D.submitUrl, { code, results: res.results || [] });
      if (!r.ok || !r.data.ok) throw new Error("submit");
      server = r.data;
      lastSaved = code;
    } catch (e) {
      busy = false;
      setButtons();
      showResults(res.results, null);
      log(t("ide.server_error"), "err");
      setStatus(t("ide.server_error"), "error");
      return;
    }
    busy = false;
    setButtons();
    showResults(server.results, server.passed);
    updateCoins(server.balance);
    if (server.passed) {
      setStatus(t("ide.all_passed"), "ok");
      document.querySelector(".stage.current")?.classList.add("passed");
      if (server.free_help) helpIsFree();
      showWin(server);
      updateHelp(server.help);
    } else {
      setStatus(t("ide.some_failed"), "error");
      const news = updateHelp(server.help);
      if (news) {
        const li = document.createElement("li");
        li.className = "res res-help";
        const b = document.createElement("button");
        b.type = "button"; b.className = "link-btn"; b.textContent = news;
        b.addEventListener("click", () => {
          if ($("ide-grid").classList.contains("guide-closed")) guideBtn.click();
          (document.querySelector("#ladder .fresh") || $("ladder")).scrollIntoView({ block: "center", behavior: reducedMotion ? "auto" : "smooth" });
        });
        li.append(b);
        resultsList.appendChild(li);
      }
    }
  }

  // -------------------------------------------------------------- победа
  const modal = $("win-modal");
  function showWin(s) {
    if (!modal) return;
    $("win-title").textContent = t(s.task_complete ? "ide.win_task" : "ide.win_step");
    $("win-text").textContent =
      s.status === "review" ? t("ide.sent_review") : s.task_complete ? t("ide.task_complete") : "";
    const coins = $("win-coins");
    if (s.coins_awarded > 0) {
      coins.hidden = false;
      coins.querySelector("span").textContent = t("ide.coins_awarded", { coins: s.coins_awarded });
    } else {
      coins.hidden = true;
    }
    const next = $("win-next");
    if (s.next_url) {
      next.href = s.next_url;
      next.hidden = false;
    } else {
      next.hidden = true;
    }
    $("win-list").hidden = !!s.next_url;
    confetti();
    modal.hidden = false;
    (s.next_url ? next : $("win-list")).focus();
  }

  function confetti() {
    const box = $("confetti");
    box.textContent = "";
    if (reducedMotion) return;
    const colors = ["#2de2e6", "#ff3cac", "#ffd23f", "#3cff8f", "#7b5cff"];
    for (let i = 0; i < 40; i++) {
      const p = document.createElement("i");
      p.style.left = Math.random() * 100 + "%";
      p.style.background = colors[i % colors.length];
      p.style.animationDelay = Math.random() * 0.4 + "s";
      p.style.setProperty("--dx", (Math.random() * 160 - 80).toFixed(0) + "px");
      box.appendChild(p);
    }
  }

  if (modal) {
    $("win-stay").addEventListener("click", () => (modal.hidden = true));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.hidden = true;
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") modal.hidden = true;
    });
  }

  // ------------------------------------------------------------ подсказки
  document.querySelectorAll(".hint-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      const box = btn.closest(".hint");
      try {
        const r = await post(btn.dataset.url, {});
        if (!r.ok || !r.data.ok) {
          log(r.data.error || t("ide.server_error"), "err");
          btn.disabled = false;
          return;
        }
        const text = document.createElement("div");
        text.className = "md hint-text";
        text.innerHTML = r.data.html;
        btn.replaceWith(text);
        box.classList.add("open");
        updateCoins(r.data.balance);
        const next = box.nextElementSibling;
        if (next && next.classList.contains("hint")) {
          next.querySelector(".hint-locked")?.remove();
          const nb = next.querySelector(".hint-btn");
          if (nb) nb.hidden = false;
        }
      } catch (e) {
        log(t("ide.server_error"), "err");
        btn.disabled = false;
      }
    });
  });

  // ---------------------------------------------------------------- кнопки
  btnRun.addEventListener("click", run);
  btnStop.addEventListener("click", stop);
  if (btnCheck) btnCheck.addEventListener("click", check);

  $("btn-reset")?.addEventListener("click", () => {
    if (window.confirm(t("ide.reset_confirm"))) {
      cm.setValue(D.startCode || "");
      cm.focus();
    }
  });

  // ------------------------------------------------------------ публикация
  const pubModal = $("publish-modal");
  const pubForm = $("publish-form");
  function thumbnail() {
    if (!hasRun) return null;
    try {
      const w = 320, h = 240;
      const off = document.createElement("canvas");
      off.width = w;
      off.height = h;
      const ctx = off.getContext("2d");
      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, w, h);
      const k = Math.min(w / canvas.width, h / canvas.height);
      const dw = canvas.width * k, dh = canvas.height * k;
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(canvas, (w - dw) / 2, (h - dh) / 2, dw, dh);
      return off.toDataURL("image/png");
    } catch (e) {
      return null;
    }
  }
  if (pubModal && $("btn-publish")) {
    $("btn-publish").addEventListener("click", () => {
      $("publish-error").hidden = true;
      pubModal.hidden = false;
      pubForm.elements.title.focus();
    });
    $("publish-cancel").addEventListener("click", () => (pubModal.hidden = true));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") pubModal.hidden = true;
    });
    pubModal.addEventListener("click", (e) => {
      if (e.target === pubModal) pubModal.hidden = true;
    });
    pubForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = pubForm.querySelector("button[type=submit]");
      btn.disabled = true;
      const body = {
        title: pubForm.elements.title.value,
        description: pubForm.elements.description.value,
        event: pubForm.elements.event ? pubForm.elements.event.value : "",
        code: cm.getValue(),
        task: D.publishTask || "",
        thumbnail: thumbnail(),
      };
      try {
        const r = await post(pubForm.dataset.url, body);
        if (!r.ok || !r.data.ok) throw new Error(r.data.error || t("ide.server_error"));
        log(t("ide.published"), "sys");
        window.location.href = r.data.url;
      } catch (err) {
        const box = $("publish-error");
        box.textContent = err.message;
        box.hidden = false;
        btn.disabled = false;
      }
    });
  }

  // ------------------------------------------------------------- лайк
  const likeBtn = $("btn-like");
  if (likeBtn) {
    likeBtn.addEventListener("click", async () => {
      likeBtn.disabled = true;
      try {
        const r = await post(likeBtn.dataset.url, {});
        if (r.ok && r.data.ok) {
          likeBtn.classList.toggle("on", r.data.liked);
          likeBtn.setAttribute("aria-pressed", String(r.data.liked));
          $("like-count").textContent = r.data.likes;
        }
      } finally {
        likeBtn.disabled = false;
      }
    });
  }

  $("btn-download")?.addEventListener("click", () => {
    const blob = new Blob([cm.getValue()], { type: "text/x-python;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = D.filename || "game.py";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      URL.revokeObjectURL(a.href);
      a.remove();
    }, 0);
  });

  $("btn-fullscreen").addEventListener("click", () => {
    const screen = $("screen");
    if (document.fullscreenElement) document.exitFullscreen();
    else if (screen.requestFullscreen) screen.requestFullscreen().then(focusGame).catch(() => {});
  });

  // ------------------------------------------------------------- СОР / СОЧ

  function updateChecksLeft() {
    const el = $("checks-left");
    if (!el) return;
    el.textContent = D.checksLeft === null || D.checksLeft === undefined ? "" : t("as.checks_left", { n: D.checksLeft });
    el.className = "save-state" + (D.checksLeft === 0 ? " err" : "");
  }

  async function examCheck() {
    if (!harness || busy || finishing) return;
    busy = true;
    setButtons();
    clearErrorMark();
    hideResults();
    setStatus(t("ide.checking"), "running");
    const code = cm.getValue();
    let res;
    try {
      res = JSON.parse(await harness.check(code, JSON.stringify(D.checks || []), D.lang, true));
    } catch (e) {
      res = { cancelled: false, results: [] };
      log(String(e), "err");
    }
    if (res.cancelled) {
      busy = false;
      setButtons();
      setStatus(t("ide.stopped"), "ready");
      return;
    }
    let r;
    try {
      r = await post(D.checkUrl, { code, results: res.results || [] });
    } catch (e) {
      r = { ok: false, data: {} };
    }
    busy = false;
    if (!r.ok || !r.data.ok) {
      const msg = r.data.error || t("ide.server_error");
      if (r.data.code === "no_checks") D.checksLeft = 0;
      updateChecksLeft();
      setButtons();
      log(msg, "err");
      setStatus(msg, "error");
      if (r.data.code === "time_over") finishExam(true);
      return;
    }
    lastSaved = code;
    D.checksLeft = r.data.checks_left;
    updateChecksLeft();
    setButtons();
    if (r.data.results) {
      const list = r.data.results.map((x) => Object.assign({}, x, { msg: x.ok === null ? t("as.manual_desc") : x.msg }));
      const passed = list.every((x) => x.ok !== false);
      showResults(list, passed);
      setStatus(passed ? t("ide.all_passed") : t("ide.some_failed"), passed ? "ok" : "error");
    } else {
      log(t("as.check_saved"), "sys");
      setStatus(t("as.check_saved"), "ok");
    }
  }

  async function finishExam(auto) {
    if (finishing) return;
    if (!auto && !window.confirm(t("as.finish_confirm"))) return;
    finishing = true;
    setButtons();
    $("finish-title").textContent = auto ? t("as.time_up") : t("as.finishing");
    $("finish-modal").hidden = false;
    if (harness && busy) {
      harness.request_stop();
      for (let i = 0; i < 50 && busy; i++) await sleep(100);
    }
    for (let i = 0; i < 300 && !harness && !bootFailed; i++) await sleep(100); // Python ещё грузится
    busy = true;
    const items = D.items || [];
    const answers = [];
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      const code = it.id === D.taskId ? cm.getValue() : it.code;
      let results = [];
      if (harness) {
        try {
          results = JSON.parse(await harness.check(code, JSON.stringify(it.checks || []), D.lang, true)).results || [];
        } catch (e) {
          results = [];
        }
      }
      answers.push({ task: it.id, code, results });
      $("finish-fill").style.width = Math.round(((i + 1) / items.length) * 100) + "%";
    }
    for (let n = 0; n < 3; n++) {
      try {
        const r = await post(D.finishUrl, { answers });
        if (r.ok && r.data.ok) {
          lastSaved = cm.getValue();
          window.location.href = r.data.url;
          return;
        }
        if (r.data.code === "time_over") break;
      } catch (e) {
        /* сеть — пробуем ещё раз */
      }
      await sleep(1500);
    }
    lastSaved = cm.getValue();
    window.location.href = D.doneUrl;
  }

  if (D.mode === "assessment") {
    const timerEl = $("exam-timer");
    const endAt = Date.now() + (D.timeLeft || 0) * 1000;
    let timerId = null;
    const tick = () => {
      const left = Math.max(0, Math.round((endAt - Date.now()) / 1000));
      const h = Math.floor(left / 3600);
      const m = Math.floor((left % 3600) / 60);
      const sec = String(left % 60).padStart(2, "0");
      timerEl.querySelector("b").textContent = h ? h + ":" + String(m).padStart(2, "0") + ":" + sec : m + ":" + sec;
      timerEl.classList.toggle("warn", left <= 300);
      timerEl.classList.toggle("danger", left <= 60);
      if (left <= 0) {
        clearInterval(timerId);
        finishExam(true);
      }
    };
    timerId = setInterval(tick, 1000);
    tick();
    $("btn-finish").addEventListener("click", () => finishExam(false));
    // переход к другому заданию — сначала сохраняем код текущего
    document.querySelectorAll(".as-tabs a").forEach((a) => {
      a.addEventListener("click", async (e) => {
        if (cm.getValue() === lastSaved) return;
        e.preventDefault();
        for (let i = 0; i < 30 && saving; i++) await sleep(100);
        await save(true);
        window.location.href = a.href;
      });
    });
    updateChecksLeft();
  }

  setButtons();
  boot();
})();
