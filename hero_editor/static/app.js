/* D2R Jamella Editor - minimal vanilla JS (tabs, skill detail, Max buttons). Works without it too. */
(function () {
  "use strict";
  var doc = document.documentElement;
  var tabs = document.querySelectorAll(".tab[data-tab]");
  if (tabs.length) {
    doc.classList.add("js");
    var alias = { sheet: "stats", difficulty: "stats", additem: "items", create: "items", inventory: "items", rwsec: "items", itemedit: "items" };
    var show = function (name, push) {
      name = alias[name] || name;
      var found = false;
      tabs.forEach(function (t) { var on = t.dataset.tab === name; t.classList.toggle("on", on); found = found || on; });
      if (!found) { return show("stats", false); }
      document.querySelectorAll(".tab-btn").forEach(function (b) {
        var on = b.dataset.tab === name; b.classList.toggle("on", on); b.setAttribute("aria-selected", on ? "true" : "false");
      });
      if (push && history.replaceState) { history.replaceState(null, "", location.pathname + location.search + "#" + name); }
    };
    document.querySelectorAll(".tab-btn").forEach(function (b) {
      b.addEventListener("click", function (e) { e.preventDefault(); show(b.dataset.tab, true); });
    });
    show((location.hash || "#stats").slice(1), false);
    window.addEventListener("hashchange", function () { show(location.hash.slice(1), false); });
  }

  // "Max" buttons fill a number input
  document.querySelectorAll("[data-fill]").forEach(function (b) {
    b.addEventListener("click", function () {
      var el = document.getElementById(b.dataset.fill); if (el) { el.value = b.dataset.value; el.dispatchEvent(new Event("input")); }
    });
  });

  // skills: select tile -> detail slider; live points estimate
  var wrap = document.querySelector(".skills-wrap");
  if (wrap) {
    var earned = parseInt(wrap.dataset.earned || "0", 10);
    var slider = document.getElementById("skd-slider"), out = document.getElementById("skd-out");
    var nameEl = document.getElementById("skd-name"), meta = document.getElementById("skd-meta");
    var left = document.getElementById("sk-left");
    var inputs = wrap.querySelectorAll(".sk-val");
    var current = null;
    var recalc = function () {
      var sum = 0; inputs.forEach(function (i) { sum += parseInt(i.value || "0", 10) || 0; });
      if (left) { var v = earned - sum; left.textContent = v; left.style.color = v < 0 ? "#ff9b8a" : ""; }
    };
    var select = function (tile) {
      wrap.querySelectorAll(".sk.on").forEach(function (t) { t.classList.remove("on"); });
      tile.classList.add("on"); current = tile.querySelector(".sk-val");
      nameEl.textContent = tile.dataset.name;
      meta.textContent = tile.dataset.rl && tile.dataset.rl !== "0" ? "Required level " + tile.dataset.rl : "";
      slider.value = current.value || 0; out.textContent = slider.value;
    };
    wrap.querySelectorAll(".sk").forEach(function (t) {
      t.addEventListener("click", function (e) { if (e.target.tagName !== "INPUT") { select(t); } });
      t.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(t); } });
      t.querySelector(".sk-val").addEventListener("focus", function () { select(t); });
    });
    inputs.forEach(function (i) {
      i.addEventListener("input", function () { if (current === i) { slider.value = i.value || 0; out.textContent = slider.value; } recalc(); });
    });
    if (slider) {
      slider.addEventListener("input", function () {
        out.textContent = slider.value; if (current && !current.disabled) { current.value = slider.value; recalc(); }
      });
    }
    recalc();
    var first = wrap.querySelector(".sk"); if (first) { select(first); }
  }

  // ------------------------------------------------------------ v0.3.1: searchable pickers
  // <select class="combo"> -> text box + filtered list. Matches every typed word as a substring of
  // the option text, its data-k keys (codes, types) or its value. Keyboard: Up/Down, Enter, Esc.
  var MAXSHOW = 500;
  var enhance = function (sel) {
    if (sel.dataset.enhanced) { return; }
    sel.dataset.enhanced = "1";
    var opts = Array.prototype.map.call(sel.options, function (o) {
      return { v: o.value, t: o.text, m: o.dataset.meta || "", dis: o.disabled,
               key: (o.text + " " + (o.dataset.k || "") + " " + o.value + " " + (o.dataset.meta || "")).toLowerCase() };
    });
    var wrap = document.createElement("div"); wrap.className = "cb";
    var input = document.createElement("input"); input.type = "text"; input.className = "cb-in";
    input.setAttribute("role", "combobox"); input.setAttribute("aria-expanded", "false"); input.setAttribute("autocomplete", "off");
    input.setAttribute("aria-label", sel.getAttribute("aria-label") || sel.name);
    input.placeholder = sel.dataset.placeholder || "Type to search…";
    var list = document.createElement("ul"); list.className = "cb-list"; list.setAttribute("role", "listbox"); list.hidden = true;
    var count = document.createElement("div"); count.className = "cb-count";
    var cur = sel.options[sel.selectedIndex];
    input.value = cur && cur.value !== "" ? cur.text : "";
    sel.parentNode.insertBefore(wrap, sel); wrap.appendChild(input); wrap.appendChild(list); wrap.appendChild(sel);
    sel.classList.add("cb-native"); sel.tabIndex = -1;
    var shown = [], hi = -1;
    var render = function () {
      var words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
      var cv = sel.value, curText = (sel.options[sel.selectedIndex] || {}).text;
      if (curText && input.value === curText) { words = []; }
      shown = opts.filter(function (o) { return words.every(function (w) { return o.key.indexOf(w) >= 0; }); });
      list.innerHTML = "";
      shown.slice(0, MAXSHOW).forEach(function (o, i) {
        var li = document.createElement("li"); li.setAttribute("role", "option"); li.dataset.i = i;
        if (o.dis) { li.className = "dis"; }
        if (o.v === cv) { li.setAttribute("aria-selected", "true"); }
        var b = document.createElement("span"); b.className = "cb-t"; b.textContent = o.t; li.appendChild(b);
        if (o.m) { var m = document.createElement("span"); m.className = "cb-m"; m.textContent = o.m; li.appendChild(m); }
        li.addEventListener("mousedown", function (e) { e.preventDefault(); choose(o); });
        list.appendChild(li);
      });
      count.textContent = shown.length > MAXSHOW ? shown.length + " matches - showing " + MAXSHOW + ", type more to narrow" : shown.length + " match" + (shown.length === 1 ? "" : "es");
      list.appendChild(count);
      hi = shown.length ? 0 : -1; mark();
    };
    var mark = function () {
      Array.prototype.forEach.call(list.querySelectorAll("li"), function (li, i) { li.classList.toggle("hi", i === hi); });
      var el = list.querySelectorAll("li")[hi]; if (el && el.scrollIntoView) { el.scrollIntoView({ block: "nearest" }); }
    };
    var open = function () { list.hidden = false; input.setAttribute("aria-expanded", "true"); render(); };
    var close = function () { list.hidden = true; input.setAttribute("aria-expanded", "false"); };
    var choose = function (o) {
      if (o.dis) { return; }
      sel.value = o.v; input.value = o.v === "" ? "" : o.t; close();
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      if (sel.dataset.autosubmit && sel.form) { sel.form.submit(); }
    };
    input.addEventListener("focus", function () { input.select(); open(); });
    input.addEventListener("input", function () { list.hidden = false; render(); });
    input.addEventListener("blur", function () {
      setTimeout(close, 120);
      var c2 = sel.options[sel.selectedIndex];
      if (input.value.trim() === "" && sel.querySelector('option[value=""]')) { sel.value = ""; sel.dispatchEvent(new Event("change", { bubbles: true })); }
      else if (c2) { input.value = c2.value === "" ? "" : c2.text; }
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); if (list.hidden) { open(); } hi = Math.min(hi + 1, Math.min(shown.length, MAXSHOW) - 1); mark(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); hi = Math.max(hi - 1, 0); mark(); }
      else if (e.key === "Enter") { if (!list.hidden && shown[hi]) { e.preventDefault(); choose(shown[hi]); } }
      else if (e.key === "Escape") { if (!list.hidden) { e.preventDefault(); e.stopPropagation(); close(); } }
    });
  };
  document.querySelectorAll("select.combo").forEach(enhance);

  // ------------------------------------------------------------ live preview of create forms
  document.querySelectorAll("form[data-preview]").forEach(function (form) {
    var box = form.querySelector("[data-preview-box]"); if (!box || !window.fetch) { return; }
    var timer = null, seq = 0;
    var run = function () {
      var my = ++seq;
      fetch(form.dataset.preview, { method: "POST", body: new FormData(form), credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (my !== seq) { return; }
          box.innerHTML = "";
          var add = function (cls, text) { var el = document.createElement("div"); el.className = cls; el.textContent = text; box.appendChild(el); };
          if (!d.ok) { add("flash error", d.error || "cannot build this item"); return; }
          add("tip-title " + d.qcls, d.title); if (d.sub) { add("tip-sub " + d.qcls, d.sub); }
          add("tip-meta", d.qname + (d.extra ? " · " + d.extra : "") + " · " + d.size);
          d.lines.forEach(function (l) { add("tip-line", l); });
          if (d.children && d.children.length) { add("tip-meta", "Sockets: " + d.children.join(", ")); }
          add("tip-meta muted", "Preview (random rolls change on each preview)");
        }).catch(function () { box.textContent = "Preview unavailable."; });
    };
    var later = function () { clearTimeout(timer); timer = setTimeout(run, 250); };
    form.addEventListener("change", later); form.addEventListener("input", later); run();
  });

  // class-skill checklist: at most data-max ticked
  document.querySelectorAll(".skillcheck").forEach(function (box) {
    var max = parseInt(box.dataset.max || "3", 10);
    var boxes = box.querySelectorAll('input[type=checkbox]');
    var upd = function () {
      var n = 0; boxes.forEach(function (b) { if (b.checked) { n++; } });
      boxes.forEach(function (b) { b.disabled = !b.checked && n >= max; });
    };
    boxes.forEach(function (b) { b.addEventListener("change", upd); }); upd();
  });

  // ------------------------------------------------------------ inventory: select, context menu, move, keys
  var root = document.getElementById("invroot");
  if (root && root.dataset.act) {
    var act = root.dataset.act, form = document.getElementById("actform"), menu = document.getElementById("ctxmenu");
    var selUid = root.dataset.sel || "", moving = null;
    var movebar = document.getElementById("movebar");
    var post = function (path, fields) {
      form.action = act + path;
      ["page", "x", "y", "sel"].forEach(function (k) { form.elements[k].value = (fields && fields[k] !== undefined) ? fields[k] : ""; });
      form.submit();
    };
    var startMove = function (uid, name) {
      moving = uid; document.getElementById("move-name").textContent = name || ("#" + uid);
      movebar.hidden = false; root.classList.add("moving");
    };
    var stopMove = function () { moving = null; movebar.hidden = true; root.classList.remove("moving"); };
    document.getElementById("move-cancel").addEventListener("click", stopMove);
    document.querySelectorAll("[data-move]").forEach(function (b) {
      b.addEventListener("click", function () { startMove(b.dataset.move, b.dataset.name); });
    });
    root.querySelectorAll(".invgrid a.cell").forEach(function (cell) {
      cell.addEventListener("click", function (e) {
        if (!moving) { return; }
        e.preventDefault();
        post(moving + "/move", { page: cell.dataset.page, x: cell.dataset.x, y: cell.dataset.y, sel: moving });
      });
    });
    var target = null;
    var hideMenu = function () { menu.hidden = true; target = null; };
    root.querySelectorAll("a.it").forEach(function (tile) {
      tile.addEventListener("click", function (e) { if (moving) { e.preventDefault(); stopMove(); } });
      tile.addEventListener("contextmenu", function (e) {
        e.preventDefault();
        target = tile;
        document.getElementById("ctx-title").textContent = tile.dataset.name || "";
        menu.querySelector('[data-act="move"]').disabled = tile.dataset.movable !== "1";
        menu.hidden = false;
        var x = Math.min(e.clientX, window.innerWidth - menu.offsetWidth - 8), y = Math.min(e.clientY, window.innerHeight - menu.offsetHeight - 8);
        menu.style.left = (x + window.scrollX) + "px"; menu.style.top = (y + window.scrollY) + "px";
        var first = menu.querySelector("button:not([disabled])"); if (first) { first.focus(); }
      });
    });
    menu.querySelectorAll("button").forEach(function (b) {
      b.addEventListener("click", function () {
        if (!target) { return; }
        var uid = target.dataset.uid, a = b.dataset.act, t = target;
        hideMenu();
        if (a === "edit") { location.href = t.getAttribute("href"); }
        else if (a === "move") { startMove(uid, t.dataset.name); }
        else if (a === "duplicate") { post(uid + "/duplicate", {}); }
        else if (a === "runeword") { location.href = "?sel=" + uid + "#rwsec"; }
        else if (a === "delete") { if (confirm("Delete " + (t.dataset.name || "this item") + " from the staging copy?")) { post(uid + "/delete", {}); } }
      });
    });
    document.addEventListener("click", function (e) { if (!menu.hidden && !menu.contains(e.target)) { hideMenu(); } });
    window.addEventListener("scroll", function () { if (!menu.hidden) { hideMenu(); } });
    document.addEventListener("keydown", function (e) {
      var tag = (e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "select" || tag === "textarea") { return; }
      var onItems = document.getElementById("tab-items");
      if (onItems && !onItems.classList.contains("on") && document.documentElement.classList.contains("js")) { return; }
      if (e.key === "Escape") {
        if (!menu.hidden) { hideMenu(); } else if (moving) { stopMove(); }
        else if (selUid) { location.href = root.dataset.base + "#items"; }
      } else if ((e.key === "Delete" || e.key === "Del") && selUid) {
        e.preventDefault();
        var t = root.querySelector('a.it[data-uid="' + selUid + '"]');
        if (confirm("Delete " + ((t && t.dataset.name) || "the selected item") + " from the staging copy?")) { post(selUid + "/delete", {}); }
      }
    });
  }
})();

/* v0.3.2: Select all / Clear all (waypoints, quests) - ticks boxes only; Apply posts the form */
document.querySelectorAll('[data-bulk]').forEach(function (b) {
  b.addEventListener('click', function () {
    var form = b.closest('form');
    if (!form) return;
    var sel = 'input[type=checkbox][data-d]';
    if (b.dataset.d !== undefined) sel += '[data-d="' + b.dataset.d + '"]';
    if (b.dataset.a !== undefined) sel += '[data-a="' + b.dataset.a + '"]';
    form.querySelectorAll(sel).forEach(function (cb) { if (!cb.disabled) cb.checked = b.dataset.on === '1'; });
    form.classList.add('dirty');
  });
});

/* v0.3.2: affix value sliders mirror their select (values limited to the affix range) */
document.querySelectorAll('input.affslider').forEach(function (r) {
  var form = r.closest('form'), sel = form && form.querySelector('select[name="' + r.dataset.for + '"]');
  if (!sel) return;
  r.addEventListener('input', function () { sel.value = r.value; sel.dispatchEvent(new Event('change', {bubbles: true})); });
  sel.addEventListener('change', function () { r.value = sel.value; });
});

// v0.3.2: weapon-set I/II tabs on the paper doll (display only; the save keeps both sets)
document.querySelectorAll(".d2doll .wst").forEach(function (b) {
  b.addEventListener("click", function () {
    var doll = b.closest(".d2doll"), ws = b.getAttribute("data-ws");
    doll.setAttribute("data-ws", ws);
    doll.querySelectorAll(".wst").forEach(function (o) { o.classList.toggle("on", o.getAttribute("data-ws") === ws); });
  });
});

// v0.3.2: game-style hover tooltip built from the hidden .tipsrc inside each tile
(function () {
  var tip = null;
  function hide() { if (tip) { tip.remove(); tip = null; } }
  function place(e) {
    if (!tip) return;
    var w = tip.offsetWidth, h = tip.offsetHeight, x = e.clientX + 16, y = e.clientY - h - 12;
    if (x + w > window.innerWidth - 6) x = e.clientX - w - 16;
    if (y < 6) y = e.clientY + 18;
    tip.style.left = Math.max(6, x) + "px"; tip.style.top = Math.max(6, y) + "px";
  }
  document.querySelectorAll(".it").forEach(function (t) {
    var src = t.querySelector(".tipsrc");
    if (!src) return;
    t.addEventListener("mouseenter", function (e) {
      hide();
      var m = document.getElementById("ctxmenu");
      if (m && !m.hidden) return;
      tip = document.createElement("div");
      tip.className = "d2tip"; tip.setAttribute("role", "tooltip");
      tip.innerHTML = src.innerHTML;
      document.body.appendChild(tip); place(e);
    });
    t.addEventListener("mousemove", place);
    t.addEventListener("mouseleave", hide);
    t.addEventListener("contextmenu", hide);
    t.addEventListener("mousedown", hide);
  });
  window.addEventListener("scroll", hide, true);
})();
