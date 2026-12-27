// Where a person can stand and walk in the home, worked out from the walls and furniture.
// Everything here is flat plan geometry in metres (x across, y down); it has no 3D or page code in it.

const CELL = 0.1;               // size of the walking grid
const BODY = 0.22;              // how close the eye may come to a wall or a piece of furniture
const ROOMY = 0.32;             // the gap wanted when cutting a corner
const OPEN = new Set(['entrance', 'corridor', 'living', 'dining', 'kitchen', 'family']);   // rooms whose view on into the next is worth seeing
const FLAT = new Set(['rug']);  // things you can walk over

export function pointInPoly([x, y], poly) {
  let hit = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [x1, y1] = poly[i], [x2, y2] = poly[j];
    if ((y1 > y) !== (y2 > y) && x < x1 + ((y - y1) * (x2 - x1)) / (y2 - y1)) hit = !hit;
  }
  return hit;
}

const roomAt = (home, p) => home.rooms.find((r) => pointInPoly(p, r.outline)) || null;

// The part of an opening a person can walk through, as [from, to] along the wall, or null.
// Wide glass onto a terrace slides: one half stays, the other half is the way out.
export function passage(home, w, o) {
  const width = o.t1 - o.t0;
  if (o.kind === 'window' || width < 0.6 || w.kind === 'parapet') return null;
  const [ax, ay] = w.a, [bx, by] = w.b;
  const L = Math.hypot(bx - ax, by - ay) || 1;
  const ux = (bx - ax) / L, uy = (by - ay) / L, m = (o.t0 + o.t1) / 2, n = w.thickness / 2 + 0.3;
  const A = roomAt(home, [ax + ux * m - uy * n, ay + uy * m + ux * n]);
  const B = roomAt(home, [ax + ux * m + uy * n, ay + uy * m - ux * n]);
  if (!A || !B || A === B) return null;                     // the front door, or glass onto nothing
  if (o.kind === 'full_window' || o.kind === 'glass_door') {
    if (!!A.outdoor === !!B.outdoor) return o.kind === 'glass_door' ? [o.t0, o.t1] : null;
    if (width >= 1.5) return [m, o.t1 - 0.04];
    return o.kind === 'glass_door' ? [o.t0, o.t1] : null;
  }
  return [o.t0, o.t1];
}

function gap(p, b) {            // distance from a point to a turned rectangle (0 inside it)
  const dx = p[0] - b.x, dy = p[1] - b.y;
  const lx = Math.abs(dx * b.ux + dy * b.uy) - b.hw, ly = Math.abs(-dx * b.uy + dy * b.ux) - b.hd;
  return Math.hypot(Math.max(lx, 0), Math.max(ly, 0));
}

export class Nav {
  constructor(home) {
    this.home = home;
    const b = home.bounds;
    this.x0 = b[0] - 0.5; this.y0 = b[1] - 0.5;
    this.w = Math.ceil((b[2] - b[0] + 1) / CELL); this.h = Math.ceil((b[3] - b[1] + 1) / CELL);
    this.solids();
    this.fill();
    this.findPortals();
    this.spots = {};
  }

  solids() {
    this.wallBoxes = []; this.itemBoxes = []; this.gates = [];
    for (const w of this.home.walls) {
      const [ax, ay] = w.a, [bx, by] = w.b, L = Math.hypot(bx - ax, by - ay);
      if (L < 0.02) continue;
      const ux = (bx - ax) / L, uy = (by - ay) / L;
      const put = (list, t0, t1, hd, extra) => {
        if (t1 - t0 > 0.01) list.push({ x: ax + ux * (t0 + t1) / 2, y: ay + uy * (t0 + t1) / 2, ux, uy, hw: (t1 - t0) / 2, hd, ...extra });
      };
      const ext = w.kind === 'parapet' ? 0.07 : w.thickness / 2;
      let t = -ext;
      for (const o of w.openings) {
        const way = passage(this.home, w, o);
        if (!way) continue;
        put(this.wallBoxes, t, way[0], w.thickness / 2);
        put(this.gates, way[0], way[1], w.thickness / 2);
        t = way[1];
      }
      put(this.wallBoxes, t, L + ext, w.thickness / 2);
    }
    for (const f of this.home.furniture) {
      if (FLAT.has(f.type)) continue;
      const a = (f.rotation * Math.PI) / 180;
      const seats = f.type === 'dining_table' || f.type === 'outdoor_table';     // its chairs take room too
      this.itemBoxes.push({ x: f.x, y: f.y, ux: Math.cos(a), uy: Math.sin(a), hw: f.width / 2 + (seats ? 0.45 : 0), hd: f.depth / 2 + (seats ? 0.45 : 0) });
    }
  }

  fill() {
    const n = this.w * this.h;
    this.room = new Int16Array(n).fill(-1);      // which room each square is in
    this.wall = new Uint8Array(n);               // inside a wall (or shut glass)
    this.item = new Uint8Array(n);               // under furniture
    this.free = new Float32Array(n);             // room to the nearest thing, up to 1 m
    const boxes = this.home.rooms.map((r) => {
      const xs = r.outline.map((p) => p[0]), ys = r.outline.map((p) => p[1]);
      return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    });
    for (let j = 0; j < this.h; j++) for (let i = 0; i < this.w; i++) {
      const k = j * this.w + i, p = [this.x0 + (i + 0.5) * CELL, this.y0 + (j + 0.5) * CELL];
      for (let r = 0; r < boxes.length; r++) {
        const q = boxes[r];
        if (p[0] < q[0] || p[0] > q[2] || p[1] < q[1] || p[1] > q[3]) continue;
        if (pointInPoly(p, this.home.rooms[r].outline)) { this.room[k] = r; break; }
      }
      let gate = 9;
      for (const g of this.gates) gate = Math.min(gate, gap(p, g));
      if (this.room[k] < 0 && gate > 0.02) continue;
      let d = 1;
      for (const w of this.wallBoxes) { d = Math.min(d, gap(p, w)); if (d === 0) break; }
      if (d === 0) { this.wall[k] = 1; continue; }
      for (const f of this.itemBoxes) {
        const g = gap(p, f);
        if (g === 0) this.item[k] = 1;
        // furniture never shuts a doorway: right beside one it does not count
        if (gate > 0.45) d = Math.min(d, g);
      }
      this.free[k] = d;
    }
    // squares in the thickness of a doorway belong to the nearest room, so rooms join up
    for (let pass = 0; pass < 6; pass++) for (let k = 0; k < n; k++) {
      if (this.room[k] >= 0 || !this.free[k]) continue;
      const near = [k - 1, k + 1, k - this.w, k + this.w].find((q) => this.room[q] >= 0);
      if (near !== undefined) this.room[k] = this.room[near];
    }
  }

  index(x, y) {
    const i = Math.floor((x - this.x0) / CELL), j = Math.floor((y - this.y0) / CELL);
    return i < 0 || j < 0 || i >= this.w || j >= this.h ? -1 : j * this.w + i;
  }
  point(k) { return [this.x0 + ((k % this.w) + 0.5) * CELL, this.y0 + (Math.floor(k / this.w) + 0.5) * CELL]; }
  ok(k) { return k >= 0 && this.room[k] >= 0 && this.free[k] >= BODY; }
  canStand(x, y) { return this.ok(this.index(x, y)); }
  roomKey(x, y) { const k = this.index(x, y); return k >= 0 && this.room[k] >= 0 ? this.home.rooms[this.room[k]].key : null; }

  // The closest place to stand, within reach metres (optionally in one room).
  nearest(x, y, reach = 1.2, roomKey = null) {
    let best = null, bd = reach;
    const n = Math.ceil(reach / CELL), ci = Math.floor((x - this.x0) / CELL), cj = Math.floor((y - this.y0) / CELL);
    for (let j = Math.max(0, cj - n); j <= Math.min(this.h - 1, cj + n); j++) for (let i = Math.max(0, ci - n); i <= Math.min(this.w - 1, ci + n); i++) {
      const k = j * this.w + i;
      if (!this.ok(k) || (roomKey && this.home.rooms[this.room[k]].key !== roomKey)) continue;
      const p = this.point(k), d = Math.hypot(p[0] - x, p[1] - y);
      if (d < bd) { bd = d; best = p; }
    }
    return best;
  }

  // Can you see from a to b, with no wall between?
  sees(a, b) {
    const L = Math.hypot(b[0] - a[0], b[1] - a[1]), n = Math.ceil(L / 0.06);
    for (let i = 1; i < n; i++) {
      const k = this.index(a[0] + ((b[0] - a[0]) * i) / n, a[1] + ((b[1] - a[1]) * i) / n);
      if (k < 0 || this.wall[k]) return false;
    }
    return true;
  }
  clearRun(a, b) {
    const L = Math.hypot(b[0] - a[0], b[1] - a[1]), n = Math.max(1, Math.ceil(L / 0.05));
    for (let i = 0; i <= n; i++) {
      const k = this.index(a[0] + ((b[0] - a[0]) * i) / n, a[1] + ((b[1] - a[1]) * i) / n);
      if (k < 0 || this.room[k] < 0 || this.free[k] < ROOMY) return false;
    }
    return true;
  }

  // The way on foot from a to b: a list of points, or null when there is none (A* over the grid, then pulled straight).
  path(a, b) {
    const A = this.nearest(a[0], a[1], 1.5), B = this.nearest(b[0], b[1], 1.5);
    if (!A || !B) return null;
    const s = this.index(A[0], A[1]), g = this.index(B[0], B[1]), W = this.w;
    const cost = new Float32Array(this.w * this.h).fill(Infinity), from = new Int32Array(this.w * this.h).fill(-1);
    const heap = [[0, s]];
    const push = (e) => { heap.push(e); let i = heap.length - 1; while (i) { const p = (i - 1) >> 1; if (heap[p][0] <= heap[i][0]) break; [heap[p], heap[i]] = [heap[i], heap[p]]; i = p; } };
    const pop = () => {
      const top = heap[0], last = heap.pop();
      if (heap.length) { heap[0] = last; let i = 0; for (;;) { let c = 2 * i + 1; if (c >= heap.length) break; if (c + 1 < heap.length && heap[c + 1][0] < heap[c][0]) c++; if (heap[i][0] <= heap[c][0]) break; [heap[i], heap[c]] = [heap[c], heap[i]]; i = c; } }
      return top;
    };
    const far = (k) => Math.hypot((k % W) - (g % W), Math.floor(k / W) - Math.floor(g / W));
    cost[s] = 0;
    while (heap.length) {
      const [, k] = pop();
      if (k === g) break;
      for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) {
        if (!di && !dj) continue;
        const q = k + di + dj * W;
        if (!this.ok(q) || (di && dj && (!this.ok(k + di) || !this.ok(k + dj * W)))) continue;
        const c = cost[k] + Math.hypot(di, dj) * (1 + 4 * Math.max(0, 0.5 - this.free[q]));   // keep to the middle
        if (c < cost[q] - 1e-4) { cost[q] = c; from[q] = k; push([c + far(q), q]); }
      }
    }
    if (from[g] < 0 && g !== s) return null;
    const cells = [];
    for (let k = g; k >= 0; k = from[k]) cells.push(this.point(k));
    cells.reverse();
    const out = [a];
    for (let i = 0; i < cells.length - 1;) {
      let j = cells.length - 1;
      while (j > i + 1 && !this.clearRun(cells[i], cells[j])) j -= j - i > 12 ? 4 : 1;
      out.push(cells[j]);
      i = j;
    }
    if (out.length === 1) out.push(B);
    return out;
  }

  // Doorways, arches and open edges: every place one room leads to another.
  findPortals() {
    const pairs = new Map();
    for (let k = 0; k < this.room.length; k++) {
      if (!this.ok(k)) continue;
      for (const q of [k + 1, k + this.w]) {
        if (!this.ok(q) || this.room[q] === this.room[k]) continue;
        const [r, s] = [this.room[k], this.room[q]].sort((m, n) => m - n), id = `${r}-${s}`;
        const p = this.point(k), t = this.point(q);
        if (!pairs.has(id)) pairs.set(id, { r, s, pts: [] });
        pairs.get(id).pts.push([(p[0] + t[0]) / 2, (p[1] + t[1]) / 2]);
      }
    }
    this.portals = [];
    for (const { r, s, pts } of pairs.values()) {
      const left = [...pts];
      while (left.length) {                       // points that touch are one doorway
        const group = [left.pop()];
        for (let i = 0; i < group.length; i++) for (let j = left.length - 1; j >= 0; j--)
          if (Math.hypot(left[j][0] - group[i][0], left[j][1] - group[i][1]) < 0.25) group.push(left.splice(j, 1)[0]);
        const cx = group.reduce((m, p) => m + p[0], 0) / group.length, cy = group.reduce((m, p) => m + p[1], 0) / group.length;
        const mid = group.reduce((m, p) => (Math.hypot(p[0] - cx, p[1] - cy) < Math.hypot(m[0] - cx, m[1] - cy) ? p : m));
        this.portals.push({ rooms: [this.home.rooms[r].key, this.home.rooms[s].key], at: mid });
      }
    }
  }

  // How far you can see from a point in one direction, and how soon furniture gets in the way.
  // The room you stand in counts most: a view on through a doorway adds a little, so it does not win by itself.
  look(p, yaw) {
    const dx = -Math.sin(yaw), dy = -Math.cos(yaw), here = this.room[this.index(p[0], p[1])];
    const on = OPEN.has(this.home.rooms[here]?.kind) ? 2 : 0;
    let item = 9, edge = 0;
    for (let d = CELL; d < 9; d += CELL) {
      const k = this.index(p[0] + dx * d, p[1] + dy * d);
      if (k < 0 || this.wall[k]) return [d, item];
      if (!edge && this.room[k] !== here) edge = d;
      if (edge && d > edge + on) return [edge + on, item];
      if (this.item[k]) item = Math.min(item, d);
    }
    return [9, item];
  }
  viewScore(p, yaw) {
    let s = 0;
    for (let i = -4; i <= 4; i++) {
      const [d, item] = this.look(p, yaw + i * 0.14);
      s += Math.min(d, 7) - (item < 1.1 ? 2 : 0) - (d < 1.2 ? 1.5 : 0) + (item >= 1 && item < 4 ? 1.6 : 0);       // facing the furniture
    }
    return s / 9;
  }
  bestYaw(p, near = null, within = Math.PI) {
    let best = near ?? 0, bs = -Infinity;
    for (let i = 0; i < 24; i++) {
      const yaw = (i / 24) * Math.PI * 2 - Math.PI;
      const turn = near === null ? 0 : Math.abs(Math.atan2(Math.sin(yaw - near), Math.cos(yaw - near)));
      if (turn > within) continue;
      const s = this.viewScore(p, yaw) - turn * 0.8;
      if (s > bs) { bs = s; best = yaw; }
    }
    return best;
  }

  // The place in a room with the best view of it, and which way to face there.
  spot(key) {
    if (this.spots[key]) return this.spots[key];
    const ri = this.home.rooms.findIndex((r) => r.key === key);
    let best = null;
    const every = this.home.rooms[ri].area_m2 > 12 ? 4 : 2;
    for (const need of [0.4, BODY]) {
      for (let j = 0; j < this.h; j += every) for (let i = 0; i < this.w; i += every) {
        const k = j * this.w + i;
        if (this.room[k] !== ri || this.free[k] < need) continue;
        const p = this.point(k);
        if (this.portals.some((q) => Math.hypot(q.at[0] - p[0], q.at[1] - p[1]) < 0.45)) continue;    // not in a doorway
        const yaw = this.bestYaw(p), s = this.viewScore(p, yaw) + Math.min(this.free[k], 0.8) * 1.5;
        if (!best || s > best.s) best = { p, yaw, s };
      }
      if (best) break;
    }
    if (!best) { const p = this.home.rooms[ri].label; best = { p, yaw: this.bestYaw(p), s: 0 }; }
    return (this.spots[key] = best);
  }
}
