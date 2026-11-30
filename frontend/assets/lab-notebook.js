/* =====================================================================================
   Python Lab notebook client (pages/lab.py; design: Python Lab.png).

   The page renders an empty <div id="lab-notebook" data-notebook-id="..."> and a toolbar; this script
   owns everything inside the notebook: Monaco editors (assets/vendor/monaco, loaded on demand), the
   cells and their outputs, and a WebSocket to the backend (Django Channels), which relays the
   notebook's IPython kernel on the Jupyter Server.

   Messages: see backend/apps/pylab/consumers.py. Outputs are nbformat outputs, so the notebook stays in
   .ipynb form; "Save" (or Ctrl/Cmd+S) sends it back and the server writes the .ipynb file.
   Nothing is saved automatically: unsaved changes are shown and leaving the page asks first.
   ===================================================================================== */
(function () {
  "use strict";

  var MONACO_BASE = "/assets/vendor/monaco/vs";
  var monacoReady = null;
  var current = null;                  // the open notebook (one at a time)

  // --- Monaco, loaded once ------------------------------------------------------------------
  function loadMonaco() {
    if (monacoReady) return monacoReady;
    monacoReady = new Promise(function (resolve, reject) {
      if (window.monaco) { resolve(window.monaco); return; }
      var script = document.createElement("script");
      script.src = MONACO_BASE + "/loader.js";
      script.onload = function () {
        window.require.config({ paths: { vs: MONACO_BASE } });
        window.require(["vs/editor/editor.main"], function () { resolve(window.monaco); }, reject);
      };
      script.onerror = reject;
      document.head.appendChild(script);
    });
    return monacoReady;
  }

  function isDark() { return document.documentElement.getAttribute("data-bs-theme") === "dark"; }
  function themeName() { return isDark() ? "vs-dark" : "vs"; }

  // --- small helpers -----------------------------------------------------------------------
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
  function joinSource(s) { return Array.isArray(s) ? s.join("") : (s || ""); }
  function stripAnsi(s) { return String(s || "").replace(/\u001b\[[0-9;]*[A-Za-z]/g, ""); }
  function newId() { return Math.random().toString(16).slice(2, 14); }
  function escapeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // A small, safe Markdown renderer (headings, paragraphs, lists, code, emphasis, links). The text is
  // escaped first, so no HTML from the notebook reaches the page.
  function renderMarkdown(src) {
    var lines = escapeHtml(src || "").split("\n"), html = [], list = null, para = [], code = null;
    function inline(t) {
      return t.replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>")
        .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    }
    function flushPara() { if (para.length) { html.push("<p>" + inline(para.join(" ")) + "</p>"); para = []; } }
    function flushList() { if (list) { html.push("</" + list + ">"); list = null; } }
    lines.forEach(function (line) {
      if (code !== null) {
        if (/^```/.test(line)) { html.push("<pre><code>" + code.join("\n") + "</code></pre>"); code = null; }
        else code.push(line);
        return;
      }
      var m;
      if (/^```/.test(line)) { flushPara(); flushList(); code = []; }
      else if ((m = line.match(/^(#{1,6})\s+(.*)$/))) {
        flushPara(); flushList(); html.push("<h" + m[1].length + ">" + inline(m[2]) + "</h" + m[1].length + ">");
      } else if ((m = line.match(/^\s*[-*]\s+(.*)$/)) || (m = line.match(/^\s*\d+\.\s+(.*)$/))) {
        flushPara();
        var kind = /^\s*\d+\./.test(line) ? "ol" : "ul";
        if (list !== kind) { flushList(); html.push("<" + kind + ">"); list = kind; }
        html.push("<li>" + inline(m[1]) + "</li>");
      } else if (!line.trim()) { flushPara(); flushList(); }
      else { flushList(); para.push(line); }
    });
    if (code !== null) html.push("<pre><code>" + code.join("\n") + "</code></pre>");
    flushPara(); flushList();
    return html.join("");
  }

  // --- outputs -----------------------------------------------------------------------------
  function htmlFrame(markup) {
    // Rich HTML (e.g. pandas tables) in a sandboxed frame: no scripts run, nothing reaches the page.
    var frame = el("iframe", "msp-lab-html");
    frame.setAttribute("sandbox", "allow-same-origin");
    frame.setAttribute("referrerpolicy", "no-referrer");
    // colours of the current theme (the frame is its own document, so the page's CSS does not reach it)
    var css = getComputedStyle(document.documentElement);
    function v(name, fallback) { return (css.getPropertyValue(name) || "").trim() || fallback; }
    var text = v("--msp-text", "#1f231f"), line = v("--msp-border", "#e0dfd5"), head = v("--msp-subtle", "#f1f1f3"),
        surface = v("--msp-surface", "#ffffff");
    frame.srcdoc = "<!doctype html><html><head><meta charset='utf-8'><style>" +
      ":root{color-scheme:" + (isDark() ? "dark" : "light") + ";}" +
      "html,body{margin:0;background:" + surface + ";color:" + text + ";font:13px/1.45 'JetBrains Mono',ui-monospace,Consolas,monospace;}" +
      "table{border-collapse:collapse;border:1px solid " + line + ";}th,td{padding:4px 10px;border:1px solid " + line + ";text-align:right;}" +
      "thead th{background:" + head + ";}" +
      "</style></head><body>" + markup + "</body></html>";
    frame.onload = function () {
      try { frame.style.height = Math.min(frame.contentDocument.documentElement.scrollHeight + 4, 600) + "px"; }
      catch (e) { frame.style.height = "300px"; }
    };
    return frame;
  }

  function renderOutput(o) {
    var t = o.output_type;
    if (t === "stream") {
      return el("pre", "msp-lab-stream" + (o.name === "stderr" ? " err" : ""), stripAnsi(joinSource(o.text)));
    }
    if (t === "error") {
      var pre = el("pre", "msp-lab-error");
      pre.appendChild(el("strong", null, (o.ename || "Error") + ": " + stripAnsi(o.evalue || "")));
      var tb = (o.traceback || []).map(stripAnsi).join("\n");
      if (tb) pre.appendChild(document.createTextNode("\n" + tb));
      return pre;
    }
    var data = o.data || {};
    if (data["image/png"] || data["image/jpeg"]) {
      var type = data["image/png"] ? "image/png" : "image/jpeg", img = el("img", "msp-lab-img");
      img.src = "data:" + type + ";base64," + joinSource(data[type]).replace(/\s/g, "");
      img.alt = "figure";
      return img;
    }
    if (data["image/svg+xml"]) {
      var svg = el("img", "msp-lab-img");       // as an image: scripts inside the SVG never run
      svg.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(joinSource(data["image/svg+xml"]));
      return svg;
    }
    if (data["text/html"]) return htmlFrame(joinSource(data["text/html"]));
    if (data["text/markdown"]) {
      var md = el("div", "msp-lab-md");
      md.innerHTML = renderMarkdown(joinSource(data["text/markdown"]));
      return md;
    }
    if (data["application/json"]) return el("pre", "msp-lab-text", JSON.stringify(data["application/json"], null, 2));
    if (data["text/latex"]) return el("pre", "msp-lab-text", joinSource(data["text/latex"]));
    if (data["text/plain"] !== undefined) return el("pre", "msp-lab-text", stripAnsi(joinSource(data["text/plain"])));
    return null;
  }

  // --- the notebook ------------------------------------------------------------------------
  function Notebook(root) {
    this.root = root;
    this.id = root.getAttribute("data-notebook-id");
    this.cellsEl = root.querySelector("#lab-cells") || root;
    this.cells = [];                   // {id, type, source, outputs, count, metadata, dom..., editor}
    this.meta = {};
    this.dirty = false;
    this.loaded = false;
    this.closed = false;
    this.retries = 0;
    this.selected = null;
    var self = this;
    loadMonaco().then(function (monaco) { self.monaco = monaco; self.connect(); })
      .catch(function () { self.status("Could not load the code editor.", "dead"); });
  }

  Notebook.prototype.status = function (text, tone) {
    var node = document.getElementById("lab-kernel-state");
    if (node) { node.textContent = text; node.className = "msp-lab-dot " + (tone || "idle"); }
    var env = document.getElementById("lab-env-state");
    if (env) { env.textContent = text; env.className = "msp-lab-dot " + (tone || "idle"); }
  };

  Notebook.prototype.kernelState = function (state) {
    var map = { idle: ["Ready", "ok"], busy: ["Busy", "busy"], starting: ["Starting…", "busy"],
                restarting: ["Restarting…", "busy"], dead: ["Disconnected", "dead"] };
    var s = map[state] || [state || "Unknown", "idle"];
    this.status(s[0], s[1]);
  };

  Notebook.prototype.setDirty = function (dirty) {
    this.dirty = dirty;
    var node = document.getElementById("lab-saved");
    if (node) {
      node.textContent = dirty ? "● Unsaved changes" : (this.savedAt ? "All changes saved · " + this.savedAt : "All changes saved");
      node.className = "msp-lab-saved ms-auto" + (dirty ? " dirty" : "");
    }
    var btn = document.getElementById("lab-save");
    if (btn) btn.classList.toggle("dirty", dirty);
  };

  // --- WebSocket ------------------------------------------------------------------------------
  Notebook.prototype.connect = function () {
    var self = this;
    if (self.closed) return;
    fetch("/pylab-ws/ticket/" + encodeURIComponent(self.id), { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("ticket " + r.status); return r.json(); })
      .then(function (t) {
        var base = t.ws_base || ((location.protocol === "https:" ? "wss://" : "ws://") + location.host);
        var ws = new WebSocket(base + t.path + "?ticket=" + encodeURIComponent(t.ticket));
        self.ws = ws;
        ws.onopen = function () {
          self.retries = 0;
          self.pinger = setInterval(function () { self.send({ type: "ping" }); }, 25000);
        };
        ws.onmessage = function (e) { self.onMessage(JSON.parse(e.data)); };
        ws.onclose = function (e) {
          clearInterval(self.pinger);
          if (self.closed) return;
          if (e.code === 4403 || e.code === 4404) { self.status("Not available", "dead"); return; }
          self.status("Reconnecting…", "busy");
          self.retries += 1;
          setTimeout(function () { self.connect(); }, Math.min(1000 * Math.pow(2, self.retries), 15000));
        };
      })
      .catch(function () {
        self.status("Reconnecting…", "busy");
        self.retries += 1;
        setTimeout(function () { self.connect(); }, Math.min(1000 * Math.pow(2, self.retries), 15000));
      });
  };

  Notebook.prototype.send = function (msg) {
    if (this.ws && this.ws.readyState === 1) { this.ws.send(JSON.stringify(msg)); return true; }
    return false;
  };

  Notebook.prototype.onMessage = function (m) {
    var cell = m.cell_id ? this.find(m.cell_id) : null;
    switch (m.type) {
      case "notebook":
        if (!this.loaded) { this.load(m.notebook); this.loaded = true; }   // reconnects keep local edits
        break;
      case "kernel":
        this.kernelState(m.state);
        if (m.state === "restarting") this.cells.forEach(function (c) { if (c.queued) { c.queued = false; c.paint(); } });
        break;
      case "execute_input":
        if (cell) { cell.count = m.execution_count; cell.paint(); }
        break;
      case "output":
        if (cell) cell.addOutput(m.output);
        this.setDirty(true);
        break;
      case "clear":
        if (cell) { if (m.wait) cell.clearPending = true; else cell.clearOutputs(); }
        break;
      case "done":
        if (cell) { cell.queued = false; if (m.execution_count) cell.count = m.execution_count; cell.paint(); }
        this.updateFooter();
        break;
      case "saved":
        var d = new Date();
        this.savedAt = ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2);
        this.setDirty(false);
        break;
      case "error":
        this.alert(m.message);
        if (m.context === "save") this.setDirty(true);
        break;
    }
  };

  Notebook.prototype.alert = function (text) {
    var box = document.getElementById("lab-js-alert");
    if (!box) return;
    box.textContent = text;
    box.style.display = text ? "block" : "none";
    clearTimeout(this.alertTimer);
    if (text) this.alertTimer = setTimeout(function () { box.style.display = "none"; }, 8000);
  };

  // --- cells ------------------------------------------------------------------------------
  Notebook.prototype.load = function (nb) {
    var self = this;
    this.meta = { metadata: nb.metadata || {}, nbformat_minor: nb.nbformat_minor || 5 };
    this.cellsEl.innerHTML = "";
    this.cells = [];
    (nb.cells || []).forEach(function (c) {
      if (c.cell_type !== "code" && c.cell_type !== "markdown") return;   // raw cells are kept out of the editor
      self.insert({ id: c.id || newId(), type: c.cell_type, source: joinSource(c.source),
                    outputs: c.outputs || [], count: c.execution_count || null, metadata: c.metadata || {} });
    });
    if (!this.cells.length) this.insert({ type: "code" });
    this.setDirty(false);
    this.updateFooter();
  };

  Notebook.prototype.find = function (id) {
    for (var i = 0; i < this.cells.length; i++) if (this.cells[i].id === id) return this.cells[i];
    return null;
  };

  Notebook.prototype.insert = function (spec, after) {
    var cell = new Cell(this, spec);
    var index = after ? this.cells.indexOf(after) + 1 : this.cells.length;
    this.cells.splice(index, 0, cell);
    var next = this.cells[index + 1];
    this.cellsEl.insertBefore(cell.dom, next ? next.dom : null);
    cell.mount();
    return cell;
  };

  Notebook.prototype.remove = function (cell) {
    var i = this.cells.indexOf(cell);
    if (i < 0) return;
    cell.dispose();
    this.cells.splice(i, 1);
    if (!this.cells.length) this.insert({ type: "code" });
    this.setDirty(true);
    this.updateFooter();
  };

  Notebook.prototype.move = function (cell, delta) {
    var i = this.cells.indexOf(cell), j = i + delta;
    if (i < 0 || j < 0 || j >= this.cells.length) return;
    this.cells.splice(i, 1);
    this.cells.splice(j, 0, cell);
    var ref = this.cells[j + 1];
    this.cellsEl.insertBefore(cell.dom, ref ? ref.dom : null);
    cell.layout();
    this.setDirty(true);
  };

  Notebook.prototype.run = function (cell) {
    if (cell.type === "markdown") { cell.render(); return true; }
    if (!this.send({ type: "execute", cell_id: cell.id, code: cell.value() })) {
      this.alert("Not connected to the kernel yet; try again in a moment.");
      return false;
    }
    cell.clearOutputs();
    cell.queued = true;
    cell.paint();
    this.setDirty(true);
    return true;
  };

  Notebook.prototype.runAll = function () {
    var self = this;
    for (var i = 0; i < this.cells.length; i++) if (!self.run(self.cells[i])) break;
  };

  Notebook.prototype.save = function () {
    var cells = this.cells.map(function (c) {
      var out = { cell_type: c.type, id: c.id, metadata: c.metadata || {}, source: c.value() };
      if (c.type === "code") { out.outputs = c.outputs; out.execution_count = c.count || null; }
      return out;
    });
    var nb = { nbformat: 4, nbformat_minor: this.meta.nbformat_minor, metadata: this.meta.metadata, cells: cells };
    if (!this.send({ type: "save", notebook: nb })) { this.alert("Not connected: the notebook was not saved."); return; }
    var node = document.getElementById("lab-saved");
    if (node) node.textContent = "Saving…";
  };

  Notebook.prototype.updateFooter = function () {
    var n = this.cells.filter(function (c) { return c.type === "code" && c.count; }).length;
    var node = document.getElementById("lab-executed");
    if (node) node.textContent = n ? "✓ " + n + " cell" + (n === 1 ? "" : "s") + " executed" : "";
  };

  Notebook.prototype.applyTheme = function () {
    if (this.monaco) this.monaco.editor.setTheme(themeName());
  };

  Notebook.prototype.close = function () {
    this.closed = true;
    clearInterval(this.pinger);
    if (this.ws) try { this.ws.close(); } catch (e) { /* already closed */ }
    this.cells.forEach(function (c) { c.dispose(); });
  };

  // --- one cell ----------------------------------------------------------------------------
  function Cell(nb, spec) {
    this.nb = nb;
    this.id = spec.id || newId();
    this.type = spec.type || "code";
    this.source = spec.source || "";
    this.outputs = spec.outputs || [];
    this.count = spec.count || null;
    this.metadata = spec.metadata || {};
    this.queued = false;
    this.editing = this.type === "code" || !this.source.trim();
    this.dom = el("div", "msp-lab-cell" + (this.type === "markdown" ? " markdown" : ""));
    this.prompt = el("div", "msp-lab-prompt");
    this.body = el("div", "msp-lab-body");
    this.editorBox = el("div", "msp-lab-editor");
    this.mdView = el("div", "msp-lab-md");
    this.outEl = el("div", "msp-lab-outputs");
    this.tools = this.makeTools();
    var input = el("div", "msp-lab-input");
    input.appendChild(this.editorBox);
    input.appendChild(this.mdView);
    input.appendChild(this.tools);
    this.body.appendChild(input);
    this.body.appendChild(this.outEl);
    this.dom.appendChild(this.prompt);
    this.dom.appendChild(this.body);
    var self = this;
    this.mdView.addEventListener("dblclick", function () { self.edit(); });
  }

  Cell.prototype.makeTools = function () {
    var self = this, box = el("div", "msp-lab-tools");
    function tool(label, title, fn) {
      var b = el("button", "msp-lab-tool", label);
      b.type = "button";
      b.title = title;
      b.addEventListener("click", function (e) { e.preventDefault(); fn(); });
      box.appendChild(b);
    }
    tool("▷", "Run (Shift+Enter)", function () { self.nb.run(self); });
    if (this.type === "markdown") tool("✎", "Edit", function () { self.edit(); });
    tool("↑", "Move up", function () { self.nb.move(self, -1); });
    tool("↓", "Move down", function () { self.nb.move(self, 1); });
    tool("×", "Delete cell", function () { self.nb.remove(self); });
    return box;
  };

  Cell.prototype.mount = function () {
    var self = this, monaco = this.nb.monaco;
    this.editor = monaco.editor.create(this.editorBox, {
      value: this.source, language: this.type === "code" ? "python" : "markdown", theme: themeName(),
      minimap: { enabled: false }, scrollBeyondLastLine: false, automaticLayout: true, fontSize: 13,
      fontFamily: "'JetBrains Mono', ui-monospace, Consolas, monospace", lineNumbers: "off",
      glyphMargin: false, folding: false, renderLineHighlight: "none", overviewRulerLanes: 0,
      scrollbar: { vertical: "hidden", horizontal: "auto", alwaysConsumeMouseWheel: false },
      wordWrap: this.type === "markdown" ? "on" : "off", tabSize: 4, padding: { top: 10, bottom: 10 },
      lineDecorationsWidth: 8, fixedOverflowWidgets: true,
      // scientific text uses −, ×, Å, Γ...: do not flag them as look-alike characters; no colour swatches
      unicodeHighlight: { ambiguousCharacters: false, invisibleCharacters: false, nonBasicASCII: false },
      colorDecorators: false
    });
    this.editor.onDidContentSizeChange(function () { self.layout(); });
    this.editor.onDidChangeModelContent(function () { self.nb.setDirty(true); });
    this.editor.onDidFocusEditorText(function () { self.nb.selected = self; });
    this.editor.addCommand(monaco.KeyMod.Shift | monaco.KeyCode.Enter, function () {
      if (!self.nb.run(self)) return;
      var i = self.nb.cells.indexOf(self), next = self.nb.cells[i + 1] || self.nb.insert({ type: "code" }, self);
      if (next.editor && next.editing) next.editor.focus();
    });
    this.editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, function () { self.nb.run(self); });
    this.editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, function () { self.nb.save(); });
    this.outputs.forEach(function (o) { self.appendOutput(o); });
    this.paint();
    this.layout();
  };

  Cell.prototype.layout = function () {
    if (!this.editor) return;
    var h = Math.max(48, Math.min(this.editor.getContentHeight(), 640));
    this.editorBox.style.height = h + "px";
    this.editor.layout();
  };

  Cell.prototype.value = function () { return this.editor ? this.editor.getValue() : this.source; };

  Cell.prototype.paint = function () {
    var markdown = this.type === "markdown";
    this.prompt.textContent = markdown ? "" : (this.queued ? "[*]:" : "[" + (this.count || " ") + "]:");
    this.dom.classList.toggle("queued", this.queued);
    var showEditor = !markdown || this.editing;
    this.editorBox.style.display = showEditor ? "" : "none";
    this.mdView.style.display = showEditor ? "none" : "";
    if (!showEditor) this.mdView.innerHTML = renderMarkdown(this.value());
    if (showEditor) this.layout();
  };

  Cell.prototype.render = function () { this.editing = false; this.paint(); };
  Cell.prototype.edit = function () {
    this.editing = true;
    this.paint();
    if (this.editor) this.editor.focus();
  };

  Cell.prototype.clearOutputs = function () {
    this.outputs = [];
    this.outEl.innerHTML = "";
    this.clearPending = false;
  };

  Cell.prototype.addOutput = function (o) {
    if (this.clearPending) this.clearOutputs();
    var last = this.outputs[this.outputs.length - 1];
    if (o.output_type === "stream" && last && last.output_type === "stream" && last.name === o.name) {
      last.text = joinSource(last.text) + joinSource(o.text);        // one block per stream, like Jupyter
      var node = this.outEl.lastChild;
      if (node) node.textContent = stripAnsi(last.text);
      return;
    }
    this.outputs.push(o);
    this.appendOutput(o);
  };

  Cell.prototype.appendOutput = function (o) {
    var node = renderOutput(o);
    if (node) this.outEl.appendChild(node);
  };

  Cell.prototype.dispose = function () {
    if (this.editor) { this.editor.dispose(); this.editor = null; }
    if (this.dom.parentNode) this.dom.parentNode.removeChild(this.dom);
  };

  // --- wiring: the toolbar, keys, leaving with unsaved changes, theme ----------------------------
  document.addEventListener("click", function (e) {
    var nb = current;
    if (!nb) return;
    var target = e.target.closest ? e.target.closest("button, a") : null;
    if (!target) return;
    switch (target.id) {
      case "lab-run-all": nb.runAll(); return;
      case "lab-add-code": var c = nb.insert({ type: "code" }, nb.selected); nb.setDirty(true); c.editor.focus(); return;
      case "lab-add-md": var t = nb.insert({ type: "markdown" }, nb.selected); nb.setDirty(true); t.editor.focus(); return;
      case "lab-interrupt": nb.send({ type: "interrupt" }); return;
      case "lab-restart":
        if (window.confirm("Restart the kernel? All variables are cleared.")) nb.send({ type: "restart" });
        return;
      case "lab-save": nb.save(); return;
    }
    // in-app links (tabs, files, the sidebar) leave the notebook: ask first when there are unsaved changes
    if (target.tagName === "A" && nb.dirty && target.getAttribute("href") && !target.target &&
        !window.confirm("You have unsaved changes in this notebook. Leave without saving?")) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);

  document.addEventListener("keydown", function (e) {
    if (current && (e.ctrlKey || e.metaKey) && (e.key === "s" || e.key === "S")) { e.preventDefault(); current.save(); }
  });

  window.addEventListener("beforeunload", function (e) {
    if (current && current.dirty) { e.preventDefault(); e.returnValue = ""; }
  });

  new MutationObserver(function () { if (current) current.applyTheme(); })
    .observe(document.documentElement, { attributes: true, attributeFilter: ["data-bs-theme"] });

  // Dash renders pages client-side: start a notebook when its container appears, stop it when it goes.
  function sync() {
    var root = document.getElementById("lab-notebook");
    var id = root && root.getAttribute("data-notebook-id");
    if (current && (!root || current.root !== root || current.id !== id)) { current.close(); current = null; }
    if (root && id && !current) current = new Notebook(root);
  }
  new MutationObserver(sync).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener("DOMContentLoaded", sync);
})();
