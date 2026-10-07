/* Fulfillment Digital Twin — project site. Data: data/summary.json (written by `warehouse-twin report`). */
(() => {
  "use strict";

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const palette = () => ({
    ink: css("--ink"), ink2: css("--ink-2"), ink3: css("--ink-3"), line: css("--line"),
    surface: css("--surface"), surface2: css("--surface-2"), bg: css("--bg"),
    blue: css("--blue"), orange: css("--orange"), aqua: css("--aqua"), good: css("--good"), bad: css("--bad"),
  });
  let C = palette();
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
  };
  const usd = (v) => "$" + Math.round(v).toLocaleString("en-US");
  const pct = (v, d = 1) => (v * 100).toFixed(d) + "%";

  /* ---------------- Theme & audience ---------------- */
  const rerenders = [];
  const savedTheme = store.get("theme");
  if (savedTheme) document.documentElement.dataset.theme = savedTheme;
  $("#theme").addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme
      ? document.documentElement.dataset.theme === "dark"
      : window.matchMedia("(prefers-color-scheme: dark)").matches;
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    store.set("theme", next);
    C = palette();
    rerenders.forEach((fn) => fn());
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    C = palette();
    rerenders.forEach((fn) => fn());
  });

  const setAudience = (aud) => {
    document.body.dataset.audience = aud;
    $$("[data-audience]", $(".nav")).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.audience === aud)));
    store.set("audience", aud);
  };
  $$(".nav [data-audience]").forEach((b) => b.addEventListener("click", () => setAudience(b.dataset.audience)));
  const params = new URLSearchParams(location.search);
  setAudience(params.get("view") === "tech" ? "tech" : store.get("audience") || "plain");

  /* ---------------- Scroll chrome ---------------- */
  const nav = $("#nav");
  const progress = $("#progress");
  const sections = $$("main section[id]");
  const links = $$(".nav-links a");
  const onScroll = () => {
    const y = window.scrollY;
    nav.classList.toggle("scrolled", y > 8);
    const h = document.documentElement.scrollHeight - innerHeight;
    progress.style.width = (h > 0 ? (y / h) * 100 : 0) + "%";
    let current = "";
    sections.forEach((s) => { if (s.offsetTop - 120 <= y) current = s.id; });
    links.forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + current));
  };
  addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  /* ---------------- Reveal + count-up ---------------- */
  const onVisible = (el, fn, threshold = 0.25) => {
    if (reduceMotion || !("IntersectionObserver" in window)) { fn(); return; }
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => { if (e.isIntersecting) { fn(); io.disconnect(); } });
    }, { threshold });
    io.observe(el);
  };
  $$(".reveal").forEach((el) => onVisible(el, () => el.classList.add("in"), 0.12));

  const countUp = (el) => {
    const target = parseFloat(el.dataset.count);
    const decimals = parseInt(el.dataset.decimals || "0", 10);
    const suffix = el.dataset.suffix || "";
    const fmt = (v) => (v < 0 ? "−" : "") + Math.abs(v).toFixed(decimals) + suffix;
    if (reduceMotion) { el.textContent = fmt(target); return; }
    const t0 = performance.now();
    const dur = 1400;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur);
      el.textContent = fmt(target * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  $$("[data-count]").forEach((el) => onVisible(el, () => countUp(el), 0.5));

  /* ---------------- Tooltip ---------------- */
  const tip = $("#tip");
  const showTip = (event, html) => {
    tip.innerHTML = html;
    tip.style.opacity = 1;
    const pad = 14;
    const r = tip.getBoundingClientRect();
    let x = event.clientX + pad;
    let y = event.clientY + pad;
    if (x + r.width > innerWidth - 8) x = event.clientX - r.width - pad;
    if (y + r.height > innerHeight - 8) y = event.clientY - r.height - pad;
    tip.style.left = x + "px";
    tip.style.top = y + "px";
  };
  const hideTip = () => { tip.style.opacity = 0; };
  const row = (k, v) => `<div class="row"><span>${k}</span><span>${v}</span></div>`;

  /* =========================================================
     HERO: animated warehouse shift (illustrative)
     ========================================================= */
  function heroSim() {
    const canvas = $("#floor");
    const ctx = canvas.getContext("2d");
    const W = 100, H = 90; // world units (content spans 0–80; bottom band holds the legend)
    let scale = 1, dpr = 1;
    const resize = () => {
      dpr = Math.min(2, devicePixelRatio || 1);
      const r = canvas.getBoundingClientRect();
      canvas.width = r.width * dpr;
      canvas.height = r.height * dpr;
      scale = Math.min(canvas.width / W, canvas.height / H);
    };
    resize();
    addEventListener("resize", resize);

    const rng = (() => { let s = 7; return () => ((s = (s * 16807) % 2147483647) / 2147483647); })();
    const zoneX = (z) => 26 + (z % 6) * 9;
    const rackY = (z) => (z < 6 ? 15 : 44);
    const faceY = (z) => (z < 6 ? 34 : 41);
    const AISLE = 37.5, CORRIDOR = 68, DEPOT = { x: 18, y: 68 };
    const STATIONS = [22, 36, 50].map((y) => ({ x: 88, y, busy: null, t: 0 }));
    const hours = [0.07, 0.09, 0.13, 0.16, 0.17, 0.15, 0.13, 0.1];
    const SHIFT_SECONDS = 48;
    const ORDERS_PER_SHIFT = 130;
    const pickers = Array.from({ length: 6 }, (_, i) => ({ x: DEPOT.x + (i % 3) * 2.2, y: DEPOT.y + 3 + Math.floor(i / 3) * 2.2, path: [], wait: 0, batch: null, idle: true, home: { x: DEPOT.x + (i % 3) * 2.2, y: DEPOT.y + 3 + Math.floor(i / 3) * 2.2 } }));
    let orders = [], pending = [], conveyor = [], packQueue = [], flying = [], flashes = [];
    let simT = 0, waveT = 0, shipped = 0, arrivalAcc = 0, last = performance.now(), running = true;

    const pathTo = (from, zones) => {
      // nearest-neighbour tour, mirroring the simulator's routing rule
      const pts = [{ x: from.x, y: AISLE }];
      let cur = { c: 0, r: 0 };
      const left = [...new Set(zones)];
      while (left.length) {
        left.sort((a, b) => (Math.abs(a % 6 + 1 - cur.c) + Math.abs(Math.floor(a / 6) - cur.r)) - (Math.abs(b % 6 + 1 - cur.c) + Math.abs(Math.floor(b / 6) - cur.r)));
        const z = left.shift();
        cur = { c: z % 6 + 1, r: Math.floor(z / 6) };
        pts.push({ x: zoneX(z) + 3, y: AISLE }, { x: zoneX(z) + 3, y: faceY(z), pick: z }, { x: zoneX(z) + 3, y: AISLE });
      }
      pts.push({ x: DEPOT.x, y: AISLE }, { x: DEPOT.x, y: DEPOT.y });
      return pts;
    };

    const step = (dt) => {
      const simMin = (dt / SHIFT_SECONDS) * 480;
      simT += simMin;
      if (simT >= 480) { simT = 0; shipped = 0; }
      // arrivals shaped by hour-of-day weights
      const hour = Math.min(7, Math.floor(simT / 60));
      arrivalAcc += ORDERS_PER_SHIFT * hours[hour] * (simMin / 60);
      while (arrivalAcc >= 1) {
        arrivalAcc -= 1;
        const n = 2 + Math.floor(rng() * 3);
        const o = { zones: Array.from({ length: n }, () => Math.floor(rng() * 12)), x: 2, y: 20 + rng() * 40, tx: 0, ty: 0, state: "pending" };
        orders.push(o);
        pending.push(o);
      }
      // waves
      waveT += simMin;
      if (waveT >= 16) {
        waveT = 0;
        for (const p of pickers) {
          if (!pending.length) break;
          if (!p.idle) continue;
          const batch = pending.splice(0, 6);
          batch.forEach((o) => (o.state = "picking"));
          p.batch = batch;
          p.idle = false;
          p.path = [{ x: DEPOT.x, y: DEPOT.y }, ...pathTo(DEPOT, batch.flatMap((o) => o.zones))];
        }
      }
      // inbox layout
      pending.forEach((o, i) => { o.tx = 5 + (i % 4) * 2.4; o.ty = 16 + Math.floor(i / 4) * 2.4; });
      // pickers
      const speed = 34;
      for (const p of pickers) {
        if (p.idle) { p.x += (p.home.x - p.x) * 0.2; p.y += (p.home.y - p.y) * 0.2; continue; }
        if (p.wait > 0) { p.wait -= dt; continue; }
        const target = p.path[0];
        if (!target) {
          p.batch.forEach((o, i) => { o.state = "conveyor"; o.x = DEPOT.x; o.y = CORRIDOR + 6; o.delay = i * 0.12; });
          conveyor.push(...p.batch);
          p.batch = null; p.idle = true;
          continue;
        }
        const dx = target.x - p.x, dy = target.y - p.y, d = Math.hypot(dx, dy), mv = speed * dt;
        if (d <= mv) {
          p.x = target.x; p.y = target.y;
          if (target.pick !== undefined) { p.wait = 0.22; flashes.push({ z: target.pick, t: 0.5 }); }
          p.path.shift();
        } else { p.x += (dx / d) * mv; p.y += (dy / d) * mv; }
        p.batch.forEach((o, i) => { o.tx = p.x + 1.6 + (i % 3) * 1.1; o.ty = p.y - 2 - Math.floor(i / 3) * 1.1; });
      }
      // conveyor to packing
      for (const o of conveyor) {
        if (o.delay > 0) { o.delay -= dt; o.tx = o.x; o.ty = o.y; continue; }
        o.tx = 80; o.ty = CORRIDOR + 6;
        if (Math.abs(o.x - 80) < 1) { o.state = "queued"; packQueue.push(o); }
      }
      conveyor = conveyor.filter((o) => o.state === "conveyor");
      packQueue.forEach((o, i) => { o.tx = 80; o.ty = CORRIDOR + 3 - i * 1.6; });
      for (const s of STATIONS) {
        if (!s.busy && packQueue.length) { s.busy = packQueue.shift(); s.t = 0.75; s.busy.state = "packing"; }
        if (s.busy) {
          s.busy.tx = s.x - 4; s.busy.ty = s.y + 3;
          s.t -= dt;
          if (s.t <= 0) { s.busy.state = "shipped"; s.busy.tx = 104; s.busy.ty = s.y + 3; flying.push(s.busy); s.busy = null; shipped += 1; }
        }
      }
      // ease every order toward its target
      for (const o of orders) {
        const k = o.state === "conveyor" ? 0.06 : o.state === "shipped" ? 0.08 : 0.25;
        o.x += (o.tx - o.x) * k; o.y += (o.ty - o.y) * k;
      }
      orders = orders.filter((o) => !(o.state === "shipped" && o.x > 101));
      flashes.forEach((f) => (f.t -= dt));
      flashes = flashes.filter((f) => f.t > 0);
    };

    const draw = () => {
      const s = scale;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = C.surface;
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      const ox = (canvas.width - W * s) / 2, oy = Math.max(0, (canvas.height - H * s) / 2);
      ctx.setTransform(s, 0, 0, s, ox, oy);
      // dotted floor
      ctx.fillStyle = C.line;
      for (let x = 2; x < W; x += 4) for (let y = 10; y < 80; y += 4) ctx.fillRect(x, y, 0.35, 0.35);
      // section labels
      ctx.font = `600 2.1px ${getComputedStyle(document.body).fontFamily}`;
      ctx.fillStyle = C.ink3;
      ctx.fillText("INBOX", 5, 13); ctx.fillText("PICK FLOOR · 12 ZONES", 26, 12); ctx.fillText("PACK", 84, 17); ctx.fillText("DEPOT", 14, 77);
      // aisle + corridor + conveyor
      ctx.strokeStyle = C.line; ctx.lineWidth = 0.5; ctx.setLineDash([1.2, 1.2]);
      ctx.beginPath(); ctx.moveTo(DEPOT.x, AISLE); ctx.lineTo(80, AISLE); ctx.moveTo(DEPOT.x, AISLE); ctx.lineTo(DEPOT.x, DEPOT.y); ctx.stroke();
      ctx.setLineDash([]);
      ctx.strokeStyle = C.line; ctx.lineWidth = 2.2; ctx.lineCap = "round";
      ctx.beginPath(); ctx.moveTo(DEPOT.x + 4, CORRIDOR + 6); ctx.lineTo(80, CORRIDOR + 6); ctx.lineTo(80, 25); ctx.stroke();
      // racks
      for (let z = 0; z < 12; z++) {
        const x = zoneX(z), y = rackY(z);
        const flash = flashes.find((f) => f.z === z);
        ctx.fillStyle = flash ? C.blue : C.surface2;
        ctx.globalAlpha = flash ? 0.25 + flash.t : 1;
        roundRect(ctx, x, y, 6, 17, 1); ctx.fill();
        ctx.globalAlpha = 1;
        ctx.strokeStyle = C.line; ctx.lineWidth = 0.3; roundRect(ctx, x, y, 6, 17, 1); ctx.stroke();
        ctx.fillStyle = C.ink3; ctx.globalAlpha = 0.35;
        for (let i = 0; i < 5; i++) ctx.fillRect(x + 1, y + 1.5 + i * 3.1, 4, 1.4);
        ctx.globalAlpha = 1;
      }
      // depot pad
      ctx.fillStyle = C.surface2; roundRect(ctx, DEPOT.x - 2, DEPOT.y + 1, 9, 7, 1.2); ctx.fill();
      // pack stations
      for (const st of STATIONS) {
        ctx.fillStyle = C.surface2; roundRect(ctx, st.x - 6, st.y, 12, 6, 1); ctx.fill();
        ctx.fillStyle = C.orange;
        const pulse = st.busy ? 1 + 0.15 * Math.sin(performance.now() / 90) : 1;
        ctx.beginPath(); ctx.arc(st.x + 3.5, st.y + 3, 1.6 * pulse, 0, Math.PI * 2); ctx.fill();
      }
      // orders
      for (const o of orders) {
        ctx.fillStyle = o.state === "shipped" ? C.aqua : C.ink3;
        ctx.globalAlpha = o.state === "shipped" ? Math.max(0, Math.min(1, (101 - o.x) / 10)) : 0.9;
        ctx.beginPath(); ctx.arc(o.x, o.y, 0.75, 0, Math.PI * 2); ctx.fill();
      }
      ctx.globalAlpha = 1;
      // pickers
      for (const p of pickers) {
        ctx.fillStyle = C.blue;
        ctx.beginPath(); ctx.arc(p.x, p.y, 1.5, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = C.surface; ctx.lineWidth = 0.5; ctx.stroke();
      }
      // hud
      const mins = Math.floor(simT);
      $("#clock").textContent = String(8 + Math.floor(mins / 60)).padStart(2, "0") + ":" + String(mins % 60).padStart(2, "0");
      $("#shipped").textContent = shipped;
    };

    function roundRect(c, x, y, w, h, r) {
      c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
      c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
    }

    const loop = (t) => {
      const dt = Math.min(0.05, (t - last) / 1000);
      last = t;
      if (running) { step(dt); draw(); }
      requestAnimationFrame(loop);
    };
    if (reduceMotion) {
      for (let i = 0; i < 600; i++) step(1 / 60); // pre-roll to a busy mid-shift frame
      draw();
      rerenders.push(draw);
      return;
    }
    if ("IntersectionObserver" in window) {
      new IntersectionObserver((e) => { running = e[0].isIntersecting; last = performance.now(); }).observe(canvas);
    }
    requestAnimationFrame(loop);
  }
  heroSim();

  /* =========================================================
     ROUTE EXPLAINER — uses the simulator's routing rule
     ========================================================= */
  function routeExplainer() {
    const svg = d3.select("#routeSvg");
    const ORDERS = [[1, 3, 8], [0, 5, 10, 11], [2, 7], [4, 9, 6], [1, 10, 3], [11, 8, 5, 2]];
    const LINES = [7, 11, 5, 9, 8, 12]; // item lines per order (illustrative)
    const pos = (z) => ({ c: (z % 6) + 1, r: Math.floor(z / 6) });
    const X = (c) => 40 + c * 78;
    const Y = (r) => (r === 0 ? 220 : 80);
    let batch = 6;

    const tour = (zones) => {
      const left = [...new Set(zones)].map((z) => ({ z, ...pos(z) }));
      let cur = { c: 0, r: 0 }, dist = 0;
      const seq = [];
      while (left.length) {
        left.sort((a, b) => Math.abs(a.c - cur.c) + Math.abs(a.r - cur.r) - (Math.abs(b.c - cur.c) + Math.abs(b.r - cur.r)));
        const n = left.shift();
        dist += Math.abs(n.c - cur.c) + Math.abs(n.r - cur.r);
        seq.push(n); cur = n;
      }
      dist += cur.c + cur.r;
      return { seq, dist };
    };

    const render = (animate = true) => {
      svg.selectAll("*").remove();
      // zones
      const zoneG = svg.append("g");
      for (let z = 0; z < 12; z++) {
        const p = pos(z);
        zoneG.append("rect").attr("x", X(p.c) - 26).attr("y", Y(p.r) - 30).attr("width", 52).attr("height", 60).attr("rx", 8)
          .attr("fill", C.surface2).attr("stroke", C.line);
        zoneG.append("text").attr("x", X(p.c)).attr("y", p.r === 0 ? Y(p.r) + 46 : Y(p.r) - 38).attr("text-anchor", "middle")
          .attr("fill", C.ink3).attr("font-size", 11).attr("font-family", "JetBrains Mono").text("Z" + (z + 1));
      }
      // depot
      svg.append("rect").attr("x", X(0) - 22).attr("y", Y(0) - 22).attr("width", 44).attr("height", 44).attr("rx", 10).attr("fill", C.ink);
      svg.append("text").attr("x", X(0)).attr("y", Y(0) + 4).attr("text-anchor", "middle").attr("fill", C.bg).attr("font-size", 10.5).attr("font-weight", 700).text("DEPOT");
      svg.append("text").attr("x", 320).attr("y", 152).attr("text-anchor", "middle").attr("fill", C.ink3).attr("font-size", 10.5).attr("font-family", "JetBrains Mono").text("— main aisle —");

      const trips = [];
      for (let i = 0; i < ORDERS.length; i += batch) trips.push(ORDERS.slice(i, i + batch));
      let total = 0, minutes = 0;
      const line = d3.line().curve(d3.curveLinear);
      trips.forEach((trip, ti) => {
        const { seq, dist } = tour(trip.flat());
        const lines = trip.reduce((a, _, k) => a + LINES[ORDERS.indexOf(trip[k])], 0);
        total += dist;
        minutes += 2 + 0.75 * dist + 0.52 * lines + 1.6;
        const off = (ti - (trips.length - 1) / 2) * 5;
        const pts = [[X(0), Y(0) + off]];
        let cur = { c: 0, r: 0 };
        for (const n of seq) {
          // Manhattan: move along the row first, then switch rows through the aisle
          if (n.r !== cur.r) { pts.push([X(cur.c), 150 + off]); pts.push([X(n.c), 150 + off]); }
          pts.push([X(n.c), Y(n.r) + off]);
          cur = n;
        }
        if (cur.r !== 0) { pts.push([X(cur.c), 150 + off]); pts.push([X(0), 150 + off]); }
        pts.push([X(0), Y(0) + off]);
        const path = svg.append("path").attr("d", line(pts)).attr("fill", "none").attr("stroke", C.blue)
          .attr("stroke-width", 2.2).attr("stroke-linejoin", "round").attr("stroke-linecap", "round").attr("opacity", 0.85);
        const len = path.node().getTotalLength();
        if (animate && !reduceMotion) {
          path.attr("stroke-dasharray", `${len} ${len}`).attr("stroke-dashoffset", len)
            .transition().delay(ti * 260).duration(900).ease(d3.easeCubicInOut).attr("stroke-dashoffset", 0);
        }
        seq.forEach((n) => {
          svg.append("circle").attr("cx", X(n.c)).attr("cy", Y(n.r)).attr("r", 6).attr("fill", C.blue).attr("stroke", C.surface).attr("stroke-width", 2)
            .attr("opacity", 0).transition().delay(animate && !reduceMotion ? ti * 260 + 500 : 0).duration(300).attr("opacity", 1);
        });
      });
      $("#rTrips").textContent = trips.length;
      $("#rDist").textContent = total;
      $("#rPerOrder").textContent = (minutes / ORDERS.length).toFixed(1);
    };

    $$("#batchSeg button").forEach((b) => b.addEventListener("click", () => {
      batch = +b.dataset.batch;
      $$("#batchSeg button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      render(true);
    }));
    onVisible($("#routeSvg"), () => render(true));
    rerenders.push(() => render(false));
  }
  routeExplainer();

  /* =========================================================
     DATA-DRIVEN CHARTS
     ========================================================= */
  const chartSize = (el, ratio) => {
    const w = Math.max(280, el.clientWidth);
    return { w, h: Math.round(w * ratio) };
  };
  const drawAxes = (g, x, y, w, h, opts = {}) => {
    g.append("g").attr("class", "grid").call(d3.axisLeft(y).ticks(opts.yTicks || 5).tickSize(-w).tickFormat(""));
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${h})`).call(d3.axisBottom(x).ticks(opts.xTicks || 6).tickFormat(opts.xFmt || null).tickSizeOuter(0));
    g.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(opts.yTicks || 5).tickFormat(opts.yFmt || null).tickSize(0).tickPadding(8)).select(".domain").remove();
    if (opts.xLabel) g.append("text").attr("x", w).attr("y", h + 34).attr("text-anchor", "end").attr("fill", C.ink2).attr("font-size", 11.5).text(opts.xLabel);
    if (opts.yLabel) g.append("text").attr("x", -2).attr("y", -10).attr("fill", C.ink2).attr("font-size", 11.5).text(opts.yLabel);
  };
  const slaLine = (g, y, w, sla) => {
    g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(sla)).attr("y2", y(sla)).attr("stroke", C.ink2).attr("stroke-dasharray", "5 4").attr("stroke-width", 1.2);
    g.append("text").attr("x", w).attr("y", y(sla) - 6).attr("text-anchor", "end").attr("fill", C.ink2).attr("font-size", 11).text(`${sla}-min promise`);
  };
  const drawLine = (path, animate) => {
    if (!animate || reduceMotion) return;
    const len = path.node().getTotalLength();
    path.attr("stroke-dasharray", `${len} ${len}`).attr("stroke-dashoffset", len)
      .transition().duration(1400).ease(d3.easeCubicInOut).attr("stroke-dashoffset", 0)
      .on("end", () => path.attr("stroke-dasharray", null));
  };

  function tradeoff(D, animate) {
    const el = $("#chartTradeoff");
    el.innerHTML = "";
    const { w: W, h: H } = chartSize(el, 0.66);
    const m = { t: 26, r: 24, b: 44, l: 44 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`);
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const rows = D.staffing_curves;
    const CAP = 200;
    const x = d3.scaleLinear().domain(d3.extent(rows, (d) => d.mean_cost)).nice().range([0, w]);
    const y = d3.scaleLinear().domain([0, CAP]).range([h, 0]);
    const yc = (v) => y(Math.min(CAP, v));
    drawAxes(g, x, y, w, h, { xFmt: (v) => "$" + d3.format(",")(v), xTicks: W < 480 ? 4 : 6, xLabel: "Labor cost per shift", yLabel: "p95 order time (min)" });
    slaLine(g, y, w, D.sla_minutes);
    svg.append("defs").html(`<clipPath id="plotClip"><rect x="0" y="-2" width="${w}" height="${h + 2}"/></clipPath><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="${C.good}"/></marker>`);
    const base = D.baseline, rec = D.recommended;
    const series = [["current process", C.orange, base.picker_count], ["recommended process", C.blue, rec.picker_count]];
    series.forEach(([name, color, ringAt], si) => {
      const data = rows.filter((d) => d.process === name).sort((a, b) => a.picker_count - b.picker_count);
      const p = g.append("path").datum(data).attr("clip-path", "url(#plotClip)").attr("fill", "none").attr("stroke", color).attr("stroke-width", 2.2)
        .attr("d", d3.line().x((d) => x(d.mean_cost)).y((d) => y(d.mean_p95_minutes)));
      drawLine(p, animate);
      const dots = g.selectAll(null).data(data).enter().append("g").attr("transform", (d) => `translate(${x(d.mean_cost)},${yc(d.mean_p95_minutes)})`);
      dots.each(function (d) {
        const sel = d3.select(this);
        if (d.mean_p95_minutes > CAP) {
          sel.append("path").attr("d", "M-5 4L0 -5L5 4z").attr("fill", color);
          sel.append("text").attr("x", 8).attr("y", 4).attr("text-anchor", "start").attr("fill", C.ink2).attr("font-size", 10).attr("font-family", "JetBrains Mono").text(W < 560 ? `${Math.round(d.mean_p95_minutes)}m` : `${d.picker_count} pickers: ${Math.round(d.mean_p95_minutes)} min`);
        } else {
          sel.append("circle").attr("r", 4.5).attr("fill", color).attr("stroke", C.surface).attr("stroke-width", 2);
          sel.append("text").attr("y", d.picker_count === ringAt ? -15 : -9).attr("text-anchor", "middle").attr("fill", C.ink2).attr("font-size", 10.5).attr("font-family", "JetBrains Mono").text(d.picker_count);
        }
        if (d.picker_count === ringAt) sel.append("circle").attr("r", 10).attr("fill", "none").attr("stroke", color).attr("stroke-width", 2);
      });
      if (animate && !reduceMotion) dots.attr("opacity", 0).transition().delay((_, i) => 300 + i * 120 + si * 200).duration(300).attr("opacity", 1);
      dots.append("circle").attr("r", 14).attr("fill", "transparent").style("cursor", "pointer")
        .on("mousemove", (ev, d) => showTip(ev, `<b>${d.picker_count} pickers · ${name}</b>` + row("Labor / shift", usd(d.mean_cost)) + row("p95 order time", d.mean_p95_minutes.toFixed(0) + " min") + row("Late orders", pct(d.mean_breach, 2)) + row("Upper bound", pct(d.upper_breach, 2))))
        .on("mouseleave", hideTip);
    });
    // savings arrow in the empty band under both curves
    const ay = y(Math.min(base.mean_p95_minutes, rec.mean_p95_minutes) * 0.45);
    const arrow = g.append("line").attr("x1", x(base.mean_cost)).attr("x2", x(base.mean_cost)).attr("y1", ay).attr("y2", ay)
      .attr("stroke", C.good).attr("stroke-width", 2).attr("marker-end", "url(#arr)");
    arrow.transition().delay(animate ? 1300 : 0).duration(animate ? 900 : 0).ease(d3.easeCubicOut).attr("x2", x(rec.mean_cost) + 6);
    g.append("text").attr("x", (x(base.mean_cost) + x(rec.mean_cost)) / 2).attr("y", ay - 8).attr("text-anchor", "middle").attr("fill", C.good)
      .attr("font-size", 13).attr("font-weight", 700).text(`${Math.round(D.headline.labor_cost_change_pct)}% labor, same promise`)
      .attr("opacity", animate && !reduceMotion ? 0 : 1).transition().delay(animate ? 1800 : 0).duration(400).attr("opacity", 1);
  }

  const LEVERS = {
    batch_size: { label: "Orders per pick trip", fmt: (v) => v },
    wave_interval_min: { label: "Minutes between work releases", fmt: (v) => v },
    packer_count: { label: "Packers on shift", fmt: (v) => v },
    slotting_policy: { label: "Where products are placed", fmt: (v) => ({ random: "Random", abc: "ABC", affinity: "Affinity" }[v] || v) },
  };
  let currentLever = "batch_size";
  function leverChart(D, animate) {
    const el = $("#chartLever");
    const { w: W, h: H } = chartSize(el, 0.6);
    const m = { t: 24, r: 10, b: 62, l: 44 }, w = W - m.l - m.r, h = H - m.t - m.b;
    let svg = d3.select(el).select("svg");
    const fresh = svg.empty() || +svg.attr("data-w") !== W;
    if (fresh) {
      el.innerHTML = "";
      svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("data-w", W);
      svg.append("g").attr("class", "root").attr("transform", `translate(${m.l},${m.t})`);
    }
    const g = svg.select("g.root");
    g.selectAll(".static, .overlay").remove();
    const rows = D.lever_sweeps.filter((d) => d.lever === currentLever);
    const CAP = 300;
    const x = d3.scaleBand().domain(rows.map((d) => String(d.value))).range([0, w]).padding(0.28);
    const y = d3.scaleLinear().domain([0, CAP]).range([h, 0]);
    const s = g.append("g").attr("class", "static");
    s.append("g").attr("class", "grid").call(d3.axisLeft(y).ticks(5).tickSize(-w).tickFormat(""));
    s.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(5).tickSize(0).tickPadding(8)).select(".domain").remove();
    s.append("text").attr("x", -2).attr("y", -10).attr("fill", C.ink2).attr("font-size", 11.5).text("p95 order time (min)");
    s.append("g").attr("class", "axis").attr("transform", `translate(0,${h})`).call(d3.axisBottom(x).tickFormat((v) => LEVERS[currentLever].fmt(v)).tickSizeOuter(0));
    s.append("text").attr("x", w / 2).attr("y", h + 54).attr("text-anchor", "middle").attr("fill", C.ink2).attr("font-size", 11.5).text(LEVERS[currentLever].label);
    const chosen = String(D.recommended[currentLever]);
    const t = d3.transition().duration(animate && !reduceMotion ? 650 : 0).ease(d3.easeCubicOut);
    const bars = g.selectAll("rect.lbar").data(rows, (d) => d.lever + d.value);
    bars.exit().transition(t).attr("y", h).attr("height", 0).remove();
    bars.enter().append("rect").attr("class", "lbar").attr("rx", 4).attr("x", (d) => x(String(d.value))).attr("width", x.bandwidth()).attr("y", h).attr("height", 0)
      .merge(bars)
      .on("mousemove", (ev, d) => showTip(ev, `<b>${LEVERS[currentLever].label}: ${LEVERS[currentLever].fmt(d.value)}</b>` + row("p95 order time", d.mean_p95_minutes.toFixed(0) + " min") + row("Late orders", pct(d.mean_breach, 2)) + row("Labor / shift", usd(d.mean_cost))))
      .on("mouseleave", hideTip)
      .transition(t)
      .attr("x", (d) => x(String(d.value))).attr("width", x.bandwidth())
      .attr("y", (d) => y(Math.min(CAP, d.mean_p95_minutes))).attr("height", (d) => h - y(Math.min(CAP, d.mean_p95_minutes)))
      .attr("fill", (d) => (d.mean_p95_minutes > D.sla_minutes ? C.ink3 : C.blue))
      .attr("opacity", (d) => (d.mean_p95_minutes > D.sla_minutes ? 0.45 : 1));
    s.lower();
    const o = g.append("g").attr("class", "overlay");
    // SLA, labels, ring
    o.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(D.sla_minutes)).attr("y2", y(D.sla_minutes)).attr("stroke", C.ink2).attr("stroke-dasharray", "5 4");
    o.append("text").attr("x", w).attr("y", y(D.sla_minutes) - 6).attr("text-anchor", "end").attr("fill", C.ink2).attr("font-size", 11).text("120-min promise");
    rows.forEach((d) => {
      const cx = x(String(d.value)) + x.bandwidth() / 2;
      if (d.mean_p95_minutes > CAP) o.append("text").attr("x", cx).attr("y", -4).attr("text-anchor", "middle").attr("fill", C.ink2).attr("font-size", 10).attr("font-family", "JetBrains Mono").text("▲" + Math.round(d.mean_p95_minutes));
      o.append("text").attr("x", cx).attr("y", h + 32).attr("text-anchor", "middle").attr("fill", C.ink3).attr("font-size", 9.5).attr("font-family", "JetBrains Mono").text("$" + (d.mean_cost / 1000).toFixed(2) + "k");
      if (String(d.value) === chosen) {
        o.append("rect").attr("x", x(String(d.value)) - 4).attr("y", y(Math.min(CAP, d.mean_p95_minutes)) - 4).attr("width", x.bandwidth() + 8)
          .attr("height", h - y(Math.min(CAP, d.mean_p95_minutes)) + 8).attr("rx", 7).attr("fill", "none").attr("stroke", C.ink).attr("stroke-width", 1.6).attr("pointer-events", "none");
      }
    });
    $("#leverSub").textContent = "p95 order time per setting. The labels under the axis show labor cost per shift. Grey bars miss the promise; the outlined bar is the recommended setting.";
  }

  function utilBars(D) {
    const el = $("#utilBars");
    const pk2 = D.lever_sweeps.find((d) => d.lever === "packer_count" && d.value === 2);
    const items = [
      ["Today · pickers", D.baseline.picker_utilization, C.orange],
      ["Today · packers", D.baseline.packer_utilization, C.orange],
      ["Recommended · pickers", D.recommended.picker_utilization, C.blue],
      ["Recommended · packers", D.recommended.packer_utilization, C.blue],
      ["Recommended, one packer fewer · packers", pk2.packer_utilization, C.bad],
    ];
    el.innerHTML = items.map(([k, v, c]) => `<div class="util-row"><div class="head"><span>${k}</span><b>${pct(v, 0)}</b></div><div class="bar"><span style="background:${c}" data-w="${(v * 100).toFixed(1)}"></span></div></div>`).join("") +
      `<p style="font-size:12.5px;margin:4px 0 0">With one packer fewer, <b style="color:var(--bad)">${pct(pk2.mean_breach, 0)}</b> of orders are late.</p>`;
    const fill = () => $$("span[data-w]", el).forEach((s, i) => setTimeout(() => (s.style.width = s.dataset.w + "%"), reduceMotion ? 0 : i * 140));
    onVisible(el, fill, 0.4);
  }

  function slottingChart(D, animate) {
    const el = $("#chartSlotting");
    el.innerHTML = "";
    const { w: W, h: H } = chartSize(el, 0.56);
    const m = { t: 24, r: 16, b: 44, l: 40 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`);
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const rows = D.slotting_by_batch;
    const x = d3.scaleLinear().domain(d3.extent(rows, (d) => d.batch_size)).range([0, w]);
    const y = d3.scaleLinear().domain([0, d3.max(rows, (d) => d.picker_minutes_per_order) * 1.1]).range([h, 0]);
    drawAxes(g, x, y, w, h, { xLabel: "Orders per pick trip", yLabel: "Picker minutes per order" });
    const series = [["random", C.blue], ["abc", C.orange], ["affinity", C.aqua]];
    series.forEach(([pol, color]) => {
      const data = rows.filter((d) => d.slotting_policy === pol);
      const p = g.append("path").datum(data).attr("fill", "none").attr("stroke", color).attr("stroke-width", 2.2)
        .attr("d", d3.line().x((d) => x(d.batch_size)).y((d) => y(d.picker_minutes_per_order)));
      drawLine(p, animate);
      g.selectAll(null).data(data).enter().append("circle").attr("cx", (d) => x(d.batch_size)).attr("cy", (d) => y(d.picker_minutes_per_order)).attr("r", 3.5).attr("fill", color).attr("stroke", C.surface).attr("stroke-width", 1.5);
    });
    // crosshair
    const batches = [...new Set(rows.map((d) => d.batch_size))];
    const cross = g.append("line").attr("y1", 0).attr("y2", h).attr("stroke", C.ink3).attr("opacity", 0);
    g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev) => {
        const [mx] = d3.pointer(ev);
        const b = batches.reduce((a, c) => (Math.abs(x(c) - mx) < Math.abs(x(a) - mx) ? c : a));
        cross.attr("x1", x(b)).attr("x2", x(b)).attr("opacity", 1);
        const pick = (p) => rows.find((d) => d.batch_size === b && d.slotting_policy === p).picker_minutes_per_order.toFixed(2) + " min";
        showTip(ev, `<b>${b} order${b > 1 ? "s" : ""} per trip</b>` + row("Random", pick("random")) + row("ABC", pick("abc")) + row("Affinity", pick("affinity")));
      })
      .on("mouseleave", () => { cross.attr("opacity", 0); hideTip(); });
  }

  const person = (color, ghost) => `<svg class="person enter" viewBox="0 0 22 28" aria-hidden="true"><circle cx="11" cy="6" r="5" fill="${ghost ? "none" : color}" stroke="${color}" stroke-width="1.6"/><path d="M2 27v-6a7 7 0 0 1 7-7h4a7 7 0 0 1 7 7v6z" fill="${ghost ? "none" : color}" stroke="${color}" stroke-width="1.6"/></svg>`;
  function planner(D) {
    const plan = D.capacity_plan;
    const slider = $("#capSlider");
    slider.max = plan.length - 1;
    const baseIdx = plan.findIndex((p) => p.orders_per_shift === D.baseline_orders);
    slider.value = baseIdx >= 0 ? baseIdx : 2;
    $("#capTicks").innerHTML = plan.map((p) => `<span>${p.orders_per_shift}</span>`).join("");
    const crew = (el, pickers, packers, ghost) => {
      el.innerHTML = Array.from({ length: pickers }, () => person(C.blue, ghost)).join("") + '<span style="width:8px"></span>' + Array.from({ length: packers }, () => person(C.orange, ghost)).join("");
      $$(".person", el).forEach((p, i) => setTimeout(() => p.classList.remove("enter"), reduceMotion ? 0 : 30 * i));
    };
    const update = () => {
      const p = plan[+slider.value];
      const base = plan.find((q) => Math.abs(q.volume_multiplier - 1) < 1e-9) || plan[2];
      const delta = Math.round((p.orders_per_shift / base.orders_per_shift - 1) * 100);
      $("#capOrders").textContent = p.orders_per_shift;
      const chip = $("#capPct");
      chip.textContent = delta === 0 ? "baseline" : (delta > 0 ? "+" : "−") + Math.abs(delta) + "% volume";
      chip.className = "chip " + (delta > 30 ? "bad" : "good");
      crew($("#crewPlan"), p.plan.picker_count, p.plan.packer_count, false);
      $("#capCost").textContent = usd(p.plan_cost) + " / shift";
      $("#capMeta").textContent = `${p.plan.picker_count} pickers · ${p.plan.packer_count} packers · ${p.plan.batch_size} orders/trip · waves every ${p.plan.wave_interval_min} min · late-order bound ${pct(p.plan_upper_breach, 2)}`;
      crew($("#crewToday"), D.baseline.picker_count, D.baseline.packer_count, true);
      $("#capTodayCost").textContent = usd(p.current_plan_cost) + " / shift";
      const ok = p.current_plan_upper_breach <= D.max_breach_rate;
      const st = $("#capStatus");
      st.className = "chip " + (ok ? "good" : "bad");
      st.textContent = ok ? `✓ keeps promise (bound ${pct(p.current_plan_upper_breach, 1)})` : `✕ misses promise (bound ${pct(p.current_plan_upper_breach, 0)})`;
    };
    slider.addEventListener("input", update);
    update();
    rerenders.push(update);
  }

  function curseChart(animate) {
    const el = $("#chartCurse");
    el.innerHTML = "";
    const { w: W } = chartSize(el, 0.3);
    const H = 150;
    const m = { t: 8, r: 54, b: 22, l: 170 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`);
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const rows = [
      { k: "First pick · selection runs", v: 0.0307, c: C.ink3 },
      { k: "First pick · fresh runs", v: 0.064, c: C.bad },
      { k: "Final pick · fresh runs", v: 0.0009, c: C.blue },
    ];
    const y = d3.scaleBand().domain(rows.map((d) => d.k)).range([0, h]).padding(0.32);
    const x = d3.scaleLinear().domain([0, 0.08]).range([0, w]);
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${h})`).call(d3.axisBottom(x).ticks(4).tickFormat(d3.format(".0%")).tickSizeOuter(0));
    g.selectAll(null).data(rows).enter().append("text").attr("x", -10).attr("y", (d) => y(d.k) + y.bandwidth() / 2 + 4).attr("text-anchor", "end").attr("fill", C.ink2).attr("font-size", 12).text((d) => d.k);
    g.selectAll(null).data(rows).enter().append("rect").attr("x", 0).attr("y", (d) => y(d.k)).attr("height", y.bandwidth()).attr("rx", 4).attr("fill", (d) => d.c)
      .attr("width", animate && !reduceMotion ? 0 : (d) => Math.max(2, x(d.v)))
      .transition().delay((_, i) => i * 250).duration(animate ? 900 : 0).attr("width", (d) => Math.max(2, x(d.v)));
    g.selectAll(null).data(rows).enter().append("text").attr("x", (d) => Math.max(2, x(d.v)) + 6).attr("y", (d) => y(d.k) + y.bandwidth() / 2 + 4).attr("fill", C.ink).attr("font-size", 12).attr("font-family", "JetBrains Mono").text((d) => pct(d.v, 2));
    g.append("line").attr("x1", x(0.05)).attr("x2", x(0.05)).attr("y1", -4).attr("y2", h).attr("stroke", C.ink2).attr("stroke-dasharray", "5 4");
    g.append("text").attr("x", x(0.05) + 4).attr("y", h - 4).attr("fill", C.ink2).attr("font-size", 10.5).text("5% limit");
  }

  /* =========================================================
     PIPELINE
     ========================================================= */
  const NODES = [
    { id: "data", x: 20, y: 60, t: "Public order data", s: "Instacart · 3.4M orders",
      plain: "Real customer orders tell us when people shop and what goes in a basket together. No warehouse data was used, so the warehouse itself is simulated.",
      tech: ["3,421,083 orders, 32,434,489 prior lines (Kaggle mirror; noncommercial terms)", "Kept local and git-ignored; only aggregates leave the machine", "order_dow is not mapped to weekdays (no documented mapping)"], stack: ["pandas", "csv streaming"] },
    { id: "profile", x: 170, y: 60, t: "Demand profile", s: "hour shape · baskets",
      plain: "The order data is boiled down to a compact profile: how busy each hour is, how big baskets are, and which products sell together.",
      tech: ["Hourly weights from 09:00–17:00 timestamps", "Top 1,000 SKUs; 30,000 replay basket templates (order_id % 100 == 1)", "Disjoint affinity sample (order_id % 100 == 0) stops slotting from defining its own demand", "SHA-256 fingerprint binds the models to this profile"], stack: ["numpy", "hashlib"] },
    { id: "sim", x: 320, y: 60, t: "Shift simulator", s: "SimPy · 8 ms / shift",
      plain: "A virtual warehouse plays out a full 8-hour shift in about 8 milliseconds: orders arrive, pickers walk, packers pack, and every order's time is recorded.",
      tech: ["Wave release → batch formation → picker Resource → packer Resource → 1.5 min handoff", "Nearest-neighbour Manhattan routing on a 6×2 zone grid", "Drains all orders, so overtime is visible through makespan", "Validated against M/M/2 Erlang-C and Little's law"], stack: ["SimPy", "numpy"] },
    { id: "search", x: 470, y: 60, t: "Plan search", s: "Optuna · 400 trials",
      plain: "A smart search tries hundreds of combinations of crew size, batch size, timing, and product placement, keeping the cheap ones that still look on time.",
      tech: ["TPE sampler over 5 levers", "Objective: labor cost + 1e5 · max(0, breach − 5%)", "Each trial = mean of 3 simulator seeds (1,200 runs, 9.8 s)", "--evaluator surrogate available for comparison"], stack: ["Optuna"] },
    { id: "verify", x: 620, y: 60, t: "Verify", s: "24 runs · bootstrap",
      plain: "The cheapest candidates are each replayed 24 more times. A plan passes only if we're 95% confident it stays under 5% late orders.",
      tech: ["12 finalists per round, in predicted-cost order", "One-sided 95th percentile of 3,000 bootstrap means ≤ 5%", "Moves to the next round when every finalist fails (up to 4 rounds)"], stack: ["numpy bootstrap"] },
    { id: "confirm", x: 770, y: 60, t: "Confirm", s: "24 never-used runs",
      plain: "The winner is retested on brand-new runs. This catches plans that only looked good by luck, which caught the first plan I picked.",
      tech: ["Disjoint seeds from 10⁹", "Guards against the winner's curse from min-cost selection", "Rejected 6 verified plans in the +40% volume run"], stack: ["SimPy"] },
    { id: "decision", x: 920, y: 60, t: "Decision", s: "plan + capacity table",
      plain: "The output is a staffing plan, the savings, and a table of crew sizes for each demand level, all shown in a dashboard and in this page.",
      tech: ["`warehouse-twin report` writes summary.json + figures", "Staffing curves, lever sweeps, slotting × batch, capacity plan", "Reported on a third seed set (2·10⁹)"], stack: ["matplotlib", "D3", "Streamlit"] },
    { id: "lhs", x: 470, y: 200, t: "5,000 training runs", s: "Latin hypercube",
      plain: "To train a fast predictor, the simulator is run on 1,000 different warehouse setups, 5 times each.",
      tech: ["1,000 unique LHS configs × 5 seeds, including volume 0.7–1.55×", "Targets: config-mean p95, breach, utilization, makespan"], stack: ["scipy.qmc"] },
    { id: "surrogate", x: 620, y: 200, t: "AI predictor", s: "LightGBM · 1 ms",
      plain: "A machine-learning model learns to predict simulation results instantly. It's great for quick questions, but not precise enough to make the final call.",
      tech: ["4 LGBMRegressors, grouped 800/200 config holdout", "R²: p95 0.968, breach 0.939, util 0.979, makespan 0.968", "Breach MAE 4.4 pp means it's not used for final selection", "Refuses out-of-domain inputs and mismatched profiles"], stack: ["LightGBM", "scikit-learn"] },
    { id: "agent", x: 770, y: 200, t: "What-if assistant", s: "rules or LLM tool call",
      plain: "Managers can type \"What if Monday volume rises 30% and we cut 2 pickers?\" and get an answer. Every number in it comes from the model, never invented by the AI.",
      tech: ["Pydantic-validated Scenario schema; unrequested field changes rejected", "Rule parser: 68/68 authored cases; OpenRouter tool calling is optional", "The answer text is built deterministically from tool outputs"], stack: ["Pydantic", "OpenRouter", "FastAPI"] },
    { id: "ui", x: 920, y: 200, t: "Dashboard + API", s: "Streamlit · FastAPI",
      plain: "An interactive dashboard and a web API put the twin in front of the people who plan shifts.",
      tech: ["Streamlit tabs: recommendation, capacity planner, levers, what-if", "FastAPI: /simulate, /what-if, /health"], stack: ["Streamlit", "FastAPI", "Altair"] },
  ];
  const EDGES = [["data", "profile"], ["profile", "sim"], ["sim", "search"], ["search", "verify"], ["verify", "confirm"], ["confirm", "decision"], ["sim", "lhs"], ["lhs", "surrogate"], ["surrogate", "agent"], ["agent", "ui"]];
  function pipeline() {
    const svg = d3.select("#pipe");
    svg.selectAll("*").remove();
    const NW = 140, NH = 58;
    const byId = Object.fromEntries(NODES.map((n) => [n.id, n]));
    svg.append("text").attr("x", 20).attr("y", 36).attr("fill", C.ink3).attr("font-size", 11).attr("font-family", "JetBrains Mono").text("DECISION LANE");
    svg.append("text").attr("x", 470).attr("y", 176).attr("fill", C.ink3).attr("font-size", 11).attr("font-family", "JetBrains Mono").text("WHAT-IF LANE");
    const paths = EDGES.map(([a, b]) => {
      const A = byId[a], B = byId[b];
      let d;
      if (A.y === B.y) d = `M${A.x + NW},${A.y + NH / 2} L${B.x},${B.y + NH / 2}`;
      else d = `M${A.x + NW / 2},${A.y + NH} L${A.x + NW / 2},${B.y + NH / 2} L${B.x},${B.y + NH / 2}`;
      return svg.append("path").attr("class", "edge").attr("d", d).node();
    });
    const nodes = svg.selectAll("g.node").data(NODES).enter().append("g").attr("class", "node")
      .attr("transform", (d) => `translate(${d.x},${d.y})`).attr("tabindex", 0).attr("role", "button").attr("aria-label", (d) => d.t);
    nodes.append("rect").attr("width", NW).attr("height", NH).attr("rx", 12);
    nodes.append("text").attr("x", 14).attr("y", 25).text((d) => d.t);
    nodes.append("text").attr("class", "sub").attr("x", 14).attr("y", 43).text((d) => d.s);
    const select = (d) => {
      nodes.classed("active", (n) => n.id === d.id);
      $("#nodeDetail").innerHTML = `<div><div class="kicker">${d.s}</div><h3>${d.t}</h3><p class="for-plain">${d.plain}</p><ul class="facts for-tech">${d.tech.map((t) => `<li>${t}</li>`).join("")}</ul></div>
        <div><p class="for-plain" style="font-size:14px">Switch to <b>Technical</b> at the top for implementation details.</p><ul class="facts for-plain">${d.tech.slice(0, 2).map((t) => `<li>${t}</li>`).join("")}</ul><div style="font-size:13px;color:var(--ink-2);margin-top:6px" class="for-tech">Built with</div><div class="stack">${d.stack.map((s) => `<span>${s}</span>`).join("")}</div></div>`;
    };
    nodes.on("click", (_, d) => select(d)).on("keydown", (ev, d) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); select(d); } });
    select(byId.confirm);
    // flowing particles
    if (reduceMotion) return;
    const parts = paths.flatMap((p, i) => Array.from({ length: 2 }, (_, k) => ({ p, len: p.getTotalLength(), off: k / 2, alt: i >= 6, el: svg.insert("circle", "g.node").attr("r", 3.2).attr("class", "particle" + (i >= 6 ? " alt" : "")) })));
    let visible = true;
    new IntersectionObserver((e) => (visible = e[0].isIntersecting)).observe($("#pipe"));
    const tick = (t) => {
      if (visible) parts.forEach((q) => {
        const k = ((t / 2400 + q.off) % 1);
        const pt = q.p.getPointAtLength(k * q.len);
        q.el.attr("cx", pt.x).attr("cy", pt.y).attr("opacity", Math.sin(k * Math.PI));
      });
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  pipeline();
  rerenders.push(pipeline);

  /* ---------------- Copy button ---------------- */
  $("#copyBtn").addEventListener("click", async () => {
    const text = $("#cmds").innerText.split("\n").filter((l) => l.startsWith("$")).map((l) => l.slice(2)).join("\n");
    try { await navigator.clipboard.writeText(text); $("#copyBtn").textContent = "Copied ✓"; } catch { $("#copyBtn").textContent = "Copy failed"; }
    setTimeout(() => ($("#copyBtn").textContent = "Copy"), 1600);
  });

  /* ---------------- Load data & draw ---------------- */
  fetch("data/summary.json")
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((D) => {
      D.baseline_orders = 320;
      const sc = Object.fromEntries(D.search_comparison.map((r) => [r.evaluator, r]));
      $("#vsSurCost").textContent = usd(sc.surrogate.plan_cost);
      $("#vsSurTime").textContent = sc.surrogate.search_seconds.toFixed(1) + " s";
      $("#vsSurUcb").textContent = pct(sc.surrogate.plan_upper_breach, 2);
      $("#vsSurRej").textContent = sc.surrogate.rejected_at_confirmation;
      $("#vsSimCost").textContent = usd(sc.simulator.plan_cost);
      $("#vsSimTime").textContent = sc.simulator.search_seconds.toFixed(1) + " s";
      $("#vsSimUcb").textContent = pct(sc.simulator.plan_upper_breach, 2);
      $("#vsSimRej").textContent = sc.simulator.rejected_at_confirmation;
      $("#f1Saving").textContent = "−" + Math.abs(D.headline.labor_cost_change_pct).toFixed(0) + "%";

      const charts = [
        ["#chartTradeoff", (a) => tradeoff(D, a)],
        ["#chartLever", (a) => leverChart(D, a)],
        ["#chartSlotting", (a) => slottingChart(D, a)],
        ["#chartCurse", (a) => curseChart(a)],
      ];
      charts.forEach(([sel, fn]) => onVisible($(sel), () => fn(true), 0.3));
      utilBars(D);
      planner(D);
      $$("#leverSeg button").forEach((b) => b.addEventListener("click", () => {
        currentLever = b.dataset.lever;
        $$("#leverSeg button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
        leverChart(D, true);
      }));
      const redraw = () => { charts.forEach(([sel, fn]) => { if ($(sel).childElementCount) { if (sel === "#chartLever") $(sel).innerHTML = ""; fn(false); } }); utilBars(D); };
      rerenders.push(redraw);
      let rt;
      addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(redraw, 200); });
    })
    .catch((err) => {
      $$(".chart").forEach((el) => (el.innerHTML = `<p style="padding:20px">Couldn't load results (${err.message}). Serve this folder over HTTP, e.g. <code>python -m http.server</code>.</p>`));
    });
})();
