/* Landing page hero: an animated background of atoms and bonds (a drifting "crystal" network).
 *
 * Draws on <canvas class="msp-hero-canvas"> inside the hero (frontend/pages/landing.py). Dash renders pages
 * client-side, so a MutationObserver starts each canvas when it appears; the loop stops when the canvas
 * leaves the page, pauses while the hero is off-screen or the tab is hidden, and draws a single still frame
 * when the user prefers reduced motion.
 */
(function () {
  "use strict";

  var SPECIES = [                       // [fill, glow] of the two atom kinds
    ["rgba(138, 230, 255, 0.95)", "rgba(138, 230, 255, 0.35)"],
    ["rgba(255, 196, 120, 0.95)", "rgba(255, 170, 90, 0.30)"],
  ];
  var BOND = 150;                       // px: atoms closer than this are bonded
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)");

  function start(canvas) {
    if (canvas.dataset.started) return;
    canvas.dataset.started = "1";
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    var atoms = [], width = 0, height = 0, dpr = 1, visible = true, frame = null, last = 0;
    var pointer = { x: -1e4, y: -1e4 };

    function populate() {
      var n = Math.max(24, Math.min(110, Math.round((width * height) / 15000)));
      atoms = [];
      for (var i = 0; i < n; i++) {
        var speed = 6 + Math.random() * 14;                 // px per second
        var angle = Math.random() * Math.PI * 2;
        atoms.push({
          x: Math.random() * width, y: Math.random() * height,
          vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed,
          r: 1.6 + Math.random() * 2.4, kind: Math.random() < 0.72 ? 0 : 1,
          phase: Math.random() * Math.PI * 2,
        });
      }
    }

    function resize() {
      var rect = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(1, rect.width); height = Math.max(1, rect.height);
      canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      populate();
      draw(0);
    }

    function step(dt) {
      for (var i = 0; i < atoms.length; i++) {
        var a = atoms[i];
        a.x += a.vx * dt; a.y += a.vy * dt; a.phase += dt * 1.6;
        if (a.x < -20) a.x = width + 20; else if (a.x > width + 20) a.x = -20;
        if (a.y < -20) a.y = height + 20; else if (a.y > height + 20) a.y = -20;
      }
    }

    function draw(t) {
      ctx.clearRect(0, 0, width, height);
      var i, j, a, b, dx, dy, d2, alpha, max2 = BOND * BOND;
      ctx.lineWidth = 1;
      for (i = 0; i < atoms.length; i++) {               // bonds, fading with distance
        a = atoms[i];
        for (j = i + 1; j < atoms.length; j++) {
          b = atoms[j]; dx = a.x - b.x; dy = a.y - b.y; d2 = dx * dx + dy * dy;
          if (d2 > max2) continue;
          alpha = (1 - Math.sqrt(d2) / BOND) * 0.45;
          ctx.strokeStyle = "rgba(170, 225, 255," + alpha.toFixed(3) + ")";
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        }
        dx = a.x - pointer.x; dy = a.y - pointer.y;      // bonds to the pointer: the user "probes" the lattice
        d2 = dx * dx + dy * dy;
        if (d2 < max2 * 1.4) {
          alpha = (1 - Math.sqrt(d2) / (BOND * 1.18)) * 0.6;
          if (alpha > 0) {
            ctx.strokeStyle = "rgba(255, 255, 255," + alpha.toFixed(3) + ")";
            ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(pointer.x, pointer.y); ctx.stroke();
          }
        }
      }
      for (i = 0; i < atoms.length; i++) {               // atoms with a soft, breathing glow
        a = atoms[i];
        var s = SPECIES[a.kind], glow = a.r * (3.2 + Math.sin(a.phase) * 0.8);
        ctx.fillStyle = s[1];
        ctx.beginPath(); ctx.arc(a.x, a.y, glow, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = s[0];
        ctx.beginPath(); ctx.arc(a.x, a.y, a.r, 0, Math.PI * 2); ctx.fill();
      }
    }

    function loop(now) {
      frame = null;
      if (!canvas.isConnected) { stop(); return; }
      var dt = last ? Math.min((now - last) / 1000, 0.05) : 0;
      last = now;
      step(dt); draw(now);
      schedule();
    }

    function schedule() {
      if (frame === null && visible && !document.hidden && !(reduceMotion && reduceMotion.matches)) {
        frame = requestAnimationFrame(loop);
      }
    }

    function pause() { if (frame !== null) { cancelAnimationFrame(frame); frame = null; } last = 0; }

    var hero = canvas.closest(".msp-hero") || canvas.parentElement;
    function onMove(e) { var r = canvas.getBoundingClientRect(); pointer.x = e.clientX - r.left; pointer.y = e.clientY - r.top; }
    function onLeave() { pointer.x = pointer.y = -1e4; }
    function onVisibility() { if (document.hidden) pause(); else schedule(); }
    hero.addEventListener("pointermove", onMove);
    hero.addEventListener("pointerleave", onLeave);
    document.addEventListener("visibilitychange", onVisibility);

    var resizeObserver = window.ResizeObserver ? new ResizeObserver(resize) : null;
    if (resizeObserver) resizeObserver.observe(canvas); else window.addEventListener("resize", resize);
    var io = window.IntersectionObserver ? new IntersectionObserver(function (entries) {
      visible = entries[0].isIntersecting;
      if (visible) schedule(); else pause();
    }) : null;
    if (io) io.observe(canvas);
    if (reduceMotion && reduceMotion.addEventListener) {
      reduceMotion.addEventListener("change", function () { if (reduceMotion.matches) { pause(); draw(0); } else schedule(); });
    }

    function stop() {
      pause();
      hero.removeEventListener("pointermove", onMove);
      hero.removeEventListener("pointerleave", onLeave);
      document.removeEventListener("visibilitychange", onVisibility);
      if (resizeObserver) resizeObserver.disconnect(); else window.removeEventListener("resize", resize);
      if (io) io.disconnect();
    }

    resize();
    schedule();
  }

  function scan() {
    var canvases = document.querySelectorAll("canvas.msp-hero-canvas:not([data-started])");
    for (var i = 0; i < canvases.length; i++) start(canvases[i]);
  }

  var scanPending = false;
  function scheduleScan() {                // at most one scan per frame, however busy the page is
    if (scanPending) return;
    scanPending = true;
    requestAnimationFrame(function () { scanPending = false; scan(); });
  }

  function init() {
    scan();
    new MutationObserver(scheduleScan).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
