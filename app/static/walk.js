// The walk-through: standing in the home at eye height, looking around by dragging, and walking by clicking
// the floor, a doorway tag or the little map. It borrows the Viewer's scene and camera.
import * as THREE from 'three';
import { CSS2DObject } from 'three/addons/CSS2DRenderer.js';
import { Nav } from './nav.js';
import { icons } from './icons.js';

const EYE = 1.6;
const SPEED = 2.6;              // metres a second, a little faster for long walks
const WET = new Set(['bathroom', 'toilet', 'laundry']);
const PASSING = new Set(['corridor', 'entrance', 'kitchen', 'living', 'dining', 'family', 'office']);
const smooth = (t) => t * t * (3 - 2 * t);
const turn = (a, b) => Math.atan2(Math.sin(b - a), Math.cos(b - a));     // shortest way round from a to b
const calm = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function canvasTexture(size, draw, metres) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  draw(c.getContext('2d'), size);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(1 / metres, 1 / metres);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
// herringbone boards for dry rooms: each board is 4 units long and 1 wide, repeating every 8 units
function herringbone() {
  return canvasTexture(512, (g, S) => {
    const u = S / 8;
    g.fillStyle = '#f3eee9';
    g.fillRect(0, 0, S, S);
    const tones = ['#fbf4ea', '#f1e7da', '#e8dccd', '#f6ece0', '#ede1d2'];
    const board = (x, y, w, h, n) => {
      for (const ox of [-8, 0, 8]) for (const oy of [-8, 0, 8]) {
        g.fillStyle = tones[n % tones.length];
        g.fillRect((x + ox) * u, (y + oy) * u, w * u, h * u);
        g.strokeStyle = 'rgba(70,52,60,0.22)';
        g.lineWidth = 1.5;
        g.strokeRect((x + ox) * u, (y + oy) * u, w * u, h * u);
      }
    };
    for (let i = 0; i < 8; i++) { board(i, i, 4, 1, i * 3); board(i + 4, i + 1 - 4, 1, 4, i * 3 + 2); }
  }, 1.0);
}
function tiles() {
  return canvasTexture(256, (g, S) => {
    g.fillStyle = '#f1eef7';
    g.fillRect(0, 0, S, S);
    g.fillStyle = '#e6e1f0';
    g.fillRect(0, 0, S / 2, S / 2);
    g.fillRect(S / 2, S / 2, S / 2, S / 2);
    g.strokeStyle = 'rgba(60,48,90,0.3)';
    g.lineWidth = 2;
    g.strokeRect(0, 0, S / 2, S / 2);
    g.strokeRect(S / 2, S / 2, S / 2, S / 2);
  }, 1.0);
}

export class Walk {
  constructor(viewer) {
    this.v = viewer;
    this.active = false;        // standing inside
    this.choosing = false;      // looking at the model, about to pick a room
    this.yaw = 0; this.pitch = 0; this.zoom = 1;
    this.spin = { yaw: 0, pitch: 0 };
    this.keys = new Set();
    this.tags = [];
    this.roomKey = null;
    this.input();
  }

  fov() { return (this.v.el.clientWidth < this.v.el.clientHeight ? 78 : 62) / this.zoom; }

  // ---------- going in and out ---------------------------------------------------------------------------
  choose() {
    this.leave();
    this.choosing = true;
  }

  enter(key) {
    if (this.active) return this.go(key);
    const v = this.v, cam = v.camera;
    this.choosing = false;
    this.nav ||= new Nav(v.home);
    const s = this.nav.spot(key);
    v.select(null);
    v.tween = null;
    v.wallAnim = null; v.wallScale = 1; v.walls.scale.y = 1;
    v.controls.enabled = false;
    this.active = true;
    this.dress();
    this.zoom = 1;
    this.route = null; this.wantYaw = null;
    this.pos = [...s.p]; this.yaw = s.yaw; this.pitch = this.tilt(key);
    cam.rotation.order = 'YXZ';
    const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(this.pitch, this.yaw, 0, 'YXZ'));
    this.drop = { t0: performance.now(), ms: calm() ? 1 : 1900, p0: cam.position.clone(), q0: cam.quaternion.clone(), f0: cam.fov, p1: new THREE.Vector3(s.p[0], EYE, s.p[1]), q1: q };
    this.setRoom(key);
    v.el.classList.add('walking');
  }

  // Back to looking at the model from outside.
  leave() {
    this.choosing = false;
    if (!this.active) return;
    const v = this.v;
    this.active = false;
    this.drop = this.route = this.wantYaw = null;
    this.keys.clear();
    this.undress();
    this.clearTags();
    const ahead = new THREE.Vector3(0, 0, -3).applyQuaternion(v.camera.quaternion);
    v.controls.target.copy(v.camera.position).add(ahead).setY(0);
    v.controls.enabled = true;
    v.el.classList.remove('walking');
    v.renderer.domElement.style.cursor = '';
    this.roomKey = null;
    v.onWalk(null);
  }

  // The home was drawn again after a change.
  rebuilt() {
    this.nav = null;
    this.floorTex = null;
    if (!this.active) return;
    const key = this.roomKey;
    this.undress(true);
    this.nav = new Nav(this.v.home);
    this.dress();
    if (!this.nav.canStand(...this.pos)) this.pos = this.nav.nearest(...this.pos, 2) || this.nav.spot(this.v.home.rooms.some((r) => r.key === key) ? key : this.v.home.rooms[0].key).p;
    this.route = null;
    this.roomKey = null;
    this.setRoom(this.nav.roomKey(...this.pos) || key);
  }

  // ---------- what only shows from inside: ceilings, sky, light, open doors ------------------------------
  dress() {
    const v = this.v, home = v.home, H = home.wall_height || 3;
    const g = (this.set = new THREE.Group());
    this.ceilings = new THREE.Group();
    const ceil = new THREE.MeshStandardMaterial({ color: 0xe4dff0, roughness: 1, side: THREE.DoubleSide });
    for (const r of home.rooms) {
      if (r.outdoor && !/cover/i.test(r.name)) continue;
      const m = new THREE.Mesh(new THREE.ShapeGeometry(new THREE.Shape(r.outline.map(([x, y]) => new THREE.Vector2(x, -y)))), ceil);
      m.rotation.x = -Math.PI / 2;
      m.position.y = H - 0.005;
      m.castShadow = true;
      this.ceilings.add(m);
    }
    this.ceilings.visible = false;
    g.add(this.ceilings);
    // a dusk sky in the app's colours, for the windows and the terrace
    this.sky = new THREE.Mesh(new THREE.SphereGeometry(180, 32, 24), new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false, transparent: true, uniforms: { o: { value: 0 } },
      vertexShader: 'varying float h; void main(){ h = normalize(position).y; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
      fragmentShader: `varying float h; uniform float o;
        void main(){
          vec3 top = vec3(0.106,0.137,0.247), mid = vec3(0.42,0.40,0.62), low = vec3(0.97,0.74,0.55), sea = vec3(0.27,0.26,0.40);
          vec3 c = h > 0.0 ? mix(mix(low, mid, smoothstep(0.0, 0.22, h)), top, smoothstep(0.15, 0.75, h)) : mix(low, sea, smoothstep(0.0, -0.10, h));
          gl_FragColor = vec4(c, o);
        }` }));
    this.sky.position.copy(v.center);
    this.sky.renderOrder = -10;
    this.sky.frustumCulled = false;
    g.add(this.sky);
    // light: low sun through the glass, soft light from the sides so walls read as separate faces,
    // and a few lamps that follow whichever lights are switched on nearby
    const west = new THREE.DirectionalLight(0xf3efff, 1.0), south = new THREE.DirectionalLight(0xfff1e0, 0.55);
    west.position.set(v.center.x - 30, 9, v.center.z + 12);
    south.position.set(v.center.x + 8, 7, v.center.z + 30);
    west.target.position.copy(v.center); south.target.position.copy(v.center);
    g.add(west, west.target, south, south.target);
    this.lamps = [0, 1, 2, 3].map(() => { const l = new THREE.PointLight(0xffa552, 0, 9, 1.3); g.add(l); return l; });
    this.soft = new THREE.PointLight(0xf3eeff, 5, 11, 1.4);
    g.add(this.soft);
    this.was = { sun: v.sun.position.clone(), power: v.sun.intensity, hemi: v.scene.children.find((c) => c.isHemisphereLight) };
    this.was.sky = this.was.hemi.intensity;
    this.was.ground = this.was.hemi.groundColor.getHex();
    this.was.hemi.intensity = 2.1;
    this.was.hemi.groundColor.setHex(0xa79fb8);          // light bounced up off the floor, so ceilings are not black
    v.sun.position.copy(v.center).add(new THREE.Vector3(v.size * 0.35, v.size * 0.5, -v.size * 0.9));
    v.sun.color.setHex(0xffe2c4);
    v.sun.intensity = 3.0;
    // where a click will take you
    this.ring = new THREE.Group();
    const white = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.85, depthWrite: false });
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.2, 0.235, 48), white);
    const disc = new THREE.Mesh(new THREE.CircleGeometry(0.2, 48), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.16, depthWrite: false }));
    this.ring.add(ring, disc);
    this.ring.rotation.x = -Math.PI / 2;
    this.ring.position.y = 0.035;
    this.ring.visible = false;
    g.add(this.ring);
    v.scene.add(g);
    // floors get boards and tiles
    this.floorTex ||= { dry: herringbone(), wet: tiles() };
    for (const f of v.floors) {
      const r = home.rooms.find((x) => x.key === f.userData.key);
      if (r.outdoor) continue;
      f.material.map = WET.has(r.kind) ? this.floorTex.wet : this.floorTex.dry;
      f.material.needsUpdate = true;
    }
    v.wallMat.color.setHex(0xd3cde2);                     // paler walls, as they would look with the lights on
    if (v.trim) v.trim.visible = true;
    // doors you can use stand open, on whichever side is clearer; the front door is shut
    for (const d of v.doors) {
      if (!d.way) { d.mesh.rotation.y = d.shut; continue; }
      const hits = (sign) => {
        let n = 0;
        for (let i = 2; i <= 6; i++) {
          const a = d.shut + 1.5 * sign, k = this.nav.index(d.mesh.position.x + Math.cos(a) * d.width * i / 6, d.mesh.position.z - Math.sin(a) * d.width * i / 6);
          if (k < 0 || this.nav.wall[k] || this.nav.item[k]) n++;
        }
        // doors open into the room they serve, not across a hallway
        const a = d.shut + 0.9 * sign, r = v.home.rooms.find((q) => q.key === this.nav.roomKey(d.mesh.position.x + Math.cos(a) * d.width * 0.6, d.mesh.position.z - Math.sin(a) * d.width * 0.6));
        return n + (!r || PASSING.has(r.kind) ? 3.5 : 0);
      };
      d.mesh.rotation.y = d.shut + 1.5 * (hits(d.sign) <= hits(-d.sign) ? d.sign : -d.sign);
    }
    for (const o of Object.values(v.roomObjs)) { o.labelEl.classList.add('off'); o.label.visible = false; }
    v.camera.near = 0.05;
    v.camera.updateProjectionMatrix();
  }

  undress(redrawn = false) {
    const v = this.v;
    this.set?.traverse((o) => { o.geometry?.dispose(); o.material?.dispose?.(); });
    this.set?.removeFromParent();
    this.set = null;
    v.sun.position.copy(this.was.sun);
    v.sun.intensity = this.was.power;
    v.sun.color.setHex(0xffffff);
    this.was.hemi.intensity = this.was.sky;
    this.was.hemi.groundColor.setHex(this.was.ground);
    this.clearTags();
    if (redrawn) return;                            // the old walls and floors are gone already
    for (const f of v.floors) {
      if (v.roomObjs[f.userData.key].room.outdoor) continue;
      f.material.map = null;
      f.material.needsUpdate = true;
    }
    v.wallMat.color.setHex(0x9c97b0);
    if (v.trim) v.trim.visible = false;
    for (const d of v.doors) d.mesh.rotation.y = d.shut + 0.55 * d.sign;
    for (const o of Object.values(v.roomObjs)) o.label.visible = true;
    v.camera.near = 0.1;
    v.camera.updateProjectionMatrix();
  }

  // ---------- walking ------------------------------------------------------------------------------------
  go(key) {
    const s = this.nav.spot(key);
    this.walkTo(s.p, { face: s.yaw, turnTo: true });
  }

  through(portal) {
    // step through a doorway and stop just inside the next room, looking into it
    const next = portal.rooms.find((k) => k !== this.roomKey) || portal.rooms[0];
    const dir = Math.atan2(portal.at[1] - this.pos[1], portal.at[0] - this.pos[0]);
    let p = null;
    for (const d of [1.5, 1.1, 0.8, 0.5]) {
      p = this.nav.nearest(portal.at[0] + Math.cos(dir) * d, portal.at[1] + Math.sin(dir) * d, 0.7, next);
      if (p && this.nav.sees(portal.at, p)) break;
      p = null;
    }
    p ||= this.nav.nearest(portal.at[0], portal.at[1], 2.5, next) || this.nav.spot(next).p;
    const path = this.nav.path(this.pos, p) || [this.pos, p];
    const [a, b] = path.slice(-2);
    this.walkTo(p, { face: this.nav.bestYaw(p, Math.atan2(-(b[0] - a[0]), -(b[1] - a[1])), 1.9), turnTo: true });
  }

  // face: which way to look on arrival; turnTo: look where you are going on the way.
  walkTo(p, { face = null, turnTo = false } = {}) {
    if (this.drop) return;
    const way = this.nav.path(this.pos, p);
    this.wantYaw = face;
    if (!way || calm()) { this.pos = way ? way[way.length - 1] : p; this.route = null; this.fade(); if (face !== null) this.yaw = face; this.wantYaw = null; this.arrive(); if (face !== null) this.pitch = this.tilt(this.roomKey); return; }
    const pts = round(way), at = [0];
    for (let i = 1; i < pts.length; i++) at.push(at[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    const len = at[at.length - 1];
    if (len < 0.05) { this.route = null; return; }
    // a clear step ahead keeps your view as it is; a way round corners turns to follow it
    const bends = way.length > 2 || Math.abs(turn(this.yaw, Math.atan2(-(p[0] - this.pos[0]), -(p[1] - this.pos[1])))) > 1.2;
    this.route = { pts, at, len, t: 0, secs: Math.max(0.6, len / (len > 8 ? SPEED * 1.5 : SPEED) + 0.4), follow: (turnTo && len > 0.8) || (bends && len > 1.5), face };
    this.onMove?.();
  }

  tilt(key) { const r = this.v.home.rooms.find((q) => q.key === key); return !r || r.outdoor || r.area_m2 > 14 ? -0.06 : -0.3; }   // look down a little in small rooms
  arrive() { this.setRoom(this.nav.roomKey(...this.pos) || this.roomKey); this.v.el.dispatchEvent(new CustomEvent('walked')); }
  fade() { const e = this.v.renderer.domElement; e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 250 }); }

  update(now, dt) {
    const v = this.v, cam = v.camera;
    if (this.drop) {
      const d = this.drop, k = Math.min(1, (now - d.t0) / d.ms);
      // go over the room first, then down into it
      const across = smooth(Math.min(1, k * 1.3)), down = smooth(Math.max(0, (k - 0.12) / 0.88));
      cam.position.set(d.p0.x + (d.p1.x - d.p0.x) * across, d.p0.y + (d.p1.y - d.p0.y) * down, d.p0.z + (d.p1.z - d.p0.z) * across);
      cam.quaternion.slerpQuaternions(d.q0, d.q1, smooth(Math.max(0, (k - 0.3) / 0.7)));
      cam.fov = d.f0 + (this.fov() - d.f0) * down;
      this.sky.material.uniforms.o.value = smooth(Math.max(0, (k - 0.4) / 0.6));
      if (k >= 1) this.drop = null;
    } else {
      this.step(dt);
      cam.position.set(this.pos[0], EYE, this.pos[1]);
      cam.rotation.set(this.pitch, this.yaw, 0, 'YXZ');
      cam.fov += (this.fov() - cam.fov) * (1 - Math.exp(-dt * 10));
      this.sky.material.uniforms.o.value = 1;
      this.hover();
    }
    cam.updateProjectionMatrix();
    this.ceilings.visible = cam.position.y < (v.home.wall_height || 3) - 0.1;
    this.light();
    this.onPose?.(cam.position.x, cam.position.z, this.yaw);
  }

  step(dt) {
    const r = this.route;
    if (r) {
      r.t += dt / r.secs;
      const s = smooth(Math.min(1, r.t)) * r.len;
      this.pos = along(r, s);
      if (r.follow && !this.dragging) {
        const ahead = along(r, Math.min(r.len, s + 1.1)), left = r.len - s;
        const heading = Math.atan2(-(ahead[0] - this.pos[0]), -(ahead[1] - this.pos[1]));
        const want = left < 0.9 && r.face !== null ? r.face : left > 0.4 ? heading : this.yaw;
        this.yaw += turn(this.yaw, want) * (1 - Math.exp(-dt * 4.5));
        this.pitch += ((left < 1.2 ? this.tilt(this.roomKey) : -0.05) - this.pitch) * (1 - Math.exp(-dt * 3));
      }
      if (r.t >= 1) { this.route = null; this.arrive(); }
      const key = this.nav.roomKey(...this.pos);
      if (key && key !== this.roomKey) this.setRoom(key);
    } else if (this.wantYaw !== null && !this.dragging) {
      const d = turn(this.yaw, this.wantYaw);
      this.yaw += d * (1 - Math.exp(-dt * 4.5));
      if (Math.abs(d) < 0.01) this.wantYaw = null;
    }
    // arrow keys and WASD
    const K = this.keys, f = (K.has('ArrowUp') || K.has('w') ? 1 : 0) - (K.has('ArrowDown') || K.has('s') ? 1 : 0);
    const side = (K.has('d') ? 1 : 0) - (K.has('a') ? 1 : 0), spin = (K.has('ArrowLeft') ? 1 : 0) - (K.has('ArrowRight') ? 1 : 0);
    if (spin) { this.yaw += spin * dt * 1.7; this.wantYaw = null; }
    if (f || side) {
      this.route = null; this.wantYaw = null;
      const n = Math.hypot(f, side), sp = (SPEED * 0.75 * dt) / n;
      const dx = (-Math.sin(this.yaw) * f + Math.cos(this.yaw) * side) * sp, dy = (-Math.cos(this.yaw) * f - Math.sin(this.yaw) * side) * sp;
      const [x, y] = this.pos;
      if (this.nav.canStand(x + dx, y + dy)) this.pos = [x + dx, y + dy];     // slide along walls
      else if (this.nav.canStand(x + dx, y)) this.pos = [x + dx, y];
      else if (this.nav.canStand(x, y + dy)) this.pos = [x, y + dy];
      const key = this.nav.roomKey(...this.pos);
      if (key && key !== this.roomKey) this.setRoom(key);
      this.onMove?.();
    }
    // the view glides on a little after a drag
    if (!this.dragging && (this.spin.yaw || this.spin.pitch)) {
      this.yaw += this.spin.yaw * dt; this.pitch += this.spin.pitch * dt;
      const k = Math.exp(-dt * 7);
      this.spin.yaw *= k; this.spin.pitch *= k;
      if (Math.abs(this.spin.yaw) + Math.abs(this.spin.pitch) < 0.01) this.spin.yaw = this.spin.pitch = 0;
    }
    this.pitch = Math.max(-1.15, Math.min(1.15, this.pitch));
  }

  light() {
    const v = this.v, p = v.camera.position;
    const room = v.roomObjs[this.roomKey]?.room;
    this.soft.position.set(p.x, 2.3, p.z);
    this.soft.intensity = room?.outdoor ? 0 : 4;
    const on = Object.values(v.devObjs).filter((r) => (r.d.category === 'light' || r.d.category === 'lamp') && r.d.state?.on)
      .map((r) => ({ r, far: Math.hypot(r.d.x - p.x, r.d.y - p.z) + (r.d.room === this.roomKey ? 0 : 4) })).sort((a, b) => a.far - b.far);
    this.lamps.forEach((l, i) => {
      const o = on[i];
      l.intensity = o ? (o.r.d.category === 'light' ? 7 : 1.6) * ((o.r.d.state.brightness ?? 80) / 100) : 0;
      if (o) l.position.set(o.r.d.x, o.r.d.category === 'light' ? 2.45 : 1.25, o.r.d.y);
    });
  }

  // ---------- doorway tags and device pins ---------------------------------------------------------------
  setRoom(key) {
    if (!key || key === this.roomKey) return;
    this.roomKey = key;
    this.clearTags();
    const names = Object.fromEntries(this.v.home.rooms.map((r) => [r.key, r.name]));
    for (const p of this.nav.portals.filter((q) => q.rooms.includes(key))) {
      const to = p.rooms.find((k) => k !== key);
      const el = document.createElement('button');
      el.className = 'way off';
      el.innerHTML = `<span></span>${icons.more}`;
      el.firstChild.textContent = names[to];
      el.setAttribute('aria-label', `Walk to ${names[to]}`);
      el.addEventListener('pointerdown', (e) => e.stopPropagation());
      el.addEventListener('click', () => this.through(p));
      const obj = new CSS2DObject(el);
      obj.position.set(p.at[0], 1.42, p.at[1]);
      this.v.scene.add(obj);
      this.tags.push({ obj, el, p });
    }
    this.v.onWalk(key);
    this.updateLabels();
  }
  clearTags() {
    for (const t of this.tags) { t.obj.removeFromParent(); t.el.remove(); }
    this.tags = [];
  }
  updateLabels() {
    if (!this.nav || !this.pos) return;
    const near = this.v.camera.position, still = !this.drop;
    // tags further away give way to nearer ones they would cover
    const w = this.v.el.clientWidth, h = this.v.el.clientHeight, taken = [], seen = {}, q = new THREE.Vector3();
    for (const t of [...this.tags].sort((a, b) => dist(a.p.at, near) - dist(b.p.at, near))) {
      const d = dist(t.p.at, near);
      q.copy(t.obj.position).project(this.v.camera);
      const x = (q.x * 0.5 + 0.5) * w, y = (-q.y * 0.5 + 0.5) * h;
      const clash = taken.some((s) => Math.abs(s[0] - x) < 120 && Math.abs(s[1] - y) < 40);
      const to = t.p.rooms.find((k) => k !== this.roomKey);
      const show = still && d > 0.45 && q.z < 1 && Math.abs(q.x) < 1 && !clash && (seen[to] || 0) < 1 && this.nav.sees(this.pos, t.p.at);
      if (show) { taken.push([x, y]); seen[to] = (seen[to] || 0) + 1; }
      t.el.classList.toggle('off', !show);
    }
    for (const r of Object.values(this.v.devObjs)) {
      const show = still && r.d.room === this.roomKey && this.nav.sees(this.pos, [r.d.x, r.d.y]) || (still && r.d.room === this.roomKey && r.d.category === 'curtain');
      r.el.style.visibility = show ? 'visible' : 'hidden';
      r.el.classList.remove('dim');
    }
  }

  // ---------- mouse, touch and keys ----------------------------------------------------------------------
  input() {
    const dom = this.v.renderer.domElement, held = new Map();
    let start = null, moved = 0, last = 0, spread = 0;
    const ndc = (e) => { const r = dom.getBoundingClientRect(); return new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); };
    this.off = new AbortController();
    const on = (el, type, fn, opt = {}) => el.addEventListener(type, fn, { signal: this.off.signal, ...opt });
    on(dom, 'pointerdown', (e) => {
      if (!this.active) return;
      dom.setPointerCapture?.(e.pointerId);
      held.set(e.pointerId, [e.clientX, e.clientY]);
      if (held.size === 1) { start = performance.now(); moved = 0; last = start; this.spin.yaw = this.spin.pitch = 0; }
      if (held.size === 2) { const [a, b] = [...held.values()]; spread = Math.hypot(a[0] - b[0], a[1] - b[1]); moved = 99; }
      this.pointer = null;
    });
    on(dom, 'pointermove', (e) => {
      if (!this.active) return;
      const was = held.get(e.pointerId);
      if (!was) { this.pointer = e.pointerType === 'mouse' ? ndc(e) : null; return; }
      const dx = e.clientX - was[0], dy = e.clientY - was[1];
      held.set(e.pointerId, [e.clientX, e.clientY]);
      if (held.size === 2) {
        const [a, b] = [...held.values()], s = Math.hypot(a[0] - b[0], a[1] - b[1]);
        this.setZoom(this.zoom * (s / (spread || s))); spread = s;
        return;
      }
      moved += Math.hypot(dx, dy);
      if (moved < 6) return;
      // the picture follows the finger
      this.dragging = true; this.wantYaw = null;
      const per = (THREE.MathUtils.degToRad(this.v.camera.fov) / this.v.el.clientHeight) * 1.15, now = performance.now(), t = Math.max(0.008, (now - last) / 1000);
      last = now;
      this.yaw += dx * per; this.pitch += dy * per;
      this.spin.yaw = this.spin.yaw * 0.6 + (dx * per / t) * 0.4; this.spin.pitch = this.spin.pitch * 0.6 + (dy * per / t) * 0.4;
    });
    const up = (e) => {
      if (!held.delete(e.pointerId) || !this.active) return;
      if (held.size) return;
      if (performance.now() - last > 80) this.spin.yaw = this.spin.pitch = 0;
      this.dragging = false;
      if (e.type === 'pointerup' && moved < 6 && performance.now() - start < 700) this.click(ndc(e), e.pointerType);
    };
    on(dom, 'pointerup', up); on(dom, 'pointercancel', up);
    on(dom, 'pointerleave', () => { this.pointer = null; });
    on(dom, 'wheel', (e) => { if (this.active) { e.preventDefault(); this.setZoom(this.zoom * Math.exp(-e.deltaY * 0.0015)); } }, { passive: false });
    const typing = (e) => /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.metaKey || e.ctrlKey || e.altKey;
    const name = (e) => (e.key.length === 1 ? e.key.toLowerCase() : e.key);
    on(window, 'keydown', (e) => {
      if (!this.active || typing(e) || this.drop) return;
      if (/^(Arrow(Up|Down|Left|Right)|[wasd])$/.test(name(e))) { this.keys.add(name(e)); e.preventDefault(); }
    });
    on(window, 'keyup', (e) => this.keys.delete(name(e)));
    on(window, 'blur', () => this.keys.clear());
  }
  setZoom(z) { this.zoom = Math.max(0.8, Math.min(2.2, z)); }

  // The spot on the floor a click at this point of the screen means, or null.
  aim(p) {
    const v = this.v, ray = (this.ray ||= new THREE.Raycaster());
    ray.setFromCamera(p, v.camera);
    const hit = ray.intersectObjects([...v.floors, v.walls, v.furniture], true).find((h) => !h.object.material.transparent);
    if (!hit) return null;
    const floor = v.floors.includes(hit.object);
    let [x, y] = [hit.point.x, hit.point.z];
    if (!floor) { const d = Math.hypot(x - this.pos[0], y - this.pos[1]) || 1, k = Math.max(0, d - 0.5) / d; x = this.pos[0] + (x - this.pos[0]) * k; y = this.pos[1] + (y - this.pos[1]) * k; }
    const at = this.nav.canStand(x, y) ? [x, y] : this.nav.nearest(x, y, 1.3);
    return at && { at, hit, floor };
  }
  hover() {
    const dom = this.v.renderer.domElement;
    if (this.mark && performance.now() < this.mark.until) { this.ring.position.set(this.mark.at[0], 0.035, this.mark.at[1]); this.ring.visible = true; return; }
    const a = this.pointer && !this.dragging && !this.route ? this.aim(this.pointer) : null;
    this.ring.visible = !!a;
    if (a) this.ring.position.set(a.at[0], 0.035, a.at[1]);
    dom.style.cursor = this.dragging ? 'grabbing' : a ? 'pointer' : 'grab';
  }
  click(p) {
    const v = this.v, a = this.aim(p);
    if (v.placing) {                                // putting a device somewhere
      if (a?.floor && a.hit.object.userData.key === v.placing.roomKey) { const pl = v.placing; v.placing = null; pl.done(a.hit.point.x, a.hit.point.z); }
      return;
    }
    if (!a) return;
    this.mark = { at: a.at, until: performance.now() + 700 };
    this.walkTo(a.at);
  }

  dispose() { this.off.abort(); this.clearTags(); }
}

const dist = (a, p) => Math.hypot(a[0] - p.x, a[1] - p.z);

function along(r, s) {
  let i = 1;
  while (i < r.at.length - 1 && r.at[i] < s) i++;
  const span = r.at[i] - r.at[i - 1] || 1, k = Math.max(0, Math.min(1, (s - r.at[i - 1]) / span));
  return [r.pts[i - 1][0] + (r.pts[i][0] - r.pts[i - 1][0]) * k, r.pts[i - 1][1] + (r.pts[i][1] - r.pts[i - 1][1]) * k];
}
// Take the sharpness out of corners, staying close to the way that was checked.
function round(pts) {
  const out = [pts[0]];
  for (let i = 1; i < pts.length - 1; i++) {
    const [a, b, c] = [pts[i - 1], pts[i], pts[i + 1]];
    const la = Math.hypot(a[0] - b[0], a[1] - b[1]), lc = Math.hypot(c[0] - b[0], c[1] - b[1]);
    const r = Math.min(0.3, la / 2, lc / 2);
    if (r < 0.03) { out.push(b); continue; }
    const p = [b[0] + ((a[0] - b[0]) / la) * r, b[1] + ((a[1] - b[1]) / la) * r], q = [b[0] + ((c[0] - b[0]) / lc) * r, b[1] + ((c[1] - b[1]) / lc) * r];
    for (let k = 0; k <= 5; k++) { const t = k / 5, u = 1 - t; out.push([u * u * p[0] + 2 * u * t * b[0] + t * t * q[0], u * u * p[1] + 2 * u * t * b[1] + t * t * q[1]]); }
  }
  out.push(pts[pts.length - 1]);
  return out;
}
