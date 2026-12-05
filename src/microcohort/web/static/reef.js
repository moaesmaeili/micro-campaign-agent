// "How Coral works": a living reef. Each small coral dot is an agent (a polyp). It finds a
// few look-alike customers (the grey dots), carries them home as one cohort, and grows one
// branch of the reef while an email floats up. All the branches together make one campaign.
(function reef() {
  const root = document.getElementById("reef");
  if (!root) return;
  const stage = root.querySelector(".reef-stage");
  const canvas = stage.querySelector("canvas"), ctx = canvas.getContext("2d");
  const hud = {};
  stage.querySelectorAll("[data-k]").forEach((el) => (hud[el.dataset.k] = el));
  const caption = stage.querySelector(".reef-caption"), done = stage.querySelector(".reef-done");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const CORAL = "200,67,43", CORAL_LIGHT = "228,106,82", INK = "36,34,32";
  const TAU = Math.PI * 2;
  const lerp = (a, b, t) => a + (b - a) * t;

  let W = 0, H = 0, seed = 11, rnd;
  let segs = [], customers = [], agents = [], mails = [];
  let phase = "grow", phaseT = 0, clock = 0, cohorts = 0, reached = 0, reefAlpha = 1;

  const mkRnd = (s) => () => ((s = (s * 16807) % 2147483647) / 2147483647);

  // ---------------------------------------------------------------- the reef's shape
  function buildReef() {
    segs = [];
    const base = H - 30, tall = H * 0.6;
    const colonies = W < 600
      ? [[0.5, 1, 5], [0.18, 0.66, 4], [0.82, 0.7, 4]]
      : [[0.5, 1, 5], [0.29, 0.76, 4], [0.71, 0.8, 4], [0.1, 0.52, 3], [0.9, 0.56, 3]];
    for (const [fx, scale, maxDepth] of colonies) {
      const grow = (x, y, ang, len, depth, parent) => {
        const x2 = x + Math.cos(ang) * len, y2 = y + Math.sin(ang) * len;
        const bend = (rnd() - 0.5) * 0.6 * len;
        const s = {
          x1: x, y1: y, x2, y2, depth, parent, kids: [], p: 0, state: 0, i: segs.length,
          cx: (x + x2) / 2 - Math.sin(ang) * bend, cy: (y + y2) / 2 + Math.cos(ang) * bend,
          w: Math.max(1.2, 7 * scale * Math.pow(0.68, depth)),
        };
        segs.push(s);
        if (parent) parent.kids.push(s);
        if (depth >= maxDepth) return;
        const n = depth > 0 && rnd() < 0.28 ? 3 : 2;
        const spread = 0.42 + rnd() * 0.22;
        for (let k = 0; k < n; k++) {
          if (depth > 1 && rnd() < 0.12) continue;
          let a = ang + spread * (k - (n - 1) / 2) * (n === 3 ? 0.9 : 1.2) + (rnd() - 0.5) * 0.25;
          a = Math.min(-0.3, Math.max(-Math.PI + 0.3, a)); // keep growing upward
          grow(x2, y2, a, len * (0.72 + rnd() * 0.12), depth + 1, s);
        }
      };
      grow(W * fx, base, -Math.PI / 2 + (rnd() - 0.5) * 0.25, tall * 0.27 * scale, 0, null);
    }
  }

  // ---------------------------------------------------------------- customers and agents
  function spawnCustomer(c, fadeIn) {  // a new customer fades in somewhere in open water
    c.x = rnd() * W;
    c.y = 16 + rnd() * (H * 0.86);
    c.cls = Math.floor(rnd() * 5);
    c.owner = null; c.attached = false; c.absorb = null;
    c.a = fadeIn ? 0 : 1; c.ph = rnd() * TAU; c.sp = 4 + rnd() * 8;
    return c;
  }
  function reset() {
    const dpr = window.devicePixelRatio || 1;
    W = stage.clientWidth; H = stage.clientHeight;
    canvas.width = W * dpr; canvas.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    rnd = mkRnd(seed);
    buildReef();
    customers = Array.from({ length: Math.min(520, Math.round((W * H) / 900)) }, () => spawnCustomer({}, false));
    agents = Array.from({ length: W < 600 ? 16 : 30 }, () => ({
      x: rnd() * W, y: 30 + rnd() * H * 0.6, vx: 0, vy: 0, state: "idle",
      seg: null, targets: [], got: [], trail: [], ph: rnd() * TAU, wx: 0, wy: 0,
    }));
    mails = []; cohorts = 0; reached = 0; phase = "grow"; phaseT = 0; reefAlpha = 1;
    hud.agents && (hud.agents.textContent = agents.length);
    done.classList.remove("on");
  }
  function regrow() {  // a new reef with the same swimmers
    seed = (seed * 48271) % 2147483647; rnd = mkRnd(seed);
    buildReef(); mails = []; cohorts = 0; reached = 0; phase = "grow"; phaseT = 0; reefAlpha = 1;
    for (const a of agents) { release(a); a.state = "idle"; }
    done.classList.remove("on");
  }
  function release(a) {
    for (const c of a.targets) c.owner = null;
    for (const c of a.got) { c.owner = null; c.attached = false; }
    a.targets = []; a.got = []; if (a.seg && a.seg.state === 1) a.seg.state = 0; a.seg = null;
  }

  const available = () => segs.filter((s) => s.state === 0 && (!s.parent || s.parent.p >= 1));

  function claim(a) {
    const open = available();
    if (!open.length) return false;
    let best = null, score = Infinity;
    for (const s of open) {  // lower branches first, then whichever is near
      const d = s.depth * 120 + Math.hypot(s.x1 - a.x, s.y1 - a.y) * 0.6 + rnd() * 160;
      if (d < score) { score = d; best = s; }
    }
    best.state = 1; a.seg = best;
    const cls = Math.floor(rnd() * 5), k = 3 + Math.floor(rnd() * 4);
    const pool = customers.filter((c) => c.cls === cls && !c.owner && !c.absorb && c.a > 0.6)
      .sort((p, q) => Math.hypot(p.x - a.x, p.y - a.y) - Math.hypot(q.x - a.x, q.y - a.y))
      .slice(0, k);
    pool.forEach((c) => (c.owner = a));
    a.targets = pool; a.got = []; a.state = "gather";
    return true;
  }

  function steer(a, tx, ty, speed, dt) {
    const dx = tx - a.x, dy = ty - a.y, d = Math.hypot(dx, dy) || 1;
    const slow = Math.max(0.35, Math.min(1, d / 40));
    const wob = Math.sin(clock * 5 + a.ph) * 14 * slow;
    const dvx = (dx / d) * speed * slow - (dy / d) * wob, dvy = (dy / d) * speed * slow + (dx / d) * wob;
    const k = Math.min(1, dt * 3.2);
    a.vx += (dvx - a.vx) * k; a.vy += (dvy - a.vy) * k;
    a.x += a.vx * dt; a.y += a.vy * dt;
    return d;
  }

  // ---------------------------------------------------------------- simulation step
  function update(dt) {
    clock += dt; phaseT += dt;

    for (const c of customers) {
      if (c.absorb) {  // melting into a branch of the reef
        c.absorb.t += dt;
        const t = Math.min(1, c.absorb.t / 0.9);
        c.x = lerp(c.x, c.absorb.x, Math.min(1, dt * 6)); c.y = lerp(c.y, c.absorb.y, Math.min(1, dt * 6));
        c.a = 1 - t;
        if (t >= 1) spawnCustomer(c, true);
        continue;
      }
      if (c.attached) continue;
      c.x += (Math.sin(clock * 0.3 + c.ph) * 0.6 + 0.4) * c.sp * dt;
      c.y += Math.cos(clock * 0.4 + c.ph * 1.3) * c.sp * 0.4 * dt;
      if (c.a < 1) c.a = Math.min(1, c.a + dt * 0.5);
      if (c.x > W + 6) { if (c.owner) c.x = W + 6; else c.x = -4; }
      if (c.x < -6) c.x = W + 4;
    }

    for (const a of agents) {
      a.trail.unshift(a.x, a.y); if (a.trail.length > 16) a.trail.length = 16;
      if (a.state === "idle") {
        if (phase !== "grow" || !claim(a)) {
          if (!a.wx || Math.hypot(a.wx - a.x, a.wy - a.y) < 20) { a.wx = 20 + rnd() * (W - 40); a.wy = 20 + rnd() * H * 0.5; }
          steer(a, a.wx, a.wy, 50, dt);
        }
      } else if (a.state === "gather") {
        const c = a.targets[0];
        if (!c) { a.state = "deliver"; continue; }
        if (steer(a, c.x, c.y, 150, dt) < 9) { a.targets.shift(); c.attached = true; a.got.push(c); }
      } else if (a.state === "deliver") {
        const s = a.seg;
        if (steer(a, s.x1, s.y1 - 4, 170, dt) < 10) {
          s.state = 2;
          a.got.forEach((c, i) => {
            const t = (i + 1) / (a.got.length + 1);
            const q0x = lerp(s.x1, s.cx, t), q0y = lerp(s.y1, s.cy, t), q1x = lerp(s.cx, s.x2, t), q1y = lerp(s.cy, s.y2, t);
            c.attached = false; c.owner = null; c.absorb = { x: lerp(q0x, q1x, t), y: lerp(q0y, q1y, t), t: 0 };
          });
          cohorts++; reached += a.got.length;
          mails.push({ x: s.x2, y: s.y2, t: 0, ph: rnd() * TAU });
          a.got = []; a.seg = null; a.state = "idle";
        }
      }
      // the cohort travels with its agent, circling it
      a.got.forEach((c, i) => {
        const ang = a.ph + clock * 2.2 + (i / a.got.length) * TAU, r = 6 + a.got.length * 1.2;
        c.x = lerp(c.x, a.x + Math.cos(ang) * r, Math.min(1, dt * 9));
        c.y = lerp(c.y, a.y + Math.sin(ang) * r, Math.min(1, dt * 9));
      });
    }

    for (const s of segs) if (s.state === 2 && s.p < 1) s.p = Math.min(1, s.p + dt / 0.9);
    for (const m of mails) m.t += dt;
    mails = mails.filter((m) => m.t < 3.2);

    const total = segs.length, grown = segs.reduce((n, s) => n + s.p, 0), pct = Math.round((grown / total) * 100);
    if (phase === "grow" && grown >= total - 0.001) { phase = "bloom"; phaseT = 0; done.classList.add("on"); }
    else if (phase === "bloom" && phaseT > 5) { phase = "fade"; phaseT = 0; done.classList.remove("on"); }
    else if (phase === "fade") { reefAlpha = Math.max(0, 1 - phaseT / 1.4); if (phaseT > 1.6) regrow(); }

    hud.cohorts.textContent = cohorts;
    hud.customers.textContent = reached;
    hud.pct.textContent = (phase === "fade" ? 100 : pct) + "%";
    caption.textContent = phase !== "grow" ? "Many small cohorts. One campaign."
      : pct < 12 ? "Agents fan out and find customers who look alike."
      : pct < 55 ? "Each agent turns one small cohort into one email."
      : "Cohort by cohort, the campaign takes shape.";
  }

  // ---------------------------------------------------------------- drawing
  function drawSeg(s) {
    const t = s.p;
    const q0x = lerp(s.x1, s.cx, t), q0y = lerp(s.y1, s.cy, t), q1x = lerp(s.cx, s.x2, t), q1y = lerp(s.cy, s.y2, t);
    ctx.beginPath(); ctx.moveTo(s.x1, s.y1); ctx.quadraticCurveTo(q0x, q0y, lerp(q0x, q1x, t), lerp(q0y, q1y, t));
    const shade = Math.min(1, s.depth / 5);
    ctx.strokeStyle = `rgba(${Math.round(lerp(168, 214, shade))},${Math.round(lerp(52, 88, shade))},${Math.round(lerp(34, 66, shade))},${reefAlpha})`;
    ctx.lineWidth = s.w; ctx.stroke();
  }
  function drawPolyp(s) {
    const bloom = phase === "bloom" ? 1 + 0.35 * Math.sin(phaseT * 3 + s.i) : 1;
    const pulse = 1 + 0.12 * Math.sin(clock * 2.4 + s.i);
    const r = (Math.max(1.6, s.w * 0.55) + 1) * pulse * bloom;
    ctx.fillStyle = `rgba(${CORAL_LIGHT},${0.95 * reefAlpha})`;
    ctx.beginPath(); ctx.arc(s.x2, s.y2, r, 0, TAU); ctx.fill();
    ctx.fillStyle = `rgba(${CORAL_LIGHT},${0.55 * reefAlpha})`;
    for (let k = 0; k < 7; k++) {  // tiny tentacles
      const ang = (k / 7) * TAU + clock * 0.6 + s.i, rr = r + 2.4 + Math.sin(clock * 3 + k + s.i) * 0.8;
      ctx.fillRect(s.x2 + Math.cos(ang) * rr - 0.6, s.y2 + Math.sin(ang) * rr - 0.6, 1.2, 1.2);
    }
  }
  function drawMail(m) {
    const t = m.t / 3.2, x = m.x + Math.sin(m.t * 2 + m.ph) * 6, y = m.y - m.t * 34;
    const a = Math.min(1, m.t * 4) * (1 - t);
    ctx.strokeStyle = `rgba(${CORAL},${a})`; ctx.lineWidth = 1;
    ctx.strokeRect(x - 4.5, y - 3, 9, 6);
    ctx.beginPath(); ctx.moveTo(x - 4.5, y - 3); ctx.lineTo(x, y + 0.6); ctx.lineTo(x + 4.5, y - 3); ctx.stroke();
  }

  function draw() {
    ctx.clearRect(0, 0, W, H);
    // seabed: rows of fine sand dots
    const r2 = mkRnd(3);
    ctx.fillStyle = `rgba(${INK},.22)`;
    for (let i = 0; i < W / 2.2; i++) ctx.fillRect(r2() * W, H - 30 + Math.pow(r2(), 0.7) * 26, 1.2, 1.2);

    for (const c of customers) {
      if (c.attached || c.absorb) {
        ctx.fillStyle = `rgba(${CORAL},${0.9 * c.a})`; ctx.fillRect(c.x - 1.2, c.y - 1.2, 2.4, 2.4);
      } else {
        ctx.fillStyle = `rgba(${INK},${0.4 * c.a})`; ctx.fillRect(c.x - 0.8, c.y - 0.8, 1.6, 1.6);
        if (c.owner) {  // found: a look-alike this agent is on its way to
          ctx.strokeStyle = `rgba(${CORAL},.7)`; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.arc(c.x, c.y, 3.4 + Math.sin(clock * 6) * 0.6, 0, TAU); ctx.stroke();
        }
      }
    }

    ctx.lineCap = "round";
    for (const s of segs) if (s.p > 0) drawSeg(s);
    for (const s of segs) if (s.p >= 1 && !s.kids.some((k) => k.p > 0.15)) drawPolyp(s);

    for (const a of agents) {
      if (a.got.length) {  // threads that tie a cohort together
        ctx.strokeStyle = `rgba(${CORAL},.3)`; ctx.lineWidth = 0.7; ctx.beginPath();
        for (const c of a.got) { ctx.moveTo(a.x, a.y); ctx.lineTo(c.x, c.y); }
        ctx.stroke();
      }
      for (let i = 2; i < a.trail.length; i += 2) {
        ctx.fillStyle = `rgba(${CORAL},${0.35 * (1 - i / a.trail.length)})`;
        ctx.fillRect(a.trail[i] - 0.8, a.trail[i + 1] - 0.8, 1.6, 1.6);
      }
      ctx.fillStyle = `rgba(${CORAL},.16)`; ctx.beginPath(); ctx.arc(a.x, a.y, 6, 0, TAU); ctx.fill();
      ctx.fillStyle = `rgb(${CORAL})`; ctx.beginPath(); ctx.arc(a.x, a.y, 2.8, 0, TAU); ctx.fill();
    }
    for (const m of mails) drawMail(m);
  }

  // ---------------------------------------------------------------- loop, only while on screen
  let running = false, visible = false, last = 0;
  function frame(now) {
    if (!running) return;
    update(Math.min(0.05, (now - last) / 1000 || 0)); last = now;
    draw(); requestAnimationFrame(frame);
  }
  function setRunning() {
    const want = visible && !document.hidden && !reduce;
    if (want && !running) { running = true; last = performance.now(); requestAnimationFrame(frame); }
    if (!want) running = false;
  }
  function still() {  // reduced motion: show the finished reef, no movement
    segs.forEach((s) => { s.state = 2; s.p = 1; });
    phase = "bloom"; cohorts = segs.length; reached = segs.length * 4;
    update(0); draw();
  }

  reset();
  if (reduce) still();
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; setRunning(); }).observe(stage);
  document.addEventListener("visibilitychange", setRunning);
  let lastW = W, rt;
  addEventListener("resize", () => {
    clearTimeout(rt);
    rt = setTimeout(() => {
      if (stage.clientWidth === lastW) return;
      lastW = stage.clientWidth; reset(); if (reduce) still();
    }, 200);
  });
})();
