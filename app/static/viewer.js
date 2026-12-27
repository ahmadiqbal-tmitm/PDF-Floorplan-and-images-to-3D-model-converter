// The 3D home: clay-style rooms, walls with doors and windows, furniture, device pins and room labels.
// Plan coordinates (x across, y down, metres) become three.js (x, height, z = y).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/CSS2DRenderer.js';
import { mergeGeometries } from 'three/addons/BufferGeometryUtils.js';
import { buildItem, MAT } from './furniture.js';
import { icons } from './icons.js';
import { passage, pointInPoly } from './nav.js';
import { Walk } from './walk.js';

const C = {
  floor: 0xcfc8e2, floorSel: 0xf1edfb, floorWet: 0xbdb7d2, deck: 0x8a84a0, deckSel: 0xa59fbd,
  slab: 0x4b4761, wall: 0x9c97b0, wallTop: 0x5f5b72, parapet: 0x8b86a0, glass: 0xc8d6f2,
};
const WET = new Set(['bathroom', 'toilet', 'laundry']);
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

function glowTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, 'rgba(255,255,255,1)');
  grd.addColorStop(0.35, 'rgba(255,255,255,0.45)');
  grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
function deckTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 256;
  const g = c.getContext('2d');
  g.fillStyle = '#ffffff';
  g.fillRect(0, 0, 256, 256);
  g.fillStyle = 'rgba(40,30,60,0.16)';
  for (let i = 0; i < 8; i++) g.fillRect(0, i * 32, 256, 2);
  for (let i = 0; i < 8; i++) g.fillRect(((i * 97) % 256), i * 32, 2, 32);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(0.5, 0.5);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export class Viewer {
  constructor(container, home, { onRoom, onDevice, onWalk = () => {} }) {
    this.el = container;
    this.home = home;
    this.onRoom = onRoom;
    this.onDevice = onDevice;
    this.onWalk = onWalk;
    this.selected = null;
    this.mode = '3d';
    this.placing = null;
    this.tween = null;
    this.wallScale = 1;
    this.glowTex = glowTexture();
    window.__viewer = this;   // handy for checking things from the browser console

    const b = home.bounds;
    this.size = Math.max(b[2] - b[0], b[3] - b[1], 6);
    this.center = new THREE.Vector3((b[0] + b[2]) / 2, 0, (b[1] + b[3]) / 2);

    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(this.renderer.domElement);

    this.labels = new CSS2DRenderer();
    this.labels.domElement.className = 'labels-layer';
    container.appendChild(this.labels.domElement);

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(34, 1, 0.1, 400);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.maxPolarAngle = 1.38;
    this.controls.minDistance = 2.5;
    this.controls.maxDistance = this.size * 3.2;
    this.controls.screenSpacePanning = true;
    this.controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
    this.controls.addEventListener('start', () => { this.tween = null; });

    this.lights();
    this.build();
    this.resize();
    this.homeView(false);
    this.walk = new Walk(this);
    this.bind();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(container);
    this.loop = this.loop.bind(this);
    this.raf = requestAnimationFrame(this.loop);
  }

  lights() {
    this.scene.add(new THREE.HemisphereLight(0xe8e2ff, 0x3a3652, 1.8));
    const sun = new THREE.DirectionalLight(0xffffff, 1.55);
    const s = this.size;
    sun.position.set(this.center.x + s * 0.45, s * 1.1, this.center.z + s * 0.75);
    sun.target.position.copy(this.center);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    const cam = sun.shadow.camera;
    cam.left = -s * 0.75; cam.right = s * 0.75; cam.top = s * 0.75; cam.bottom = -s * 0.75;
    cam.near = 1; cam.far = s * 4;
    sun.shadow.bias = -0.0006;
    sun.shadow.normalBias = 0.03;
    sun.shadow.radius = 4;
    this.scene.add(sun, sun.target);
    const fill = new THREE.DirectionalLight(0xb9b4ff, 0.35);
    fill.position.set(this.center.x - s, s * 0.6, this.center.z - s * 0.5);
    this.scene.add(fill);
    this.sun = sun;
    this.keep = new Set(this.scene.children);     // the lights survive a rebuild
  }

  // ---------- building ---------------------------------------------------------------------------------
  build() {
    const h = this.home;
    this.floors = [];
    this.roomObjs = {};
    const deckTex = deckTexture();
    const slabMat = new THREE.MeshStandardMaterial({ color: C.slab, roughness: 1 });
    for (const r of h.rooms) {
      // shapes are drawn with y flipped and turned flat face-up, so plan (x, y) lands on three.js (x, 0, y)
      const shape = new THREE.Shape(r.outline.map(([x, y]) => new THREE.Vector2(x, -y)));
      // slab under the floor (seen from the side)
      const slab = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: 0.3, bevelEnabled: false }), slabMat);
      slab.rotation.x = -Math.PI / 2;
      slab.position.y = -0.3;
      this.scene.add(slab);
      const base = r.outdoor ? C.deck : WET.has(r.kind) ? C.floorWet : C.floor;
      const mat = new THREE.MeshStandardMaterial({ color: base, roughness: 0.95, map: r.outdoor ? deckTex : null });
      const floor = new THREE.Mesh(new THREE.ShapeGeometry(shape), mat);
      floor.rotation.x = -Math.PI / 2;
      floor.position.y = 0.012;
      floor.receiveShadow = true;
      floor.userData.key = r.key;
      floor.userData.base = base;
      this.scene.add(floor);
      this.floors.push(floor);
      // outline shown when selected
      const pts = r.outline.map(([x, y]) => new THREE.Vector3(x, 0.03, y));
      pts.push(pts[0].clone());
      const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0 }));
      this.scene.add(line);
      this.roomObjs[r.key] = { room: r, floor, line, label: null };
    }
    this.buildWalls();
    this.buildFurniture();
    this.buildLabels();
    this.buildDevices();
  }

  buildWalls() {
    const side = new THREE.MeshStandardMaterial({ color: C.wall, roughness: 0.9 });
    const top = new THREE.MeshStandardMaterial({ color: C.wallTop, roughness: 0.9 });
    const para = new THREE.MeshStandardMaterial({ color: C.parapet, roughness: 0.9 });
    const glassMat = new THREE.MeshStandardMaterial({ color: C.glass, roughness: 0.05, transparent: true, opacity: 0.3, depthWrite: false });
    const parts = { side: [], top: [], para: [], glass: [], frame: [], trim: [] };
    this.doors = [];
    const doorMat = new THREE.MeshStandardMaterial({ color: 0xdcd6ea, roughness: 0.8 });
    const add = (bucket, w, hgt, t, cx, cy, cz, ang) => {
      if (w <= 0.01 || hgt <= 0.01) return;
      const g = new THREE.BoxGeometry(w, hgt, t);
      g.rotateY(ang);
      g.translate(cx, cy, cz);
      parts[bucket].push(g);
    };
    for (const w of this.home.walls) {
      const [ax, ay] = w.a, [bx, by] = w.b;
      const dx = bx - ax, dy = by - ay;
      const L = Math.hypot(dx, dy);
      if (L < 0.02) continue;
      const ux = dx / L, uy = dy / L;
      const ang = Math.atan2(-dy, dx);
      const H = w.height, T = w.thickness;
      const bucket = w.kind === 'parapet' ? 'para' : 'side';
      const piece = (t0, t1, y0, y1, b = bucket, th = T) => {
        const m = (t0 + t1) / 2;
        add(b, t1 - t0, y1 - y0, th, ax + ux * m, (y0 + y1) / 2, ay + uy * m, ang);
      };
      // extend solid ends a little so corners close
      const ext = w.kind === 'parapet' ? 0.07 : T / 2;
      let t = -ext;
      // skirting and cornice along solid wall, seen when walking through
      const trims = (t0, t1) => {
        if (w.kind === 'parapet' || L < 1) return;            // not on posts
        piece(t0, t1, 0, 0.11, 'trim', T + 0.03);
        piece(t0, t1, H - 0.1, H, 'trim', T + 0.07);
      };
      // a run of floor-to-ceiling glass in thin dark frames
      const glazing = (t0, t1, top) => {
        const n = Math.max(1, Math.round((t1 - t0) / 1.05));
        piece(t0, t1, 0.04, top, 'glass', 0.03);
        for (let i = 0; i <= n; i++) {
          const m = Math.min(t1 - 0.02, Math.max(t0 + 0.02, t0 + ((t1 - t0) * i) / n));
          piece(m - 0.02, m + 0.02, 0.04, top, 'frame', 0.06);
        }
        piece(t0, t1, top - 0.05, top, 'frame', 0.06);
        piece(t0, t1, 0.04, 0.1, 'frame', 0.06);
      };
      for (const o of w.openings) {
        const way = passage(this.home, w, o);
        piece(t, o.t0, 0, H);
        trims(t, o.t0);
        if (o.kind !== 'full_window') piece(o.t0, o.t1, H - 0.1, H, 'trim', T + 0.07);      // the cornice runs on over doors and arches
        if (o.kind === 'window') piece(o.t0, o.t1, 0, 0.11, 'trim', T + 0.03);
        if (o.kind === 'window') {
          piece(o.t0, o.t1, 0, 0.9);
          piece(o.t0, o.t1, 2.15, H);
          piece(o.t0, o.t1, 0.9, 2.15, 'glass', 0.03);
        } else if (o.kind === 'full_window') {
          // floor-to-ceiling glass with thin frames
          piece(o.t0, o.t1, 0, 0.04);
          piece(o.t0, o.t1, H - 0.06, H);
          glazing(o.t0, way ? way[0] : o.t1, H - 0.06);     // onto a terrace, half of it is slid open
        } else if (o.kind === 'glass_door') {
          piece(o.t0, o.t1, 2.4, H);
          if (!way || way[0] > o.t0) glazing(o.t0, way ? way[0] : o.t1, 2.4);
        } else if (o.kind === 'arch') {
          // an open archway: the wall above it is cut to a curve
          const aw = o.t1 - o.t0, rise = Math.min(aw / 2, 0.7), crown = Math.min(H - 0.2, 2.6), spring = crown - rise;
          const s = new THREE.Shape();
          s.moveTo(0, spring);
          for (let i = 1; i <= 24; i++) {
            const a = Math.PI * (1 - i / 24);
            s.lineTo(aw / 2 + Math.cos(a) * aw / 2, spring + Math.sin(a) * rise);
          }
          s.lineTo(aw, H);
          s.lineTo(0, H);
          s.closePath();
          const g = new THREE.ExtrudeGeometry(s, { depth: T, bevelEnabled: false });
          g.translate(o.t0, 0, -T / 2);
          g.rotateY(ang);
          g.translate(ax, 0, ay);
          parts[bucket].push(g);
        } else if (o.kind === 'opening') {
          piece(o.t0, o.t1, Math.min(H, 2.4), H);   // a doorway or archway with no door
        } else {
          piece(o.t0, o.t1, 2.1, H);
          // the door itself, hinged at one end and left a little open
          const dw = o.t1 - o.t0 - 0.04;
          const leaf = new THREE.BoxGeometry(dw, 2.04, 0.04);
          leaf.translate(dw / 2, 1.03, 0);
          const door = new THREE.Mesh(leaf, doorMat);
          door.castShadow = door.receiveShadow = true;
          for (const z of [-0.05, 0.05]) {
            const knob = new THREE.Mesh(new THREE.SphereGeometry(0.03, 12, 8), MAT.dark);
            knob.position.set(dw - 0.07, 1.0, z);
            door.add(knob);
          }
          door.position.set(ax + ux * (o.t0 + 0.02), 0.01, ay + uy * (o.t0 + 0.02));
          // swing it into a room, never out of the home
          const tip = (a) => [door.position.x + Math.cos(a) * dw * 0.5, door.position.z - Math.sin(a) * dw * 0.5];
          const sign = this.home.rooms.some((r) => pointInPoly(tip(ang + 0.55), r.outline)) ? 1 : -1;
          door.rotation.y = ang + 0.55 * sign;
          this.doors.push({ mesh: door, shut: ang, sign, width: dw, way: !!way });
        }
        t = o.t1;
      }
      piece(t, L + ext, 0, H);
      trims(t, L + ext);
      // a darker cap on top of full-height walls, like the reference model
      if (w.kind !== 'parapet') {
        const m = (L) / 2;
        add('top', L + 2 * ext, 0.02, T + 0.002, ax + ux * m, H + 0.01, ay + uy * m, ang);
      }
    }
    this.walls = new THREE.Group();
    const mk = (list, mat, shadow = true) => {
      if (!list.length) return;
      const mesh = new THREE.Mesh(mergeGeometries(list.map((g) => (g.index ? g.toNonIndexed() : g))), mat);
      mesh.castShadow = shadow;
      mesh.receiveShadow = shadow;
      this.walls.add(mesh);
    };
    this.wallMat = side;
    mk(parts.side, side);
    mk(parts.top, top, false);
    mk(parts.para, para);
    mk(parts.glass, glassMat, false);
    mk(parts.frame, new THREE.MeshStandardMaterial({ color: 0x35323f, roughness: 0.6 }));
    mk(parts.trim, new THREE.MeshStandardMaterial({ color: 0xc9c3d8, roughness: 0.85 }), false);
    this.trim = parts.trim.length ? this.walls.children[this.walls.children.length - 1] : null;
    if (this.trim) this.trim.visible = false;
    for (const d of this.doors) this.walls.add(d.mesh);
    this.scene.add(this.walls);
  }

  buildFurniture() {
    // build each item, then merge everything by material so phones draw it quickly
    const byMat = new Map();
    const tmp = new THREE.Group();
    for (const it of this.home.furniture) tmp.add(buildItem(it));
    tmp.updateMatrixWorld(true);
    tmp.traverse((o) => {
      if (!o.isMesh) return;
      const g = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry.clone();
      g.applyMatrix4(o.matrixWorld);
      for (const k of Object.keys(g.attributes)) if (!['position', 'normal', 'uv'].includes(k)) g.deleteAttribute(k);
      if (!g.attributes.uv) g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(g.attributes.position.count * 2), 2));
      if (!byMat.has(o.material)) byMat.set(o.material, []);
      byMat.get(o.material).push(g);
    });
    this.furniture = new THREE.Group();
    for (const [mat, list] of byMat) {
      const mesh = new THREE.Mesh(mergeGeometries(list), mat);
      mesh.castShadow = !mat.transparent;
      mesh.receiveShadow = true;
      this.furniture.add(mesh);
    }
    this.scene.add(this.furniture);
    // curtains are drawn with the devices (they open and close)
  }

  buildLabels() {
    for (const r of this.home.rooms) {
      const el = document.createElement('div');
      el.className = 'room-label' + (r.area_m2 < 7 ? ' small' : '');
      el.textContent = r.name;
      el.addEventListener('pointerup', (e) => { e.stopPropagation(); this.onRoom(r.key); });
      el.addEventListener('pointerdown', (e) => e.stopPropagation());
      const obj = new CSS2DObject(el);
      obj.position.set(r.label[0], 0.35, r.label[1]);
      this.scene.add(obj);
      this.roomObjs[r.key].label = obj;
      this.roomObjs[r.key].labelEl = el;
    }
  }

  buildDevices() {
    this.devObjs = {};
    for (const d of this.home.devices) this.addDevice(d);
  }

  addDevice(d) {
    const el = document.createElement('button');
    el.className = 'pin' + (d.category === 'ac' ? ' cool' : '');
    el.innerHTML = icons[d.category] || icons.light;
    el.title = d.name;
    el.addEventListener('pointerup', (e) => { e.stopPropagation(); this.onDevice(d.id); });
    el.addEventListener('pointerdown', (e) => e.stopPropagation());
    const obj = new CSS2DObject(el);
    obj.position.set(d.x, d.z ?? 1.5, d.y);
    this.scene.add(obj);
    const rec = { d, obj, el, glow: null, curtain: null };
    this.devObjs[d.id] = rec;
    if (d.category === 'light' || d.category === 'lamp' || d.category === 'ac') {
      const size = d.category === 'light' ? 3.4 : d.category === 'lamp' ? 2.0 : 2.2;
      const color = d.category === 'ac' ? 0x6fb6ff : 0xff9a2e;
      const glow = new THREE.Mesh(new THREE.PlaneGeometry(size, size), new THREE.MeshBasicMaterial({
        map: this.glowTex, color, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false }));
      glow.rotation.x = -Math.PI / 2;
      glow.position.set(d.x, 0.04, d.y);
      this.scene.add(glow);
      rec.glow = glow;
    }
    if (d.category === 'curtain') rec.curtain = this.makeCurtain(d);
    this.updateDevice(d);
  }

  removeDevice(id) {
    const r = this.devObjs[id];
    if (!r) return;
    r.obj.removeFromParent();
    r.el.remove();
    r.glow?.removeFromParent();
    r.curtain?.group.removeFromParent();
    delete this.devObjs[id];
  }

  makeCurtain(d) {
    // find the wall the curtain hangs on, and which side of it the room is
    let best = null;
    for (const w of this.home.walls) {
      const [ax, ay] = w.a, [bx, by] = w.b;
      const L = Math.hypot(bx - ax, by - ay);
      if (L < 0.3 || w.kind === 'parapet') continue;
      const ux = (bx - ax) / L, uy = (by - ay) / L;
      const t = (d.x - ax) * ux + (d.y - ay) * uy;
      const off = (d.x - ax) * uy - (d.y - ay) * ux;
      if (t < -0.3 || t > L + 0.3) continue;
      if (!best || Math.abs(off) < Math.abs(best.off)) best = { w, ux, uy, t, off, L };
    }
    if (!best || Math.abs(best.off) > 1.2) return null;
    const room = this.roomObjs[d.room]?.room;
    const nx = best.uy, ny = -best.ux;                // normal of the wall
    let sgn = 1;
    if (room) {
      const test = [d.x + nx * 0.4, d.y + ny * 0.4];
      sgn = pointInPoly(test, room.outline) ? 1 : -1;
    }
    const opening = best.w.openings.find((o) => best.t > o.t0 - 0.2 && best.t < o.t1 + 0.2);
    const width = opening ? Math.min(3.2, o_w(opening) + 0.4) : 1.8;
    const mid = opening ? (opening.t0 + opening.t1) / 2 : best.t;
    const cx = best.w.a[0] + best.ux * mid + nx * sgn * (best.w.thickness / 2 + 0.07);
    const cy = best.w.a[1] + best.uy * mid + ny * sgn * (best.w.thickness / 2 + 0.07);
    const group = new THREE.Group();
    group.position.set(cx, 0, cy);
    group.rotation.y = Math.atan2(-best.uy, best.ux);
    const panel = () => {
      const g = new THREE.Group();
      for (let i = 0; i < 4; i++) {
        const m = new THREE.Mesh(new THREE.BoxGeometry(0.1, 2.3, 0.05), MAT.pillow);
        m.position.set(0.05 + i * 0.09, 0.08 + 1.15, (i % 2) * 0.035);
        m.castShadow = true;
        g.add(m);
      }
      return g;
    };
    const left = panel(), right = panel();
    group.add(left, right);
    this.scene.add(group);
    return { group, left, right, width };
    function o_w(o) { return o.t1 - o.t0; }
  }

  updateDevice(d) {
    const r = this.devObjs[d.id];
    if (!r) return;
    r.d = d;
    const s = d.state || {};
    const on = d.category === 'curtain' ? (s.open ?? 100) > 0 : d.category === 'voice_spot' ? s.on !== false : !!s.on;
    r.el.classList.toggle('on', on && d.category !== 'curtain' && d.category !== 'voice_spot');
    if (r.glow) {
      const level = d.category === 'ac' ? 0.3 : 0.18 + 0.42 * ((s.brightness ?? 80) / 100);
      r.glow.material.opacity = on ? level : 0;
    }
    if (r.curtain) {
      // open 100 = pushed to the sides, 0 = drawn across
      const { left, right, width } = r.curtain;
      const open = (s.open ?? 100) / 100;
      const span = width / 2;
      const spread = 0.12 + (1 - open) * (span - 0.12);   // how wide each panel is
      left.scale.x = spread / 0.42;
      right.scale.x = spread / 0.42;
      left.position.x = -span;
      right.position.x = span - spread;
    }
  }

  // ---------- views & selection --------------------------------------------------------------------------
  setMode(mode) {
    this.mode = mode;
    this.walk.leave();
    const target = mode === 'plan' ? 0.35 : 1;
    this.animateWalls(target);
    if (mode === 'plan') this.flyTo(this.center.clone(), new THREE.Vector3(this.center.x, this.fitDistance(this.size * 1.08), this.center.z + 0.01));
    else this.homeView(true);
  }

  fitDistance(span) {
    // distance at which `span` metres fill the narrower side of the part of the screen not under the panel
    const w = this.el.clientWidth || 1, h = this.el.clientHeight || 1;
    const { right = 0, bottom = 0 } = this.inset || {};
    const tv = Math.tan(THREE.MathUtils.degToRad(this.baseFov) / 2);
    const th = tv * this.camera.aspect;
    const t = Math.min(tv * Math.max(0.2, (h - bottom) / h), th * Math.max(0.2, (w - right) / w));
    return (span / 2) / t;
  }

  homeView(animate = true) {
    // on a tall phone screen, turn the view so the home's long side runs up the screen
    const b = this.home.bounds;
    const w = b[2] - b[0], dpt = b[3] - b[1];
    const tall = this.camera.aspect < 0.9;
    const dir = tall ? (w >= dpt ? new THREE.Vector3(0.6, 0.95, 0.28) : new THREE.Vector3(0.28, 0.95, 0.6))
      : new THREE.Vector3(0.42, 0.78, 0.62);
    dir.normalize();
    const radius = Math.hypot(w, dpt) / 2;
    const vfov = THREE.MathUtils.degToRad(this.baseFov);
    const hfov = 2 * Math.atan(Math.tan(vfov / 2) * this.camera.aspect);
    const d = (radius / Math.sin(Math.min(vfov, hfov) / 2)) * (tall ? 0.6 : 0.78);
    const pos = this.center.clone().add(dir.multiplyScalar(d));
    if (animate) this.flyTo(this.center.clone(), pos);
    else { this.camera.position.copy(pos); this.controls.target.copy(this.center); this.controls.update(); }
  }

  frameRooms(keys) {
    if (!keys.length) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const k of keys) for (const [x, y] of this.roomObjs[k].room.outline) {
      x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
    }
    const c = new THREE.Vector3((x0 + x1) / 2, 0, (y0 + y1) / 2);
    const span = Math.max(x1 - x0, y1 - y0, 3.5);
    // keep the current direction of view, come closer
    const dir = this.camera.position.clone().sub(this.controls.target).normalize();
    if (this.mode === 'plan') dir.set(0, 1, 0.0001).normalize();
    else if (dir.y < 0.8) { dir.y = 1.05; dir.normalize(); }
    const dist = this.fitDistance(span * 1.8 + 3);
    this.flyTo(c, c.clone().add(dir.multiplyScalar(dist)));
  }

  // Part of the screen is covered by the panel: shift the picture so its middle is the middle of what is left.
  setInset(right = 0, bottom = 0) {
    this.inset = { right, bottom };
    this.applyInset();
  }

  applyInset() {
    const w = this.el.clientWidth, h = this.el.clientHeight;
    const { right = 0, bottom = 0 } = this.inset || {};
    if (right || bottom) this.camera.setViewOffset(w, h, right / 2, bottom / 2, w, h);
    else this.camera.clearViewOffset();
    this.camera.updateProjectionMatrix();
  }

  // Draw the home again after it changed (a room fix or undo), keeping the camera where it is.
  rebuild(home) {
    for (const o of [...this.scene.children]) {
      if (this.keep.has(o)) continue;
      this.scene.remove(o);                          // labels and pins take their page elements with them
      o.traverse((c) => { if (c.geometry) c.geometry.dispose(); });
    }
    this.home = home;
    this.build();
    this.walk.rebuilt();
    const sel = this.selected;
    this.selected = null;
    if (sel && this.roomObjs[sel]) this.select(sel, false);
  }

  select(key, fly = true) {
    this.selected = key;
    if (this.walk.active) return;                   // inside, the room is all around you: nothing to highlight
    for (const [k, o] of Object.entries(this.roomObjs)) {
      const sel = k === key;
      const r = o.room;
      o.floor.material.color.setHex(sel ? (r.outdoor ? C.deckSel : C.floorSel) : o.floor.userData.base);
      o.floor.material.emissive.setHex(sel ? 0x2c2546 : 0x000000);
      o.line.material.opacity = sel ? 0.9 : 0;
      o.labelEl.classList.toggle('sel', sel);
    }
    for (const r of Object.values(this.devObjs)) r.el.classList.toggle('dim', !!key && r.d.room !== key);
    if (key && fly) this.frameRooms([key]);
  }

  flyTo(target, pos, ms = 750) {
    this.tween = { t0: performance.now(), ms, fromT: this.controls.target.clone(), fromP: this.camera.position.clone(), toT: target, toP: pos };
  }

  animateWalls(to) {
    this.wallAnim = { from: this.wallScale, to, t0: performance.now() };
  }

  startPlacing(roomKey, done) {
    this.placing = { roomKey, done };
  }

  // ---------- input & loop -----------------------------------------------------------------------------
  bind() {
    const ray = new THREE.Raycaster();
    let down = null;
    const dom = this.renderer.domElement;
    dom.addEventListener('pointerdown', (e) => { down = { x: e.clientX, y: e.clientY, t: performance.now() }; });
    dom.addEventListener('pointerup', (e) => {
      if (!down) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      const quick = performance.now() - down.t < 600;
      down = null;
      if (moved > 8 || !quick || this.walk.active) return;
      const rect = dom.getBoundingClientRect();
      const p = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
      ray.setFromCamera(p, this.camera);
      const hit = ray.intersectObjects(this.floors, false)[0];
      const key = hit?.object.userData.key || null;
      if (this.placing) {
        const pl = this.placing;
        if (hit && key === pl.roomKey) { this.placing = null; pl.done(hit.point.x, hit.point.z); }
        return;
      }
      this.onRoom(key);
    });
  }

  resize() {
    const w = this.el.clientWidth, h = this.el.clientHeight;
    if (!w || !h) return;
    this.camera.aspect = w / h;
    this.baseFov = w < h ? 40 : 32;
    this.camera.fov = this.walk?.active ? this.walk.fov() : this.baseFov;
    this.applyInset();
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = w + 'px';
    this.renderer.domElement.style.height = h + 'px';
    this.labels.setSize(w, h);
  }

  loop(now) {
    this.raf = requestAnimationFrame(this.loop);
    if (this.tween) {
      const k = Math.min(1, (now - this.tween.t0) / this.tween.ms);
      const e = ease(k);
      this.controls.target.lerpVectors(this.tween.fromT, this.tween.toT, e);
      this.camera.position.lerpVectors(this.tween.fromP, this.tween.toP, e);
      if (k >= 1) this.tween = null;
    }
    if (this.wallAnim) {
      const k = Math.min(1, (now - this.wallAnim.t0) / 600);
      this.wallScale = this.wallAnim.from + (this.wallAnim.to - this.wallAnim.from) * ease(k);
      this.walls.scale.y = this.wallScale;
      if (k >= 1) this.wallAnim = null;
    }
    const dt = Math.min(0.05, (now - (this._last || now)) / 1000);
    this._last = now;
    if (this.walk.active) this.walk.update(now, dt);
    else {
      if (Math.abs(this.camera.fov - this.baseFov) > 0.05) {          // stepping back out: ease the lens back too
        this.camera.fov += (this.baseFov - this.camera.fov) * (1 - Math.exp(-dt * 6));
        this.camera.updateProjectionMatrix();
      }
      this.controls.update();
    }
    if (!this._lastLabel || now - this._lastLabel > 120) { this._lastLabel = now; this.updateLabels(); }
    this.renderer.render(this.scene, this.camera);
    this.labels.render(this.scene, this.camera);
  }

  updateLabels() {
    if (this.walk.active) return this.walk.updateLabels();
    // show a room's name only when the room is big enough on screen to hold it
    const w = this.el.clientWidth, h = this.el.clientHeight;
    const v = new THREE.Vector3();
    const roomPx = {};
    for (const [k, o] of Object.entries(this.roomObjs)) {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const [x, y] of o.room.outline) {
        v.set(x, 0, y).project(this.camera);
        const sx = (v.x * 0.5 + 0.5) * w, sy = (-v.y * 0.5 + 0.5) * h;
        x0 = Math.min(x0, sx); x1 = Math.max(x1, sx); y0 = Math.min(y0, sy); y1 = Math.max(y1, sy);
      }
      const px = Math.min(x1 - x0, (y1 - y0) * 1.6);
      roomPx[k] = px;
      const need = o.room.name.length * (o.room.area_m2 < 7 ? 6 : 7) + 18;
      o.labelEl.classList.toggle('off', !(k === this.selected || px > need));
    }
    // one main light per room in the overview; everything once a room is close or selected
    const firstLight = {};
    for (const r of Object.values(this.devObjs)) if (r.d.category === 'light' && !firstLight[r.d.room]) firstLight[r.d.room] = r.d.id;
    for (const r of Object.values(this.devObjs)) {
      const on = r.el.classList.contains('on');
      const px = roomPx[r.d.room] || 0;
      const need = on ? 80 : firstLight[r.d.room] === r.d.id ? 110 : 300;
      const show = r.d.room === this.selected || px > need;
      r.el.style.visibility = show && !this.walk.choosing ? 'visible' : 'hidden';
    }
  }

  dispose() {
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    this.walk.dispose();
    this.controls.dispose();
    this.renderer.dispose();
    this.el.innerHTML = '';
  }
}
