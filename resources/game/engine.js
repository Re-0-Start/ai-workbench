"use strict";

// Pure rules shared by the offline page and the headless verification harness.
const Relay = (() => {
  const offsets = {U: [0, -1], R: [1, 0], D: [0, 1], L: [-1, 0]};

  function prepare(course) {
    const {rows, budget} = course;
    const width = rows[0].length, height = rows.length;
    const stars = [], bits = new Uint16Array(width * height);
    const neighbors = Array.from({length: width * height}, () => ({}));
    let spawn, exit;
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const i = y * width + x, cell = rows[y][x];
        if (cell === "#") continue;
        if (cell === "S") spawn = i;
        if (cell === "E") exit = i;
        if (cell === "*") {
          bits[i] = 1 << stars.length;
          stars.push(i);
        }
        for (const [key, [dx, dy]] of Object.entries(offsets)) {
          const nx = x + dx, ny = y + dy;
          if (nx >= 0 && nx < width && ny >= 0 && ny < height && rows[ny][nx] !== "#") {
            neighbors[i][key] = ny * width + nx;
          }
        }
      }
    }

    // Reverse breadth-first searches give the distance from any square to each objective.
    const distances = [...stars, exit].map(target => {
      const d = new Int32Array(width * height).fill(-1);
      const queue = [target];
      d[target] = 0;
      for (let head = 0; head < queue.length; head++) {
        const i = queue[head];
        for (const next of Object.values(neighbors[i])) {
          if (d[next] >= 0) continue;
          d[next] = d[i] + 1;
          queue.push(next);
        }
      }
      return d;
    });
    const memo = new Map();
    function distance(pos, remaining) {
      if (remaining === 0) return distances[stars.length][pos];
      const cacheKey = pos * 256 + remaining;
      if (memo.has(cacheKey)) return memo.get(cacheKey);
      let best = Infinity;
      for (let i = 0; i < stars.length; i++) {
        const bit = 1 << i;
        if ((remaining & bit) === 0) continue;
        best = Math.min(best, distances[i][pos] + distance(stars[i], remaining ^ bit));
      }
      memo.set(cacheKey, best);
      return best;
    }
    return {width, height, budget, spawn, exit, stars, bits, neighbors, distance};
  }

  function start(map) {
    return {pos: map.spawn, left: (1 << map.stars.length) - 1, steps: 0, blocked: 0, state: "playing"};
  }

  function move(map, state, direction) {
    if (state.state !== "playing") return state;
    const pos = map.neighbors[state.pos][direction];
    if (!Number.isInteger(pos)) return {...state, blocked: state.blocked + 1};
    const left = state.left & ~map.bits[pos], steps = state.steps + 1;
    const won = left === 0 && pos === map.exit;
    return {pos, left, steps, blocked: state.blocked,
            state: won ? "won" : steps >= map.budget ? "lost" : "playing"};
  }

  function summary(map, state) {
    const {pos, left, steps, blocked} = state;
    return {state: state.state, position: [pos % map.width, Math.floor(pos / map.width)],
            collected: map.stars.filter(i => (left & map.bits[i]) === 0).length,
            steps, blocked, remaining: map.budget - steps};
  }

  function hint(map, state) {
    if (state.state !== "playing") return null;
    const distance = map.distance(state.pos, state.left);
    for (const [dir, pos] of Object.entries(map.neighbors[state.pos])) {
      if (map.distance(pos, state.left & ~map.bits[pos]) + 1 === distance) {
        return {direction: dir, distance};
      }
    }
    return null;
  }

  return Object.freeze({prepare, start, move, summary, hint});
})();

if (typeof module !== "undefined" && module.exports) module.exports = Relay;
