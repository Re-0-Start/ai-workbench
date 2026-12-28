(() => {
  "use strict";
  const el = name => document.getElementById(name);
  const course = JSON.parse(el("course").textContent);
  const map = Relay.prepare(course);
  const chart = el("chart"), ctx = chart.getContext("2d");
  const terrain = new Image(), avatar = new Image();
  const controls = {U:"上", R:"右", D:"下", L:"左"};
  const arrows = {U:"↑", R:"→", D:"↓", L:"←"};
  const shortcuts = {arrowup:"U", arrowright:"R", arrowdown:"D", arrowleft:"L", w:"U", d:"R", s:"D", a:"L"};
  const history = [];
  const tau = 2 * Math.PI, tile = map.width * map.height > 800 ? 32 : 48;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  let state = Relay.start(map), hint = null, loaded = false;
  let from = state.pos, movedAt = -1000, blink = null;
  let previousFrame = 0, previousKey = 0, startPoint;
  let sound = null, audible = false;

  document.title = el("title").textContent = course.title;
  el("title").title = course.title;
  el("dimensions").textContent = map.width + " × " + map.height + "  /  " +
    (course.seed === undefined ? "CUSTOM" : "SEED " + course.seed);
  document.documentElement.style.setProperty("--ratio", map.width / map.height);
  chart.width = map.width * tile;
  chart.height = map.height * tile;
  el("budget").textContent = " / " + map.budget;
  el("best").textContent = course.best + " 步";
  el("hint").hidden = !course.hints;
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!Audio) el("sound").hidden = true;

  function tone(notes, length = 0.09) {
    if (!audible || !sound) return;
    notes.forEach((frequency, i) => {
      const osc = sound.createOscillator(), gain = sound.createGain();
      const when = sound.currentTime + i * length * 0.8;
      osc.frequency.value = frequency;
      osc.type = "sine";
      gain.gain.setValueAtTime(0.0001, when);
      gain.gain.exponentialRampToValueAtTime(0.065, when + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, when + length);
      osc.connect(gain);
      gain.connect(sound.destination);
      osc.start(when);
      osc.stop(when + length + 0.005);
    });
  }
  el("sound").addEventListener("click", async () => {
    try {
      if (!sound) sound = new Audio();
      if (sound.state === "suspended") await sound.resume();
      audible = !audible;
      el("sound").setAttribute("aria-pressed", String(audible));
      el("soundText").textContent = audible ? "音效开" : "音效关";
      el("muted").setAttribute("d", audible ? "M16 9q3 3 0 6m3-9q6 6 0 12" : "m16 9 6 6m0-6-6 6");
      tone([440, 660]);
    } catch {
      el("sound").hidden = true;
    }
  });

  const center = index => [index % map.width + 0.5, Math.floor(index / map.width) + 0.5];
  function disc(x, y, r, fill, stroke = null, weight = 0.05) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, tau);
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = weight; ctx.stroke(); }
  }

  function render(now) {
    if (!loaded) return;
    const still = reduced.matches;
    const t = still ? 0 : now / 1000;
    const delta = still ? 1 : Math.min(1, Math.max(0, (now - movedAt) / 110));
    const progress = 1 - Math.pow(1 - delta, 3);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(terrain, 0, 0, chart.width, chart.height);
    ctx.setTransform(tile, 0, 0, tile, 0, 0);
    ctx.lineCap = "round";
    const [gx, gy] = center(map.exit);
    const pulse = 0.5 + 0.5 * Math.cos(t * 3);
    disc(gx, gy, 0.39 + pulse * 0.04, "#75f1ce17");
    disc(gx, gy, 0.31, "#144844", "#75f1ce", 0.065);
    if (state.left === 0) {
      disc(gx, gy, 0.42 + pulse * 0.06, null, "#75f1ce77", 0.035);
    }
    ctx.strokeStyle = "#ecfff9";
    ctx.lineWidth = 0.06;
    ctx.beginPath();
    ctx.moveTo(gx - 0.055, gy - 0.12);
    ctx.lineTo(gx + 0.08, gy);
    ctx.lineTo(gx - 0.055, gy + 0.12);
    ctx.stroke();
    for (const pos of map.stars) {
      const [x, centerY] = center(pos);
      if ((state.left & map.bits[pos]) === 0) {
        disc(x, centerY, 0.09, "#8a744a", "#e9bd6a", 0.025);
        continue;
      }
      const y = centerY + Math.sin(t * 2.6 + pos) * 0.045;
      disc(x, y, 0.41 + 0.04 * pulse, "#ffaf3c17");
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(Math.PI / 4);
      ctx.fillStyle = "#f5a744";
      ctx.fillRect(-0.22, -0.22, 0.44, 0.44);
      ctx.lineWidth = 0.045;
      ctx.strokeStyle = "#ffe8a4";
      ctx.strokeRect(-0.2, -0.2, 0.4, 0.4);
      ctx.fillStyle = "#fff5ca";
      ctx.fillRect(-0.08, -0.08, 0.16, 0.16);
      ctx.restore();
    }
    if (hint) {
      const [x, y] = center(map.neighbors[state.pos][hint.direction]);
      disc(x, y, 0.38, "#082839", "#c8fff0", 0.05);
      ctx.fillStyle = "#c8fff0";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = "bold 0.59px sans-serif";
      ctx.fillText(arrows[hint.direction], x, y);
    }
    const [ax, ay] = center(from), [bx, by] = center(state.pos);
    const x = ax + (bx - ax) * progress, y = ay + (by - ay) * progress;
    disc(x, y, 0.47, "#75f1ce12");
    const i = Math.floor(t * 8) % course.frameCount;
    const side = avatar.height;
    ctx.drawImage(avatar, i * side, 0, side, side, x - 0.5, y - 0.5, 1, 1);
    if (blink && !still && now - blink.time < 430) {
      const [cx, cy] = center(blink.pos);
      const q = (now - blink.time) / 430;
      ctx.globalAlpha = Math.max(0, 1 - q);
      disc(cx, cy, 0.27 + 0.61 * q, null, blink.color, 0.07);
      ctx.globalAlpha = 1;
    }
  }

  function animate(now) {
    if (!reduced.matches && !document.hidden && state.state === "playing" &&
        now - previousFrame >= (now - movedAt < 180 ? 15 : 44)) {
      render(now);
      previousFrame = now;
    }
    window.requestAnimationFrame(animate);
  }

  function refresh(message) {
    const stats = Relay.summary(map, state);
    const finished = state.state !== "playing";
    el("remaining").textContent = stats.remaining;
    el("bar").style.width = (stats.remaining * 100 / map.budget) + "%";
    el("charge").classList.toggle("low", stats.remaining <= map.budget / 5);
    el("collected").textContent = stats.collected + " / " + map.stars.length;
    el("hint").disabled = finished;
    el("undo").disabled = history.length === 0;
    for (const key of Object.keys(controls)) el("key" + key).disabled = finished;
    el("overlay").hidden = !finished;
    if (finished) {
      const won = state.state === "won";
      el("signal").textContent = won ? "SIGNAL RECEIVED" : "POWER DEPLETED";
      el("finishTitle").textContent = won ? "成功返航" : "航程耗尽";
      el("finishInfo").textContent = won
        ? "共用 " + state.steps + " 步，" + (state.steps === course.best ? "刚好是最短航程！" : "最短航程 " + course.best + " 步。")
        : "可以撤回一步，换条航线继续尝试。";
      message = won ? "信号已送达。还想试试更短的路线吗？" : "航程耗尽。撤回可恢复步数。";
    }
    el("message").textContent = message || (state.left === 0
      ? "航线就绪，前往绿色圆环出口。"
      : "点亮所有金色信标，再驶向绿色圆环出口。");
    chart.setAttribute("aria-label", "潜航器位于第 " + (stats.position[1] + 1) + " 行第 " + (stats.position[0] + 1) +
      " 列，剩余 " + stats.remaining + " 步。可向" +
      Object.keys(map.neighbors[state.pos]).map(key => controls[key]).join("、") + "移动。");
    render(performance.now());
  }

  function move(direction) {
    if (!loaded || state.state !== "playing") return;
    const now = performance.now(), before = state;
    state = Relay.move(map, state, direction);
    hint = null;
    if (state.pos === before.pos) {
      blink = {pos: state.pos, time: now, color: "#ff976a"};
      tone([155], 0.08);
      refresh("前方有礁石，换个方向试试。");
      return;
    }
    history.push(before);
    from = before.pos;
    movedAt = now;
    const lit = state.left !== before.left;
    if (lit) blink = {pos: state.pos, time: now, color: "#ffc568"};
    if (state.state !== "playing") {
      movedAt = -1000;
      tone(state.state === "won" ? [440, 554, 659, 880] : [349, 294, 196], 0.16);
    } else if (lit) tone([587, 880], 0.13);
    else tone([310], 0.05);
    if (state.pos === map.exit && state.left) refresh("出口已找到。还需要点亮余下的金色信标。");
    else if (lit && state.left) refresh("已点亮一枚信标，继续寻找下一枚。");
    else refresh();
  }

  function restore(reset) {
    if (!reset && !history.length) return;
    state = reset ? Relay.start(map) : history.pop();
    if (reset) history.length = 0;
    movedAt = -1000;
    from = state.pos;
    hint = blink = null;
    refresh();
    tone([392, 330]);
  }

  function suggest() {
    if (!course.hints || state.state !== "playing") return;
    hint = Relay.hint(map, state);
    if (!hint) return;
    refresh(hint.distance > map.budget - state.steps
      ? "最少还要 " + hint.distance + " 步，建议撤回几步。"
      : "向" + controls[hint.direction] + "移动，最少还要 " + hint.distance + " 步。");
    tone([660]);
  }

  for (const key of Object.keys(controls)) el("key" + key).addEventListener("click", () => move(key));
  for (const id of ["undo", "back"]) el(id).addEventListener("click", () => restore(false));
  for (const id of ["reset", "again"]) el(id).addEventListener("click", () => restore(true));
  el("hint").addEventListener("click", suggest);
  window.addEventListener("keydown", event => {
    if (event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    const key = event.key.toLowerCase();
    const direction = shortcuts[key];
    if (direction) {
      event.preventDefault();
      if (event.repeat && performance.now() - previousKey < 92) return;
      previousKey = performance.now();
      el("key" + direction).classList.add("pressed");
      move(direction);
    } else if (!event.repeat) {
      if (key === "r") restore(true);
      if (key === "z") restore(false);
      if (key === "h") suggest();
    }
  });
  window.addEventListener("keyup", event => {
    const direction = shortcuts[event.key.toLowerCase()];
    if (direction) el("key" + direction).classList.remove("pressed");
  });
  window.addEventListener("blur", () => {
    for (const key of Object.keys(controls)) el("key" + key).classList.remove("pressed");
  });
  chart.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    startPoint = [event.clientX, event.clientY];
    chart.setPointerCapture(event.pointerId);
  });
  chart.addEventListener("pointercancel", () => { startPoint = null; });
  chart.addEventListener("pointerup", event => {
    if (!startPoint || !event.isPrimary) return;
    const dx = event.clientX - startPoint[0], dy = event.clientY - startPoint[1];
    startPoint = null;
    if (Math.max(Math.abs(dx), Math.abs(dy)) >= 12) {
      move(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "R" : "L") : (dy > 0 ? "D" : "U"));
    } else {
      const bounds = chart.getBoundingClientRect();
      const x = Math.floor((event.clientX - bounds.left) / bounds.width * map.width);
      const y = Math.floor((event.clientY - bounds.top) / bounds.height * map.height);
      const offsetX = x - state.pos % map.width, offsetY = y - Math.floor(state.pos / map.width);
      if (Math.abs(offsetX) + Math.abs(offsetY) === 1) {
        move(offsetX === 0 ? (offsetY > 0 ? "D" : "U") : (offsetX > 0 ? "R" : "L"));
      }
    }
  });

  let outstanding = 2;
  terrain.onload = avatar.onload = () => {
    if (--outstanding > 0) return;
    loaded = true;
    refresh();
    window.requestAnimationFrame(animate);
  };
  terrain.onerror = avatar.onerror = () => {
    el("message").textContent = "内嵌图像未能载入，请重新导出。";
  };
  terrain.src = course.terrain;
  avatar.src = course.avatar;
})();
