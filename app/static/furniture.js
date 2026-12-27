// Clay-style furniture built from simple shapes. Every builder makes the item centred on the floor, width along
// x, depth along z, with its back towards -z (the plan's "top").
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/RoundedBoxGeometry.js';

const M = (color, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.92, metalness: 0, ...extra });
export const MAT = {
  body: M(0x56526a),
  dark: M(0x3c394c),
  soft: M(0x7a7592),
  cloth: M(0xd6d0e4),
  pillow: M(0xeeeaf6),
  wood: M(0x7d7793),
  white: M(0xe7e3f0, { roughness: 0.6 }),
  counter: M(0xcac4da),
  top: M(0x8f8aa4),
  screen: M(0x23212f, { roughness: 0.4 }),
  water: M(0xa9c3e6, { roughness: 0.2, transparent: true, opacity: 0.75 }),
  glass: M(0xc9d6f0, { roughness: 0.1, transparent: true, opacity: 0.28, depthWrite: false }),
  leaf: M(0x6f8f78),
  rug: M(0x8c86a3),
  metal: M(0xb8b3c8, { roughness: 0.5 }),
};

function box(g, w, h, d, mat, x = 0, y = 0, z = 0, round = 0) {
  const geo = round > 0 ? new RoundedBoxGeometry(w, h, d, 2, Math.min(round, w / 2, h / 2, d / 2)) : new THREE.BoxGeometry(w, h, d);
  const m = new THREE.Mesh(geo, mat);
  m.position.set(x, y + h / 2, z);
  g.add(m);
  return m;
}
function cyl(g, r, h, mat, x = 0, y = 0, z = 0, sx = 1, sz = 1, seg = 20) {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), mat);
  m.position.set(x, y + h / 2, z);
  m.scale.set(sx, 1, sz);
  g.add(m);
  return m;
}

function chair(g, x, z, rot) {
  const c = new THREE.Group();
  box(c, 0.44, 0.42, 0.42, MAT.body, 0, 0, 0.02);
  box(c, 0.46, 0.06, 0.46, MAT.soft, 0, 0.42, 0.02, 0.02);
  box(c, 0.46, 0.46, 0.06, MAT.body, 0, 0.46, -0.2, 0.02);
  c.position.set(x, 0, z);
  c.rotation.y = rot;
  g.add(c);
}
function chairsAround(g, w, d, gap = 0.12) {
  const n = Math.max(1, Math.floor(w / 0.62));
  for (let i = 0; i < n; i++) {
    const x = -w / 2 + (i + 0.5) * (w / n);
    chair(g, x, -d / 2 - 0.22 - gap, 0);
    chair(g, x, d / 2 + 0.22 + gap, Math.PI);
  }
  if (w > 1.4) {
    chair(g, -w / 2 - 0.25 - gap, 0, Math.PI / 2);
    chair(g, w / 2 + 0.25 + gap, 0, -Math.PI / 2);
  }
}
function sofa(g, w, d, seats) {
  box(g, w, 0.4, d, MAT.body, 0, 0, 0, 0.06);
  box(g, w, 0.42, 0.22, MAT.body, 0, 0.38, -d / 2 + 0.11, 0.06);
  box(g, 0.18, 0.24, d, MAT.body, -w / 2 + 0.09, 0.38, 0, 0.06);
  box(g, 0.18, 0.24, d, MAT.body, w / 2 - 0.09, 0.38, 0, 0.06);
  const inner = w - 0.36;
  for (let i = 0; i < seats; i++) {
    const cw = inner / seats - 0.03;
    box(g, cw, 0.12, d - 0.3, MAT.soft, -inner / 2 + (i + 0.5) * (inner / seats), 0.4, 0.06, 0.05);
  }
}

const B = {
  bed_double(g, w, d) {
    box(g, w, 0.3, d, MAT.body, 0, 0, 0, 0.04);
    box(g, w - 0.06, 0.2, d - 0.12, MAT.cloth, 0, 0.3, 0.04, 0.06);
    box(g, w - 0.02, 0.07, d * 0.6, MAT.soft, 0, 0.48, d / 2 - d * 0.3 - 0.02, 0.03);
    box(g, w * 0.38, 0.12, 0.34, MAT.pillow, -w * 0.22, 0.5, -d / 2 + 0.3, 0.05);
    box(g, w * 0.38, 0.12, 0.34, MAT.pillow, w * 0.22, 0.5, -d / 2 + 0.3, 0.05);
    box(g, w + 0.06, 0.95, 0.08, MAT.dark, 0, 0.2, -d / 2 + 0.02, 0.02);
  },
  bed_single(g, w, d) {
    box(g, w, 0.3, d, MAT.body, 0, 0, 0, 0.04);
    box(g, w - 0.06, 0.2, d - 0.12, MAT.cloth, 0, 0.3, 0.04, 0.06);
    box(g, w - 0.02, 0.07, d * 0.6, MAT.soft, 0, 0.48, d / 2 - d * 0.3 - 0.02, 0.03);
    box(g, w * 0.7, 0.12, 0.32, MAT.pillow, 0, 0.5, -d / 2 + 0.28, 0.05);
    box(g, w + 0.04, 0.8, 0.07, MAT.dark, 0, 0.2, -d / 2 + 0.02, 0.02);
  },
  nightstand(g, w, d) { box(g, w, 0.5, d, MAT.wood, 0, 0, 0, 0.02); },
  wardrobe(g, w, d) {
    box(g, w, 2.2, d, MAT.wood);
    const n = Math.max(2, Math.round(w / 0.55));
    for (let i = 1; i < n; i++) box(g, 0.015, 2.1, 0.01, MAT.dark, -w / 2 + (i * w) / n, 0.05, d / 2 + 0.002);
  },
  dresser(g, w, d) { box(g, w, 0.8, d, MAT.wood, 0, 0, 0, 0.02); },
  sofa(g, w, d) { sofa(g, w, d, Math.max(2, Math.round((w - 0.4) / 0.7))); },
  outdoor_sofa(g, w, d) { sofa(g, w, d, Math.max(2, Math.round((w - 0.4) / 0.7))); },
  armchair(g, w, d) { sofa(g, w, d, 1); },
  coffee_table(g, w, d) {
    box(g, w - 0.12, 0.33, d - 0.12, MAT.dark);
    box(g, w, 0.05, d, MAT.wood, 0, 0.33, 0, 0.02);
  },
  tv_unit(g, w, d) {
    box(g, w, 0.45, d, MAT.wood, 0, 0, 0, 0.02);
    box(g, Math.min(w * 0.8, 1.6), 0.62, 0.05, MAT.screen, 0, 0.6, -d / 2 + 0.08);
  },
  rug(g, w, d) { box(g, w, 0.015, d, MAT.rug, 0, 0, 0, 0.005); },
  dining_table(g, w, d) {
    box(g, w, 0.05, d, MAT.wood, 0, 0.7, 0, 0.02);
    for (const [sx, sz] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) box(g, 0.06, 0.7, 0.06, MAT.dark, sx * (w / 2 - 0.1), 0, sz * (d / 2 - 0.1));
    chairsAround(g, w, d);
  },
  outdoor_table(g, w, d) { B.dining_table(g, w, d); },
  chair(g) { chair(g, 0, 0, 0); },
  desk(g, w, d) {
    box(g, w, 0.04, d, MAT.wood, 0, 0.72, 0, 0.01);
    box(g, 0.04, 0.72, d, MAT.dark, -w / 2 + 0.02);
    box(g, 0.04, 0.72, d, MAT.dark, w / 2 - 0.02);
    box(g, 0.5, 0.32, 0.03, MAT.screen, 0, 0.76, -d / 2 + 0.12);
  },
  bookshelf(g, w, d) {
    box(g, w, 1.9, d, MAT.wood);
    for (let i = 1; i < 5; i++) box(g, w - 0.04, 0.02, 0.01, MAT.dark, 0, i * 0.38, d / 2 + 0.002);
  },
  shelves(g, w, d) { B.bookshelf(g, w, d); },
  kitchen_counter(g, w, d) {
    box(g, w, 0.86, d, MAT.counter);
    box(g, w + 0.02, 0.04, d + 0.02, MAT.top, 0, 0.86);
    box(g, w, 0.7, 0.35, MAT.counter, 0, 1.45, -d / 2 + 0.175);
  },
  kitchen_island(g, w, d) {
    box(g, w, 0.86, d, MAT.counter);
    box(g, w + 0.06, 0.04, d + 0.06, MAT.top, 0, 0.86);
  },
  fridge(g, w, d) {
    box(g, w, 1.95, d, MAT.metal, 0, 0, 0, 0.03);
    box(g, 0.02, 0.5, 0.03, MAT.dark, w / 2 - 0.1, 1.1, d / 2 + 0.01);
  },
  cooker(g, w, d) {
    box(g, w * 0.85, 0.012, d * 0.8, MAT.screen, 0, 0.905, 0);
    for (const [sx, sz] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) cyl(g, 0.08, 0.004, MAT.dark, sx * w * 0.2, 0.918, sz * d * 0.18);
  },
  toilet(g, w, d) {
    box(g, w * 0.95, 0.38, 0.18, MAT.white, 0, 0.4, -d / 2 + 0.09, 0.04);
    cyl(g, w * 0.46, 0.4, MAT.white, 0, 0, 0.06, 1, 1.35);
    cyl(g, w * 0.47, 0.03, MAT.white, 0, 0.4, 0.06, 1, 1.35);
  },
  sink(g, w, d) {
    box(g, w, 0.82, d, MAT.wood, 0, 0, 0, 0.02);
    box(g, w + 0.02, 0.04, d + 0.02, MAT.white, 0, 0.82);
    cyl(g, Math.min(w, d) * 0.32, 0.012, MAT.water, 0, 0.86, 0.03, 1.3, 1);
    box(g, w, 0.7, 0.03, MAT.glass, 0, 1.0, -d / 2 + 0.02);
  },
  bathtub(g, w, d) {
    box(g, w, 0.55, d, MAT.white, 0, 0, 0, 0.08);
    box(g, w - 0.16, 0.02, d - 0.16, MAT.water, 0, 0.535);
  },
  shower(g, w, d) {
    box(g, w, 0.05, d, MAT.white);
    box(g, w, 2.0, 0.02, MAT.glass, 0, 0.05, d / 2 - 0.01);
    box(g, 0.02, 2.0, d, MAT.glass, w / 2 - 0.01, 0.05, 0);
  },
  washing_machine(g, w, d) {
    box(g, w, 0.85, d, MAT.white, 0, 0, 0, 0.03);
    const door = cyl(g, w * 0.3, 0.02, MAT.screen, 0, 0.42, d / 2 + 0.005);
    door.rotation.x = Math.PI / 2;
    door.position.y = 0.42;
  },
  plant(g, w) {
    cyl(g, w * 0.32, 0.36, MAT.soft, 0, 0, 0, 1, 1, 16);
    for (const [x, y, z, r] of [[0, 0.62, 0, 0.26], [0.1, 0.8, 0.05, 0.18], [-0.08, 0.75, -0.06, 0.17]]) {
      const m = new THREE.Mesh(new THREE.IcosahedronGeometry(r * w * 2, 0), MAT.leaf);
      m.position.set(x * w * 2, y, z * w * 2);
      g.add(m);
    }
  },
  column(g, w) {
    cyl(g, w * 0.5, 0.08, MAT.white);
    cyl(g, w * 0.38, 2.0, MAT.white, 0, 0.08);
    cyl(g, w * 0.5, 0.12, MAT.white, 0, 2.08);
  },
  bench(g, w, d) {
    box(g, w, 0.4, d, MAT.wood, 0, 0, 0, 0.02);
    const n = Math.max(3, Math.round(d / 0.12));
    for (let i = 1; i < n; i++) box(g, w - 0.02, 0.006, 0.015, MAT.dark, 0, 0.4, -d / 2 + (i * d) / n);
  },
  open_shelves(g, w, d) {
    for (const y of [0.3, 0.85, 1.4, 1.95]) box(g, w, 0.04, d, MAT.wood, 0, y);
  },
  booth(g, w, d) {
    // a curved bench built round a small round table, open at the front
    const n = 11, seat = 0.48, rx = w / 2 - seat / 2, rz = d - seat / 2 - 0.05;
    for (let i = 0; i < n; i++) {
      const a = Math.PI * ((i + 0.5) / n);
      const c = new THREE.Group();
      const len = (Math.PI * (rx + rz) / 2) / n + 0.14;
      box(c, len, 0.42, seat, MAT.body, 0, 0, 0, 0.03);
      box(c, len - 0.02, 0.08, seat - 0.04, MAT.soft, 0, 0.42, 0.02, 0.03);
      box(c, len + 0.03, 0.62, 0.12, MAT.body, 0, 0.42, -seat / 2 + 0.06, 0.03);
      c.position.set(Math.cos(a) * rx, 0, d / 2 - Math.sin(a) * rz);
      c.rotation.y = Math.atan2(-Math.cos(a) * rz, Math.sin(a) * rx);
      g.add(c);
    }
    cyl(g, 0.06, 0.7, MAT.dark, 0, 0, d / 2 - 0.1);
    cyl(g, Math.min(0.55, w * 0.22), 0.05, MAT.wood, 0, 0.7, d / 2 - 0.1, 1, 1, 32);
  },
  outdoor_lounger(g, w, d) {
    box(g, w, 0.28, d * 0.7, MAT.body, 0, 0, d * 0.15, 0.04);
    box(g, w - 0.06, 0.06, d * 0.68, MAT.cloth, 0, 0.28, d * 0.15, 0.03);
    const back = box(g, w, 0.07, d * 0.34, MAT.cloth, 0, 0.3, -d * 0.32, 0.03);
    back.rotation.x = 0.6;
    back.position.y = 0.48;
  },
};

export function buildItem(item) {
  const g = new THREE.Group();
  (B[item.type] || B.dresser)(g, item.width, item.depth);
  g.position.set(item.x, 0, item.y);
  g.rotation.y = -THREE.MathUtils.degToRad(item.rotation);
  return g;
}
