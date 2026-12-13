// Sakuga Mecha-Lock Sortable List (<sakuga-sortable>):
// Full 60fps direct pointer drag-and-drop sorting (+ keyboard ArrowUp/ArrowDown + Demo swap button!):
// Grab & drag any row to lift in crisp 3D tilt (フワッ + airy dust wisps), scrub smoothly across siblings as hot-pink target brackets track live and crossed rows hop-smear out of the way,
// then release to slam-lock into the slot with symmetrical twin horizontal exhaust steam jets, 4 corner pink starburst wedges, 3D cubes & ガチャン!!
(() => {
function component(fx) {
const { Spring, clamp, later, at, esc, mechaExhaust, yutaponCubes, puff, windRibbon, kira, sfx } = fx;

const DEFAULT_ROWS = ['01 · Keyframes', '02 · In-betweens', '03 · Compositing'];
const SLOT_H = 58; // 48px row + 10px gap

class SakugaSortable extends fx.Base {
  static delegates = true;
  static css = `
    :host { display: inline-block; width: 224px; }
    .wrap { position: relative; display: flex; flex-direction: column; align-items: center; gap: 10px; user-select: none; -webkit-user-select: none; }
    .list { position: relative; width: 100%; display: flex; flex-direction: column; gap: 10px; }
    .item { position: relative; z-index: 2; width: 100%; height: 48px; padding: 0 14px; border: var(--sk-bw) solid var(--sk-ink); border-radius: 12px; background: var(--sk-card); color: var(--sk-ink); box-shadow: 4px 5px 0 var(--sk-soft); display: flex; align-items: center; gap: 10px; font: 800 13.5px/1 -apple-system, "Segoe UI", system-ui, sans-serif; cursor: grab; touch-action: none; will-change: transform; transition: box-shadow .1s; }
    .item:focus-visible { outline: 3px solid var(--sk-acc); outline-offset: 2px; }
    .item.lifted { z-index: 10; box-shadow: 9px 14px 0 var(--sk-soft); cursor: grabbing; }
    .item.hop { z-index: 5; }
    .grip { display: grid; grid-template-columns: repeat(2, 4px); gap: 3px; flex: none; opacity: .88; }
    .grip i { width: 4px; height: 4px; border-radius: 50%; background: var(--sk-ink); display: block; }
    .target-br { position: absolute; z-index: 7; left: -6px; right: -6px; height: 56px; pointer-events: none; opacity: 0; transition: top .11s cubic-bezier(.22,1,.36,1), opacity .08s; }
    .target-br.show { opacity: 1; }
    .target-br svg { width: 100%; height: 100%; overflow: visible; }
    .target-br path { fill: none; stroke: var(--sk-acc); stroke-width: 3.6; stroke-linecap: square; }
    .foot { display: flex; align-items: center; gap: 8px; }
    .hint { font: 700 11px/1 -apple-system, "Segoe UI", system-ui, sans-serif; color: var(--sk-dim); }
    .demo-btn { padding: 6px 11px; border: 2px solid var(--sk-ink); border-radius: 9px; background: var(--sk-card); color: var(--sk-ink); font: 700 11.5px/1 -apple-system, "Segoe UI", system-ui, sans-serif; cursor: pointer; }
    .demo-btn:hover { background: #efeeff; }
  `;

  render() {
    return `<div class="wrap">
      <div class="list" part="list">
        <div class="target-br" aria-hidden="true">
          <svg viewBox="0 0 236 56" preserveAspectRatio="none">
            <path d="M14 2H2v12M222 2h12v12M2 42v12h12M234 42v12h-12"/>
          </svg>
        </div>
      </div>
      <div class="foot">
        <span class="hint">Drag rows</span>
        <button class="demo-btn" type="button">Demo swap ⇅</button>
      </div>
    </div>`;
  }

  setup() {
    this.list = this.$('.list');
    this.br = this.$('.target-br');
    this.back = this.backLayer();
    this.items = [...DEFAULT_ROWS];
    this.seq = 0;
    this.drag = null;
    this.rowEls = [];
    this.rx = [];
    this.ry = [];
    this.rrot = [];
    this.rsy = [];
    this.rebuildRows();

    this.$('.demo-btn').addEventListener('click', () => this.simulateSwap(0, 1));
  }

  rebuildRows() {
    this.list.querySelectorAll('.item').forEach((n) => n.remove());
    this.rowEls = this.items.map((label, i) => {
      const el = document.createElement('div');
      el.className = 'item';
      el.dataset.i = String(i);
      el.setAttribute('role', 'listitem');
      el.setAttribute('tabindex', '0');
      el.setAttribute('aria-label', `${label}, drag or press Arrow Up/Down to reorder`);
      el.innerHTML = `<span class="grip" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i></span><span>${esc(label)}</span>`;
      this.bindRow(el);
      this.list.append(el);
      return el;
    });
    this.rx = this.rowEls.map(() => new Spring(0, 440, 22));
    this.ry = this.rowEls.map(() => new Spring(0, 420, 22));
    this.rrot = this.rowEls.map(() => new Spring(0, 360, 17));
    this.rsy = this.rowEls.map(() => new Spring(1, 500, 16));
  }

  bindRow(el) {
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      e.preventDefault();
      const fromIdx = +el.dataset.i;
      this.seq++; // cancel any demo swap in flight
      el.setPointerCapture && (() => { try { el.setPointerCapture(e.pointerId); } catch {} })();
      this.drag = {
        el,
        pointerId: e.pointerId,
        fromIdx,
        overIdx: fromIdx,
        startX: e.clientX,
        startY: e.clientY,
        lastY: e.clientY,
        dx: 0,
        dy: 0,
        active: false,
      };
    });

    el.addEventListener('pointermove', (e) => {
      const d = this.drag;
      if (!d || d.el !== el || d.pointerId !== e.pointerId) return;
      const rawDx = e.clientX - d.startX;
      const rawDy = e.clientY - d.startY;

      if (!d.active && Math.hypot(rawDx, rawDy) >= 4) {
        d.active = true;
        el.classList.add('lifted');
        this.rrot[d.fromIdx].to = -4.5;
        this.br.style.top = `${d.fromIdx * SLOT_H - 4}px`;
        this.br.classList.add('show');
        const ra = at(el);
        puff(ra.x - ra.w * 0.44, ra.y - 16, { size: 8.5, n: 3, vx: -16, vy: -12, life: 0.18, layer: this.back });
        puff(ra.x + ra.w * 0.46, ra.y + 12, { size: 7.5, n: 3, vx:  14, vy:  -6, life: 0.18, layer: this.back });
        sfx('fuwa', ra.x + 8, ra.y - 48, { size: 78, rot: -0.08, life: 0.18, col: fx.P.shade });
      }
      if (!d.active) return;

      const minY = -d.fromIdx * SLOT_H - 18;
      const maxY = (this.items.length - 1 - d.fromIdx) * SLOT_H + 18;
      d.dx = clamp(rawDx * 0.16, -14, 14);
      d.dy = clamp(rawDy, minY, maxY);
      const vy = e.clientY - d.lastY;
      d.lastY = e.clientY;
      // Direct zero-latency tracking under cursor with subtle dynamic velocity tilt
      this.rx[d.fromIdx].x = this.rx[d.fromIdx].to = d.dx;
      this.ry[d.fromIdx].x = this.ry[d.fromIdx].to = d.dy;
      this.rrot[d.fromIdx].to = clamp(-4.2 + vy * 0.28, -9.5, 4.5);

      const nextOver = clamp(Math.round(d.fromIdx + d.dy / SLOT_H), 0, this.items.length - 1);
      if (nextOver !== d.overIdx) {
        const dir = nextOver > d.overIdx ? 1 : -1;
        d.overIdx = nextOver;
        this.br.style.top = `${nextOver * SLOT_H - 4}px`;

        // Smoothly spring-shift every sibling & fire hop-smear wind ribbons on crossed rows!
        for (let i = 0; i < this.rowEls.length; i++) {
          if (i === d.fromIdx) continue;
          let targetY = 0;
          if (nextOver > d.fromIdx && i > d.fromIdx && i <= nextOver) targetY = -SLOT_H;
          else if (nextOver < d.fromIdx && i >= nextOver && i < d.fromIdx) targetY = SLOT_H;

          if (this.ry[i].to !== targetY) {
            this.ry[i].to = targetY;
            this.rowEls[i].classList.add('hop');
            this.rrot[i].x = dir * -9;
            this.rrot[i].to = 0;
            const rb = at(this.rowEls[i]);
            windRibbon(rb.x - rb.w * 0.42, rb.y + 12, { len: 110, ang: dir > 0 ? 2.65 : -2.65, curl: -0.7 * dir, thick: 8, life: 0.16 });
            windRibbon(rb.x + rb.w * 0.36, rb.y - 10, { len: 102, ang: dir > 0 ? 0.45 : -0.45, curl:  0.8 * dir, thick: 8, life: 0.16 });
          }
        }
      }
    });

    const finishDrag = (e) => {
      const d = this.drag;
      if (!d || d.el !== el || d.pointerId !== e.pointerId) return;
      this.drag = null;
      try { el.releasePointerCapture(e.pointerId); } catch {}
      el.classList.remove('lifted');
      this.br.classList.remove('show');
      if (!d.active) return;

      const { fromIdx, overIdx, dx, dy } = d;
      const residualY = dy - (overIdx - fromIdx) * SLOT_H;
      if (overIdx !== fromIdx) {
        this.commitMechaLock(fromIdx, overIdx, dx, residualY);
      } else {
        // Dropped back in same slot — crisp spring settle home
        this.rx[fromIdx].to = 0;
        this.ry[fromIdx].to = 0;
        this.rrot[fromIdx].to = 0;
        this.rsy[fromIdx].x = 0.90; this.rsy[fromIdx].to = 1;
      }
    };

    el.addEventListener('pointerup', finishDrag);
    el.addEventListener('pointercancel', finishDrag);

    // Keyboard sorting support (ArrowUp / ArrowDown)
    el.addEventListener('keydown', (e) => {
      const cur = +el.dataset.i;
      if (e.key === 'ArrowUp' && cur > 0) {
        e.preventDefault();
        this.simulateSwap(cur, cur - 1, true);
      } else if (e.key === 'ArrowDown' && cur < this.items.length - 1) {
        e.preventDefault();
        this.simulateSwap(cur, cur + 1, true);
      }
    });
  }

  // Commits a reorder cleanly from the exact release offset with full Mecha-Lock impact slam FX!
  commitMechaLock(fromIdx, toIdx, startX = 0, startY = 0, refocus = false) {
    const n = ++this.seq;
    const [moved] = this.items.splice(fromIdx, 1);
    this.items.splice(toIdx, 0, moved);
    this.rebuildRows();

    const locked = this.rowEls[toIdx];
    this.rx[toIdx].x = startX; this.rx[toIdx].to = 0;
    this.ry[toIdx].x = startY; this.ry[toIdx].to = 0;
    this.rsy[toIdx].x = 0.78;  this.rsy[toIdx].to = 1;
    if (refocus) locked.focus({ preventScroll: true });

    const rl = at(locked);
    mechaExhaust(rl.x, rl.y, rl.w * 0.5, { life: 0.28, layer: this.back });
    yutaponCubes(rl.x, at(this.rowEls[0]).y - 34, { n: 2, speed: 125, size: 10.5, life: 0.29, grav: 150, spread: 56, dir: -1.55, arc: 1.4, focal: 175 });
    yutaponCubes(rl.x, at(this.rowEls[this.rowEls.length - 1]).y + 38, { n: 3, speed: 125, size: 10.5, life: 0.29, grav: 160, spread: 64, dir: 1.55, arc: 1.4, focal: 175 });
    sfx('gachan', rl.x + 2, at(this.rowEls[0]).y - 54, { size: 138, rot: -0.07, life: 0.28 });

    later(320, () => {
      if (n !== this.seq || !this.rowEls[toIdx]) return;
      const rDone = at(this.rowEls[toIdx]);
      kira(rDone.x + rDone.w * 0.5 + 10, rDone.y - 16, { r: 17, life: 0.85 });
      kira(rDone.x + rDone.w * 0.5 + 22, rDone.y + 8,  { r: 9.5, life: 0.72 });
      kira(rDone.x - rDone.w * 0.5 - 10, rDone.y + 18, { r: 13, life: 0.78 });
    });

    this.emit('reorder', { items: [...this.items], from: fromIdx, to: toIdx });
  }

  // Programmatic / Demo swap preview (also driven by keyboard ArrowUp/Down)
  simulateSwap(fromIdx = 0, toIdx = 1, refocus = false) {
    if (this.drag?.active) return;
    if (fromIdx === toIdx || fromIdx < 0 || toIdx < 0 || fromIdx >= this.items.length || toIdx >= this.items.length) return;
    const n = ++this.seq;
    const a = this.rowEls[fromIdx], b = this.rowEls[toIdx];
    const ra = at(a), rb = at(b);
    const dy = (toIdx - fromIdx) * SLOT_H;

    // Beat 2: LIFT!
    a.classList.add('lifted');
    this.ry[fromIdx].to = -6;
    this.rrot[fromIdx].to = -5.2;
    puff(ra.x - ra.w * 0.44, ra.y - 16, { size: 8.5, n: 3, vx: -16, vy: -12, life: 0.18, layer: this.back });
    puff(ra.x + ra.w * 0.46, ra.y + 12, { size: 7.5, n: 3, vx:  14, vy:  -6, life: 0.18, layer: this.back });
    sfx('fuwa', ra.x + 8, ra.y - 48, { size: 82, rot: -0.08, life: 0.17, col: fx.P.shade });

    // Beat 3: DRAG ACROSS + SWAP SMEAR + PINK BRACKETS!
    later(185, () => {
      if (n !== this.seq) return;
      b.classList.add('hop');
      this.ry[fromIdx].to = dy * 0.78;
      this.rrot[fromIdx].to = -2.2;
      this.ry[toIdx].to = -dy;
      this.rrot[toIdx].x = -10; this.rrot[toIdx].to = 0;
      this.br.style.top = `${toIdx * SLOT_H - 4}px`;
      this.br.classList.add('show');
      windRibbon(rb.x - rb.w * 0.42, rb.y + 16, { len: 122, ang: 2.65, curl: -0.75, thick: 8.5, life: 0.17 });
      windRibbon(rb.x + rb.w * 0.36, rb.y - 12, { len: 112, ang: 0.45, curl:  0.85, thick: 8.5, life: 0.17 });
    });

    // Beat 4 → 5: MECHA LOCK SLAM!
    later(375, () => {
      if (n !== this.seq) return;
      this.br.classList.remove('show');
      const residualY = this.ry[fromIdx].x - dy;
      this.commitMechaLock(fromIdx, toIdx, 0, residualY, refocus);
    });
  }

  frame(dt) {
    for (let i = 0; i < this.rowEls.length; i++) {
      const isDragged = this.drag?.active && this.drag.fromIdx === i;
      const x = isDragged ? this.drag.dx : this.rx[i].step(dt);
      const y = isDragged ? this.drag.dy : this.ry[i].step(dt);
      const r = this.rrot[i].step(dt);
      const sy = this.rsy[i].step(dt);
      const liftSc = isDragged ? 1.03 : 1;
      const sx = (1 + (1 - sy) * 0.16) * liftSc;
      const syf = sy * liftSc;
      const still = !isDragged && Math.abs(x) < 0.2 && Math.abs(y) < 0.2 && Math.abs(r) < 0.08 && Math.abs(sy - 1) < 0.002;
      this.rowEls[i].style.transform = still ? '' : `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${r.toFixed(2)}deg) scale(${sx.toFixed(3)}, ${syf.toFixed(3)})`;
    }
  }
}
fx.define('sakuga-sortable', SakugaSortable);
}
// >>> sakuga core (copied from core.js by tools/build.mjs — do not edit between these markers)
// Sakuga VFX v2 Core: springs, front & back canvas layers, expanded 2D anime FX primitives, and brushed katakana lettering.
// Backwards-compatible superset of Sakuga VFX v1 (`window.SakugaFX`).
(() => {
'use strict';
// >>> words (written by trace_v2.py)
const WORDS = {"fuwa":[520,263,"M415 243C434 223 474 158 474 148C474 145 472 142 469 141C468 140 469 139 471 137C477 132 483 132 492 138C507 149 511 160 501 167C499 168 496 172 494 175C483 193 457 225 454 223C454 222 454 221 455 221C456 220 456 220 455 220C454 220 452 221 451 223C449 225 447 226 447 226C447 225 445 226 443 228C440 232 439 231 442 227C443 226 443 225 442 225C441 225 429 235 429 236C429 237 428 237 428 237C427 237 426 238 424 239C420 243 412 249 411 249C410 249 412 246 415 243ZM261 247C261 247 265 243 269 239C294 218 320 180 335 144C345 118 354 82 350 82C338 82 295 95 273 105C267 108 262 110 261 110C260 111 259 112 259 113C259 115 264 142 266 147C268 153 267 157 265 160C263 161 262 162 261 161C260 160 260 160 260 162C261 165 259 167 256 165C255 165 253 164 253 165C252 165 251 165 251 164C250 163 249 163 249 163C249 164 245 162 242 160C235 155 230 149 230 141C225 109 220 89 214 88C212 87 211 85 213 85C214 85 215 84 215 83C216 81 221 79 226 79C230 79 239 83 245 86C252 91 250 91 263 85C286 75 333 63 347 63C348 63 351 62 354 60C359 57 359 57 365 58C379 61 398 79 398 90C398 93 397 94 394 98C389 101 389 103 385 116C376 141 365 166 355 181C348 191 338 205 336 206C334 207 331 210 328 213C325 216 320 219 318 220C316 222 314 223 314 223C313 224 313 224 312 224C312 223 313 221 315 219C317 217 319 215 319 215C319 214 312 219 307 223C306 224 305 225 305 224C304 224 302 225 300 228C294 233 288 237 287 237C287 236 288 235 290 234C291 232 292 231 292 230C291 230 291 230 291 231C291 231 289 233 287 234C284 235 282 237 281 238C280 238 278 239 277 240C276 240 272 242 268 244C261 248 261 248 261 247ZM58 238C58 238 59 236 61 235C68 229 96 200 96 198C96 197 104 185 110 178C113 174 116 170 116 169C117 167 118 166 118 166C119 166 120 164 121 162C122 160 125 155 128 150C137 134 151 105 157 86C161 75 168 49 168 48C167 47 143 56 126 64C102 74 87 82 73 91C58 101 55 102 42 98C30 94 13 81 15 76C15 75 15 74 15 73C16 70 22 69 26 70C33 72 42 69 64 59C68 57 72 55 74 54C76 54 82 51 88 49C106 41 154 25 163 23C166 23 168 22 169 20C173 15 184 12 188 15C193 18 214 35 216 38C219 43 219 49 216 52C214 54 212 55 212 55C210 55 206 63 200 78C197 87 193 97 191 100C189 104 186 110 184 115C182 120 180 124 179 124C178 124 178 125 178 126C178 127 176 130 174 132C172 133 171 135 172 135C172 135 173 134 173 134C174 133 174 133 174 134C174 134 173 136 172 137C170 137 169 139 170 139C170 140 169 140 169 140C168 140 167 141 166 142C165 143 164 145 164 145C162 147 160 151 161 152C161 152 162 153 162 153C162 154 161 154 161 154C159 153 156 157 155 161C154 163 154 163 155 162C156 161 156 161 156 162C156 162 155 163 154 164C152 165 149 168 147 172C146 174 144 177 142 179C140 181 139 183 140 183C140 184 139 185 139 186C137 187 137 187 137 186C137 185 133 189 129 193C121 201 115 206 122 199C123 197 126 193 128 190C130 188 132 185 134 184C137 181 141 172 140 172C139 172 137 174 136 176C135 178 132 182 129 185C127 187 125 189 125 190C125 190 123 192 121 194C119 197 117 199 117 199C117 200 113 202 112 202C112 202 114 199 116 197C118 195 120 193 120 192C119 192 113 198 105 205C89 221 90 220 92 218C92 216 94 214 96 212C100 208 100 207 96 211C82 224 77 228 76 226C75 225 74 226 72 228C65 235 58 240 58 238ZM410 193C403 192 396 180 394 168C393 162 392 158 390 156C388 152 388 152 390 151C394 148 406 151 412 157C415 161 415 161 418 155C420 151 423 148 421 152C420 156 420 171 421 177C425 190 421 195 410 193ZM438 178C432 175 427 168 426 159C425 154 425 150 424 150C422 146 421 142 422 140C426 136 440 141 444 149C447 152 448 153 451 150C453 147 461 142 463 142C463 142 462 144 459 147C451 154 450 158 452 168C454 177 447 181 438 178ZM144 169C146 167 147 165 146 165C146 165 144 166 143 168C141 171 142 172 144 169ZM153 154C153 153 149 158 149 160C149 160 150 159 151 158C153 156 154 154 153 154Z"],"gachan":[520,256,"M52 242C54 238 54 223 53 222C51 221 52 213 55 191C59 161 61 145 61 144C60 144 47 155 47 156C47 158 40 161 36 161C25 161 7 142 12 135C13 134 13 133 13 132C12 132 13 130 15 129C17 128 21 124 24 121C30 114 32 114 30 119C29 121 29 122 29 122C29 123 38 118 48 113L66 102L69 87C72 62 73 53 72 51C69 47 69 44 71 43C73 42 74 41 75 40C77 33 97 36 105 44C108 47 109 51 106 60C103 68 100 83 101 84C102 85 121 74 123 71C126 66 132 63 136 64C139 64 149 74 155 80C160 86 160 89 157 96C155 100 154 105 151 122C150 130 148 142 146 150C145 157 143 168 142 173C140 190 136 205 134 207C133 208 132 209 132 210C131 213 126 213 119 210C113 208 112 207 107 201C105 197 102 193 102 193C102 192 100 190 98 188C96 185 95 184 96 184C103 187 103 185 94 179C90 176 92 175 98 179C102 181 102 181 102 179L101 177L105 179C113 184 112 184 115 163C121 115 122 107 120 108C118 108 99 120 96 122C94 123 93 127 88 150C82 185 78 201 77 201C76 201 76 198 78 189C80 180 80 175 79 176C79 177 78 181 77 185C75 195 71 213 70 212C70 212 68 214 67 216C66 220 63 222 64 218C65 217 65 216 64 216C64 215 62 218 61 221C60 224 59 227 59 227C59 227 58 229 57 232C55 241 54 245 53 245C52 245 52 244 52 242ZM186 222C185 222 187 219 190 215C199 200 211 170 215 149C217 142 218 137 218 136C217 136 196 146 190 150C180 156 175 155 164 145C154 135 156 131 171 127C173 126 182 123 191 120C200 116 211 112 214 111L221 109L221 101C221 97 221 93 221 93C220 93 217 95 213 97C204 101 199 101 206 97C213 93 211 94 201 98C190 103 189 103 194 99C199 95 197 95 184 102C170 108 169 108 178 101C182 98 188 92 192 88C196 84 207 73 217 64C239 44 241 42 239 39C236 37 237 35 241 35C243 35 245 35 245 34C246 32 254 35 256 37C267 50 267 50 267 55C267 58 267 59 264 61C257 66 241 79 241 80C241 80 242 81 244 82C250 84 251 87 249 95C249 97 249 99 249 99C253 99 270 92 270 91C270 88 275 88 285 90C295 93 300 97 298 102C297 103 297 104 298 105C300 108 293 112 285 113C280 114 247 124 247 125C246 125 245 131 244 139C241 161 232 183 222 196C216 204 214 206 217 200C221 193 221 193 215 200C212 203 209 207 208 208C205 211 203 210 205 207C206 206 204 208 200 211C188 222 186 223 186 222ZM290 214C288 211 285 201 283 193C280 184 278 176 278 176C277 176 275 178 272 180C265 187 261 187 252 179C248 175 248 174 248 170C249 165 251 163 253 164C255 165 268 159 272 155C272 155 271 150 269 144C265 131 265 130 272 128C280 125 287 130 287 138C287 148 287 147 299 142C304 139 310 136 311 135C314 132 318 132 325 136C332 141 334 147 328 152C327 153 323 157 320 162C314 171 304 180 302 180C301 180 301 179 303 179C304 177 304 177 303 177C302 177 301 178 300 178C297 182 298 179 302 169C304 163 306 158 306 158C305 158 297 162 294 165L292 166L294 175C300 197 301 208 299 212C298 214 298 214 296 212C295 208 295 210 296 215C297 219 297 221 295 219C294 218 294 218 294 219C294 222 292 220 290 214ZM446 210C437 206 435 201 439 194C440 192 442 188 444 184L448 176L453 179C455 181 458 184 460 186L462 189L459 199C455 212 452 214 446 210ZM414 198C406 196 406 194 411 182C417 170 419 167 421 169C422 170 424 171 425 171C429 172 432 177 432 182C430 198 425 202 414 198ZM358 198C351 196 340 187 336 181C334 177 337 160 341 158C341 157 342 159 343 161C344 163 345 165 346 165C350 165 378 132 397 105C409 88 412 85 407 96C405 99 404 101 405 100C407 97 419 79 427 68C433 59 435 59 430 68C428 71 427 74 428 74C428 74 427 75 427 77C426 78 425 79 425 80C426 80 424 85 420 91C414 103 413 105 420 95C422 91 424 88 425 88C425 89 424 90 424 91C421 94 422 96 424 93C433 81 408 131 390 162C385 170 378 181 376 186C371 196 365 200 358 198ZM458 172C458 172 458 170 458 168C460 160 459 159 457 162C456 163 455 164 454 164C454 163 454 162 456 161C457 160 457 159 457 158C456 158 456 158 456 159C456 159 456 160 455 160C454 160 454 159 454 159C454 154 479 81 486 65C489 60 491 57 493 59C493 60 494 59 495 58C497 55 498 55 500 59C500 61 502 64 504 65C511 70 511 74 499 98C495 107 492 114 492 115C492 116 478 145 474 152C469 161 466 163 469 155C473 147 470 150 464 162C461 168 458 173 458 172ZM431 161C431 160 431 159 430 159C429 158 429 157 429 155C429 153 429 153 428 154C427 155 426 156 426 155C425 155 427 143 428 141C429 141 429 140 428 140C427 140 427 139 427 138C427 135 451 49 453 42C455 39 457 38 459 40C459 41 460 41 460 41C461 40 464 42 467 43C480 50 480 51 466 90C449 132 437 160 437 153C437 152 436 154 434 157C432 163 430 165 431 161ZM146 141C147 138 147 137 146 139C146 140 145 143 145 147C144 153 145 149 146 141ZM262 116C265 115 268 114 269 114C269 113 261 115 257 117C253 119 256 118 262 116ZM364 107C360 105 356 104 355 104C353 104 342 101 337 99C335 98 333 96 331 94C329 92 327 90 326 88C324 87 324 86 325 85C326 84 327 81 327 77C328 70 330 67 333 69C335 70 335 70 335 68C334 65 337 66 345 69C358 76 373 91 375 100C375 102 376 105 377 106C380 110 379 111 374 108L371 106L371 108C372 111 372 111 364 107ZM163 77C161 75 159 73 157 73C154 72 150 65 145 47C136 21 137 19 156 26C161 28 163 29 164 32C167 36 173 57 173 62C173 66 171 71 169 70C168 70 167 73 168 78C168 82 168 82 163 77ZM182 60C178 52 174 43 169 27C165 16 165 16 166 13C168 11 169 11 171 11C172 12 176 12 179 13C182 14 185 15 187 16C191 20 200 46 197 48C197 48 196 50 195 52C193 57 189 61 188 59C186 58 186 59 186 62L186 66L182 60Z"]};
// <<< words
if (window.SakugaFX && window.SakugaFX.version >= 2) { window.SakugaFX.registerWords?.(WORDS); return; }
const TAU = Math.PI * 2;
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const lerp = (a, b, t) => a + (b - a) * t;
const rnd = (a = 1, b) => (b === undefined ? Math.random() * a : a + Math.random() * (b - a));
const out = (t) => 1 - (1 - t) ** 3, inn = (t) => t * t * t, back = (t) => 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2;

// Live tune state (wired to window.canvasTune in the showcase)
const tune = {
  fxScale: 1.0,
  stiffness: 1.0,
  onTwos: true,
  sfxSize: 1.0,
  accent: '#ff5fa8',
  theme: 'Classic Paper',
};

// A spring: scales stiffness & damping smoothly from tune.stiffness so live Feel tuning works at 60fps.
class Spring {
  constructor(x = 0, k = 300, d = 20) { this.x = x; this.v = 0; this.to = x; this.k = k; this.d = d; }
  step(dt) {
    if (!(dt > 0)) return this.x;
    const km = tune.stiffness, dm = Math.sqrt(km);
    const k = this.k * km, d = this.d * dm;
    for (let n = Math.ceil(dt / 0.008), h = dt / n; n--;) {
      this.v += (-k * (this.x - this.to) - d * this.v) * h;
      this.x += this.v * h;
    }
    return this.x;
  }
}

// ───────── the palette ─────────
const P = { fill: '#ffffff', shade: '#b8b3ff', shadeDeep: '#8f8df7', line: '#5a4fd8', accent: '#ff5fa8', ink: '#1d1a4a', sfx: ['#1d1a4a', '#ffffff'] };
const VARS = '--sk-card:#fff;--sk-ink:#1d1a4a;--sk-dim:#7e79a8;--sk-soft:#b8b3ff;--sk-pri:#8f8df7;--sk-pri-ink:#1d1a4a;--sk-acc:#ff5fa8;--sk-track:#c9cbe0;--sk-r:15px;--sk-bw:3.2px;--sk-sh:6px 7px 0 var(--sk-soft);--sk-btn-sh:var(--sk-sh);--sk-btn-line:var(--sk-ink);--sk-alt-sh:var(--sk-sh);--sk-alt-line:var(--sk-ink);--sk-tick:var(--sk-ink);--sk-fill:var(--sk-acc);--sk-on-pri:#fff;';
const pageCss = `:where(:root){${VARS}}
canvas.sakuga-fx{position:fixed;inset:0;width:100vw;height:100vh;pointer-events:none;z-index:2147483000}`;
document.head.append(Object.assign(document.createElement('style'), { textContent: pageCss }));

function applyTune() {
  const root = document.documentElement.style;
  if (tune.theme === 'Manga Ink') {
    P.fill = '#ffffff';
    P.shade = '#cfd2dc';
    P.shadeDeep = '#9da2b3';
    P.line = '#181822';
    P.ink = '#111118';
    P.accent = tune.accent || '#ff5fa8';
    P.sfx = ['#111118', '#ffffff'];
    root.setProperty('--sk-ink', '#111118');
    root.setProperty('--sk-soft', '#cfd2dc');
    root.setProperty('--sk-pri', '#a5a8b8');
    root.setProperty('--sk-acc', P.accent);
    root.setProperty('--sk-dim', '#666875');
  } else {
    P.fill = '#ffffff';
    P.shade = '#b8b3ff';
    P.shadeDeep = '#8f8df7';
    P.line = '#5a4fd8';
    P.ink = '#1d1a4a';
    P.accent = tune.accent || '#ff5fa8';
    P.sfx = ['#1d1a4a', '#ffffff'];
    root.setProperty('--sk-ink', '#1d1a4a');
    root.setProperty('--sk-soft', '#b8b3ff');
    root.setProperty('--sk-pri', '#8f8df7');
    root.setProperty('--sk-acc', P.accent);
    root.setProperty('--sk-dim', '#7e79a8');
  }
  baked.clear();
}

const reduce = matchMedia('(prefers-reduced-motion: reduce)');
let calm = reduce.matches; reduce.addEventListener?.('change', (e) => { calm = e.matches; });

// ───────── layers ─────────
let g = null, dpr = 1;
const front = { c: null, g: null, live: [], dirty: false }, layers = [front];
function ensureFront() {
  if (front.c || !document.body) return;
  front.c = document.querySelector('canvas.sakuga-fx') || Object.assign(document.createElement('canvas'), { className: 'sakuga-fx' });
  if (!front.c.parentNode) { front.c.setAttribute('aria-hidden', 'true'); document.body.append(front.c); }
  front.g = front.c.getContext('2d'); size();
}
function size() { dpr = Math.min(2.5, devicePixelRatio || 1); if (front.c) { front.c.width = innerWidth * dpr; front.c.height = innerHeight * dpr; } }
addEventListener('resize', size);
function backLayer(canvas) { const L = { c: canvas, g: canvas.getContext('2d'), live: [], dirty: false }; layers.push(L); return L; }
const add = (life, draw, L) => { const p = { t: 0, life, draw }; if (!calm) { L = L || front; if (L === front) ensureFront(); L.live.push(p); start(); } return p; };
const persist = (draw, layer) => add(Infinity, draw, layer);

function tick(dt) {
  for (const L of layers) {
    if (!L.c || (!L.live.length && !L.dirty)) continue;
    let ox = scrollX, oy = scrollY;
    if (L !== front) {
      if (!L.c.isConnected) { L.live = []; L.dirty = false; continue; }
      const r = L.c.getBoundingClientRect(), w = Math.round(r.width * dpr), h = Math.round(r.height * dpr);
      if (L.c.width !== w) L.c.width = w; if (L.c.height !== h) L.c.height = h; ox += r.left; oy += r.top;
    }
    g = L.g; g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, L.c.width / dpr, L.c.height / dpr);
    g.translate(-ox, -oy); g.lineJoin = g.lineCap = 'round';
    L.live = L.live.filter((p) => !p.dead && (p.t += dt) < p.life);
    for (const p of L.live) { g.save(); p.draw(p.t / p.life, p.t, dt); g.restore(); }
    L.dirty = L.live.length > 0;
  }
}

// ───────── the clock ─────────
let now = 0, last = 0, running = false;
const frames = new Set(), timers = [];
const later = (ms, f) => { timers.push({ at: now + ms / 1000, f }); start(); };
function advance(dt) {
  now += dt;
  const due = timers.filter((q) => q.at <= now).sort((a, b) => a.at - b.at);
  if (due.length) for (const q of due) timers.splice(timers.indexOf(q), 1);
  for (const q of due) q.f();
  for (const f of frames) f(dt);
  tick(dt);
}
function loop(ms) {
  if (!running) return;
  const dt = clamp((ms - last) / 1000, 0, 0.034); last = ms;
  if (!api.paused) advance(dt);
  if (!frames.size && !timers.length && layers.every((L) => !L.live.length && !L.dirty)) { running = false; return; }
  requestAnimationFrame(loop);
}
function start() { if (running) return; running = true; last = performance.now(); requestAnimationFrame(loop); }

// ───────── v1 core effects ─────────
function blob(cs, lw = 1.5, _, { lx = -1, arcs = false, deep = 1 } = {}) {
  const u = new Path2D(); for (const [x, y, r] of cs) if (r > 0.3) { u.moveTo(x + r, y); u.arc(x, y, r, 0, TAU); }
  g.save(); g.lineWidth = lw * 2; g.strokeStyle = P.line; g.stroke(u); g.restore();
  g.save(); g.clip(u); g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4); const r = cs[0] ? cs[0][2] : 8;
  g.save(); g.translate(lx * r * 0.2 * deep, -r * 0.26 * deep); g.fillStyle = P.fill; g.fill(u); g.restore();
  if (arcs) { g.strokeStyle = P.line; g.lineWidth = lw * 0.75; g.beginPath(); for (const [x, y, rr] of cs) if (rr > 3) { g.moveTo(x + Math.cos(-2.7) * rr, y + Math.sin(-2.7) * rr); g.arc(x, y, rr, -2.7, -0.5); } g.stroke(); }
  g.restore();
}
function shape(path, lw = 1.5, off = 3, fill = P.fill, stroke = P.line) {
  g.save(); g.lineWidth = lw * 2; g.strokeStyle = stroke; g.stroke(path); g.restore();
  g.save(); g.clip(path); g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4); g.translate(-off * 0.7, -off); g.fillStyle = fill; g.fill(path); g.restore();
}
function puff(x, y, { n = 5, size = 13, vx = 0, vy = -18, life = 0.8, spread = 1, layer } = {}) {
  size *= tune.fxScale;
  const lobes = Array.from({ length: n }, (_, i) => ({ a: (i / n) * TAU + rnd(0.6), d: rnd(0.25, 0.9) * size * spread, r: rnd(0.55, 1) * size, ph: rnd(TAU), sp: rnd(0.6, 1.3) }));
  lobes.unshift({ a: 0, d: 0, r: size, ph: 0, sp: 1 });
  add(life, (k, t) => {
    const grow = back(clamp(t / 0.22)), die = 1 - inn(clamp((k - 0.55) / 0.45)), px = x + vx * out(k) * life, py = y + vy * out(k) * life;
    blob(lobes.map((l) => [px + Math.cos(l.a + t * 0.9 * l.sp) * l.d * (0.5 + out(k) * 0.9), py + Math.sin(l.a + t * 0.9 * l.sp) * l.d * (0.5 + out(k) * 0.9) - out(k) * 5 * l.sp, l.r * grow * die * (1 + Math.sin(t * 9 + l.ph) * 0.05)]), 1.5, true, { lx: 0.5, arcs: size > 6.5, deep: 1.5 });
  }, layer);
}
function burst(x, y, { r = 44, spikes = 13, life = 0.34, layer } = {}) {
  r *= tune.fxScale;
  const j = Array.from({ length: spikes * 2 }, (_, i) => (i % 2 ? rnd(0.34, 0.5) : rnd(0.75, 1.15))), rot = rnd(TAU), pins = Array.from({ length: 8 }, (_, i) => ({ a: i / 8 * TAU + rnd(0.5), l: rnd(1.25, 1.75), w: rnd(0.03, 0.055) }));
  const star = (R, turn, inner = 1) => { const p = new Path2D(); j.forEach((m, i) => { const a = rot + turn + (i / j.length) * TAU, rr = R * (i % 2 ? m * inner : m); p[i ? 'lineTo' : 'moveTo'](x + Math.cos(a) * rr, y + Math.sin(a) * rr); }); p.closePath(); return p; };
  add(life, (k) => {
    const R = r * out(clamp(k / 0.3)), hollow = 1 + inn(clamp((k - 0.35) / 0.65)) * 1.3, r0 = R * 0.6 * Math.min(1.9, hollow);
    g.save(); g.fillStyle = P.accent; g.beginPath(); for (const n of pins) { const l = R * n.l; if (l <= r0) continue; g.moveTo(x + Math.cos(n.a - n.w) * r0, y + Math.sin(n.a - n.w) * r0); g.lineTo(x + Math.cos(n.a) * l, y + Math.sin(n.a) * l); g.lineTo(x + Math.cos(n.a + n.w) * r0, y + Math.sin(n.a + n.w) * r0); } g.fill(); g.restore();
    const big = star(R * 1.16, 0.19, hollow); g.save(); g.fillStyle = P.shade; g.fill(big); g.strokeStyle = P.line; g.lineWidth = 1.2; g.stroke(big); g.restore();
    shape(star(R * 0.84, 0, hollow), 1.4, 3);
  }, layer);
}
// 3D cel-shaded polyhedron primitives shared by shards(), yutaponCubes(), and pebble()
const MESH_CUBE = {
  v: [[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],[-1,-1,1],[1,-1,1],[1,1,1],[-1,1,1]],
  f: [[0,1,2,3],[4,7,6,5],[0,4,5,1],[2,6,7,3],[0,3,7,4],[1,5,6,2]],
};
const MESH_FRUSTUM = {
  v: [
    [-0.64,-0.82,-0.64],[0.64,-0.82,-0.64],[0.64,-0.82,0.64],[-0.64,-0.82,0.64],
    [-1.04, 0.92,-1.04],[1.04, 0.92,-1.04],[1.04, 0.92,1.04],[-1.04, 0.92,1.04],
  ],
  f: [[0,1,2,3],[4,7,6,5],[0,4,5,1],[1,5,6,2],[2,6,7,3],[3,7,4,0]],
};
const MESH_PYRAMID = {
  v: [
    [0.06,-1.25,0.04],
    [-0.98,0.72,-0.92],[0.96,0.72,-0.92],[0.96,0.72,0.94],[-0.98,0.72,0.94],
  ],
  f: [[1,4,3,2],[0,1,2],[0,2,3],[0,3,4],[0,4,1]],
};
function rot3(v, rx, ry, rz) {
  let [x, y, z] = v;
  let cy = Math.cos(rx), sy = Math.sin(rx); [y, z] = [y * cy - z * sy, y * sy + z * cy];
  cy = Math.cos(ry); sy = Math.sin(ry); [x, z] = [x * cy + z * sy, -x * sy + z * cy];
  cy = Math.cos(rz); sy = Math.sin(rz); [x, y] = [x * cy - y * sy, x * sy + y * cy];
  return [x, y, z];
}
const oblique = () => (Math.random() < 0.5 ? 1 : -1) * rnd(0.45, 1.05) + (Math.random() < 0.5 ? 0 : Math.PI);
function drawPoly3D(px, py, mesh, [sx, sy, sz], [rx, ry, rz], lw = 1.6, { focal = 0, zOff = 0, accent = false } = {}) {
  const tv = mesh.v.map(([vx, vy, vz]) => rot3([vx * sx, vy * sy, vz * sz], rx, ry, rz));
  const proj = (v) => {
    if (!focal) return [px + v[0], py + v[1]];
    const s = focal / Math.max(46, focal - (v[2] + zOff));
    return [px + v[0] * s, py + v[1] * s];
  };
  const pv = tv.map(proj);
  const vis = [];
  for (const idx of mesh.f) {
    const p0 = tv[idx[0]], p1 = tv[idx[1]], p2 = tv[idx[2]];
    let cx = 0, cy = 0, cz = 0;
    for (const ii of idx) { cx += tv[ii][0]; cy += tv[ii][1]; cz += tv[ii][2]; }
    const inv = 1 / idx.length; cx *= inv; cy *= inv; cz *= inv;
    const e1x = p1[0] - p0[0], e1y = p1[1] - p0[1], e1z = p1[2] - p0[2];
    const e2x = p2[0] - p0[0], e2y = p2[1] - p0[1], e2z = p2[2] - p0[2];
    let nx = e1y * e2z - e1z * e2y, ny = e1z * e2x - e1x * e2z, nz = e1x * e2y - e1y * e2x;
    const nl = Math.hypot(nx, ny, nz) || 1; nx /= nl; ny /= nl; nz /= nl;
    if (nx * cx + ny * cy + nz * cz < 0) { nx = -nx; ny = -ny; nz = -nz; }
    if (focal) {
      const camDot = nx * (-cx) + ny * (-cy) + nz * (focal - (cz + zOff));
      if (camDot <= 0) continue;
    } else if (nz <= 0.04) continue;
    const lum = nx * -0.52 + ny * -0.68 + nz * 0.52;
    vis.push({ idx, zAvg: cz, lum });
  }
  if (!vis.length) return;
  const ranked = [...vis].sort((a, b) => b.lum - a.lum);
  const colMap = new Map();
  if (accent) {
    ranked.forEach((f, i) => colMap.set(f, i === 0 ? P.fill : P.accent));
  } else if (ranked.length === 1) {
    colMap.set(ranked[0], ranked[0].lum > 0.15 ? P.fill : P.shade);
  } else if (ranked.length === 2) {
    colMap.set(ranked[0], ranked[0].lum > 0.05 ? P.fill : P.shade);
    colMap.set(ranked[1], ranked[1].lum < -0.15 ? P.shadeDeep : P.shade);
    if (colMap.get(ranked[0]) === colMap.get(ranked[1])) colMap.set(ranked[1], P.shadeDeep);
  } else {
    ranked.forEach((f, i) => {
      const col = i === 0 ? (f.lum > -0.1 ? P.fill : P.shade)
        : i === ranked.length - 1 ? P.shadeDeep
        : (f.lum > 0.36 ? P.fill : (f.lum < -0.25 ? P.shadeDeep : P.shade));
      colMap.set(f, col);
    });
  }
  vis.sort((a, b) => a.zAvg - b.zAvg);
  const pScale = focal ? clamp(focal / Math.max(60, focal - zOff), 0.72, 1.48) : 1;
  g.save(); g.lineJoin = 'round'; g.lineCap = 'round';
  for (const f of vis) {
    g.beginPath();
    f.idx.forEach((ii, q) => g[q ? 'lineTo' : 'moveTo'](pv[ii][0], pv[ii][1]));
    g.closePath();
    g.fillStyle = colMap.get(f); g.fill();
    g.strokeStyle = P.ink; g.lineWidth = lw * pScale; g.stroke();
  }
  g.restore();
}

function shards(x, y, { n = 7, speed = 190, size = 5, life = 0.75, dir = -Math.PI / 2, arc = Math.PI, grav = 420, layer } = {}) {
  size *= tune.fxScale;
  for (let i = 0; i < n; i++) {
    const a = dir + rnd(-arc, arc) / 2, v = speed * rnd(0.5, 1.15), s = size * rnd(0.85, 1.38);
    const pick = Math.random();
    const mesh = pick < 0.45 ? MESH_PYRAMID : (pick < 0.80 ? MESH_FRUSTUM : MESH_CUBE);
    const rx0 = oblique(), ry0 = oblique(), rz0 = rnd(TAU), wrx = rnd(-6.2, 6.2), wry = rnd(-6.2, 6.2), wrz = rnd(-5.0, 5.0);
    const stretch = mesh === MESH_PYRAMID ? [1.05, 1.15, 0.92] : [1.08, 0.88, 0.92];
    add(life * rnd(0.72, 1.04), (k, t) => {
      const qt = tune.onTwos ? Math.floor(t * 16) / 16 : t;
      const px = x + Math.cos(a) * v * t, py = y + Math.sin(a) * v * t + grav * t * t;
      const sc = s * back(clamp(t / 0.10)) * (1 - inn(clamp((k - 0.58) / 0.42)));
      if (sc < 1.2) return;
      drawPoly3D(px, py, mesh, [sc * stretch[0], sc * stretch[1], sc * stretch[2]], [rx0 + wrx * qt, ry0 + wry * qt, rz0 + wrz * qt], Math.max(1.1, Math.min(1.85, sc * 0.21)));
    }, layer);
  }
}
function ring(x, y, { rx = 40, ry = 12, rot = 0, life = 0.5, w = 5, col, stroke, layer } = {}) {
  rx *= tune.fxScale; ry *= tune.fxScale; w *= tune.fxScale;
  add(life, (k) => {
    const s = out(k), lw = w * (1 - inn(clamp((k - 0.25) / 0.75)));
    if (lw < 0.3) return;
    g.beginPath(); g.ellipse(x, y, rx * (0.28 + s), ry * (0.28 + s), rot, 0, TAU);
    g.strokeStyle = stroke || P.ink; g.lineWidth = lw + 3.2; g.stroke();
    g.strokeStyle = col || P.fill; g.lineWidth = lw; g.stroke();
  }, layer);
}
function splash(x, y, { w = 34, h = 26, life = 0.7 } = {}) {
  w *= tune.fxScale; h *= tune.fxScale;
  const n = 7, ts = Array.from({ length: n }, (_, i) => ({ u: i / (n - 1) - 0.5, h: h * rnd(0.55, 1.1) * (1 - Math.abs(i / (n - 1) - 0.5) * 0.7), lean: rnd(-0.4, 0.4), d: rnd(0, 0.14) }));
  add(life, (k) => {
    const p = new Path2D(), tips = []; p.moveTo(x - w * 0.62, y);
    ts.forEach((s) => { const kk = clamp((k - s.d) / 0.8), up = Math.sin(kk * Math.PI) * s.h * (1 - kk * 0.25), bx = x + s.u * w, half = w / n * 0.62, tx = bx + (s.u * 1.6 + s.lean) * up * 0.5; tips.push([tx, y - up, up]); p.quadraticCurveTo(bx - half, y - up * 0.25, tx, y - up); p.quadraticCurveTo(bx + half * 0.5, y - up * 0.3, bx + half, y); });
    p.lineTo(x + w * 0.62, y); p.closePath();
    g.save(); g.lineWidth = 2.8; g.strokeStyle = P.line; g.stroke(p); g.restore(); g.fillStyle = P.shade; g.fill(p);
    g.save(); g.clip(p); g.fillStyle = P.fill; for (const [tx, ty, up] of tips) if (up > 4) { g.beginPath(); g.ellipse(tx, ty + up * 0.2, up * 0.2 + 1.4, up * 0.34, 0, 0, TAU); g.fill(); } g.restore();
  });
  for (let i = 0; i < 7; i++) {
    const a = -Math.PI / 2 + rnd(-1.1, 1.1), v = rnd(100, 210), r0 = rnd(2, 4) * tune.fxScale;
    add(life * rnd(0.8, 1.15), (k, t) => {
      const px = x + Math.cos(a) * v * t, py = y - 6 + Math.sin(a) * v * t + 520 * t * t, r = r0 * (1 - inn(clamp((k - 0.6) / 0.4))), ang = Math.atan2(Math.sin(a) * v + 1040 * t, Math.cos(a) * v), d = new Path2D();
      g.translate(px, py); g.rotate(ang); d.moveTo(-r * 2.6, 0); d.quadraticCurveTo(-r * 0.6, -r * 1.05, r * 0.5, -r * 0.9); d.arc(r * 0.4, 0, r * 0.95, -1.4, 1.4); d.quadraticCurveTo(-r * 0.6, r * 1.05, -r * 2.6, 0); if (r > 0.5) shape(d, 1, r * 0.5);
    });
  }
}
function slash(x, y, { len = 110, ang = -0.5, life = 0.42, thick = 15, col, flip = 1 } = {}) {
  len *= tune.fxScale; thick *= tune.fxScale;
  const R = len * 0.9, cx = x - Math.cos(ang - Math.PI / 2 * flip) * R * 0.86, cy = y - Math.sin(ang - Math.PI / 2 * flip) * R * 0.86;
  const a0 = ang - Math.PI / 2 * flip - 0.66 * flip, sweep = 1.32 * flip, c = col || P.accent;
  add(life, (k) => {
    const head = out(clamp(k / 0.42)), tail = inn(clamp((k - 0.22) / 0.78)); if (head - tail < 0.01) return;
    const cres = (T) => { const p = new Path2D(), N = 28; for (let i = 0; i <= N; i++) { const u = lerp(tail, head, i / N), a = a0 + sweep * u; p[i ? 'lineTo' : 'moveTo'](cx + Math.cos(a) * R, cy + Math.sin(a) * R); } for (let i = N; i >= 0; i--) { const q = i / N, u = lerp(tail, head, q), a = a0 + sweep * u, rr = R - T * Math.sin(q * Math.PI) ** 0.7; p.lineTo(cx + Math.cos(a) * rr, cy + Math.sin(a) * rr); } p.closePath(); return p; };
    g.save(); g.fillStyle = c; g.fill(cres(thick)); g.restore(); g.fillStyle = P.fill; g.fill(cres(thick * 0.44));
    g.strokeStyle = P.ink; g.lineWidth = 1.8; g.stroke(cres(thick));
  });
}
function lines(x, y, { n = 7, dir = Math.PI, len = 46, spread = 26, life = 0.3, col, layer } = {}) {
  len *= tune.fxScale;
  for (let i = 0; i < n; i++) {
    const o = rnd(-spread, spread), l = len * rnd(0.5, 1.3), d = rnd(0, 0.25), w = rnd(1.1, 2.6);
    add(life, (k) => {
      const kk = clamp((k - d) / (1 - d)), a = out(kk), b = inn(kk), px = x - Math.sin(dir) * o, py = y + Math.cos(dir) * o;
      g.strokeStyle = col || P.ink; g.lineWidth = w * (1 - b);
      g.beginPath(); g.moveTo(px + Math.cos(dir) * l * b * 1.4, py + Math.sin(dir) * l * b * 1.4); g.lineTo(px + Math.cos(dir) * l * (0.2 + a * 1.2), py + Math.sin(dir) * l * (0.2 + a * 1.2));
      if (kk > 0 && g.lineWidth > 0.2) g.stroke();
    }, layer);
  }
}
function ticks(x, y, { n = 3, r = 16, len = 9, dir = -0.9, life = 0.4, fan = 0.42, col } = {}) {
  len *= tune.fxScale;
  add(life, (k) => {
    const a = out(clamp(k / 0.5)), b = inn(clamp((k - 0.4) / 0.6)); g.save(); g.fillStyle = col || P.accent; g.beginPath();
    for (let i = 0; i < n; i++) { const an = dir + (i - (n - 1) / 2) * fan, r0 = r + len * b * 1.25, r1 = r + len * a * 1.25, hw = 0.07 + 2.2 / (r1 + 8); if (r1 - r0 < 0.6) continue; g.moveTo(x + Math.cos(an) * r0, y + Math.sin(an) * r0); g.lineTo(x + Math.cos(an - hw) * r1, y + Math.sin(an - hw) * r1); g.lineTo(x + Math.cos(an + hw) * r1, y + Math.sin(an + hw) * r1); g.closePath(); }
    g.fill(); g.restore();
  });
}
function donut(x, y, { r = 20, vx = 30, vy = -50, life = 1, tilt = -0.25 } = {}) {
  r *= tune.fxScale; const ph = rnd(TAU);
  add(life, (k, t) => {
    const s = back(clamp(t / 0.22)) * (1 - inn(clamp((k - 0.6) / 0.4))), px = x + vx * out(k) * life, py = y + vy * out(k) * life, hole = 0.42 + 0.22 * k, p = new Path2D(); if (s < 0.03) return;
    for (const [m, bump] of [[1, 0.09], [hole, 0.05]]) for (let i = 0; i <= 48; i++) { const a = i / 48 * TAU, rr = r * s * m * (1 + bump * Math.sin(a * 9 + ph + t * 2)), ex = Math.cos(a) * rr, ey = Math.sin(a) * rr * 0.52; p[i ? 'lineTo' : 'moveTo'](px + ex * Math.cos(tilt) - ey * Math.sin(tilt), py + ex * Math.sin(tilt) + ey * Math.cos(tilt)); }
    g.save(); g.lineWidth = 3; g.strokeStyle = P.line; g.stroke(p); g.restore(); g.save(); g.clip(p, 'evenodd'); g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4); g.translate(r * 0.06, -r * 0.2); g.fillStyle = P.fill; g.fill(p, 'evenodd'); g.restore();
  });
}
function wob(x, y, { dir = 1, r = 16, life = 0.45 } = {}) {
  add(life, (k) => { g.strokeStyle = P.ink; g.lineWidth = 2.2 * (1 - k); if (g.lineWidth < 0.2) return; g.beginPath(); for (const d of [0, 7]) { const rr = r + d + out(k) * 8, c = dir > 0 ? 0 : Math.PI; g.moveTo(x - dir * r + Math.cos(c - 0.45) * rr, y + Math.sin(c - 0.45) * rr); g.arc(x - dir * r, y, rr, c - 0.45, c + 0.45); } g.stroke(); });
}
function kira(x, y, { r = 9, life = 0.6, col, edge } = {}) {
  r *= tune.fxScale;
  add(life, (k, t) => {
    const s = r * Math.sin(k * Math.PI) ** 0.6, q = s * 0.16, p = new Path2D(); if (s < 0.4) return;
    g.translate(x, y); g.rotate(Math.sin(t * 3) * 0.18); p.moveTo(0, -s); p.quadraticCurveTo(q, -q, s * 0.72, 0); p.quadraticCurveTo(q, q, 0, s); p.quadraticCurveTo(-q, q, -s * 0.72, 0); p.quadraticCurveTo(-q, -q, 0, -s);
    g.save(); g.fillStyle = col || P.accent; g.fill(p); g.restore(); g.strokeStyle = edge || P.accent; g.lineWidth = 1.6; g.stroke(p);
  });
}

// ───────── v2 NEW SAKUGA FX PRIMITIVES ─────────

// 1. YUTAPON CUBES: true perspective-foreshortened 3D hero monoliths, chiseled slabs & Promare shards (Yutaka Nakamura / Trigger tribute)
function yutaponCubes(x, y, { n = 12, speed = 260, size = 16, life = 0.88, grav = 380, spread = 32, dir = -Math.PI / 2, arc = TAU, focal = 200, depth = 'all', layer } = {}) {
  size *= tune.fxScale;
  const shapes = [
    [MESH_CUBE, [1.0, 1.0, 1.0]],
    [MESH_CUBE, [1.38, 0.76, 0.86]],     // chiseled wide slab
    [MESH_CUBE, [0.76, 1.35, 0.88]],     // tall broken pillar
    [MESH_FRUSTUM, [1.05, 0.96, 1.02]],  // beveled stone block
    [MESH_PYRAMID, [0.95, 1.15, 0.92]],  // angular Promare shard
  ];
  for (let i = 0; i < n; i++) {
    const a = arc >= TAU - 0.01 ? (i / n) * TAU + rnd(-0.24, 0.24) : dir + rnd(-arc / 2, arc / 2);
    // 3-tier scale & camera-depth hierarchy: foreground hero monoliths rushing toward lens + mid slabs + fast tiny shards!
    const tier = depth === 'back' ? 2 : (i % 4 === 0 ? 0 : (i % 4 === 3 ? 2 : 1));
    const [mesh, ratio] = tier === 0
      ? shapes[i % 4]
      : (tier === 2 ? shapes[4] : shapes[i % shapes.length]);
    const tierScale = tier === 0 ? rnd(1.18, 1.56) : (tier === 1 ? rnd(0.76, 1.08) : rnd(0.46, 0.72));
    const baseS = size * tierScale;
    const v = speed * (tier === 0 ? rnd(0.75, 1.12) : (tier === 2 ? rnd(1.05, 1.48) : rnd(0.58, 1.12)));
    const vz = depth === 'back' ? -rnd(45, 95) : (tier === 0 ? rnd(55, 92) : (tier === 1 ? rnd(-10, 42) : rnd(-25, 25)));
    const ox = Math.cos(a) * rnd(8, spread), oy = Math.sin(a) * rnd(8, spread);
    const rx0 = oblique(), ry0 = oblique(), rz0 = rnd(TAU), wrx = rnd(-5.8, 5.8), wry = rnd(-5.8, 5.8), wrz = rnd(-4.6, 4.6);
    const lLife = life * (tier === 0 ? rnd(0.88, 1.08) : rnd(0.72, 1.0));
    const accent = tier === 2 && depth !== 'back' && i % 8 === 7;
    add(lLife, (k, t) => {
      const qt = tune.onTwos ? Math.floor(t * 16) / 16 : t;
      const sc = back(clamp(t / 0.10)) * (1 - inn(clamp((k - 0.62) / 0.38)));
      if (sc < 0.08) return;
      const travel = out(k) * lLife * 0.62;
      const zOff = vz * out(k);
      const pBoost = focal ? focal / Math.max(70, focal - zOff) : 1;
      const px = x + (ox + Math.cos(a) * v * travel) * (0.72 + 0.28 * pBoost);
      const py = y + (oy + Math.sin(a) * v * travel) * (0.72 + 0.28 * pBoost) + grav * t * t * 0.44;
      const s = baseS * sc * 0.56;
      drawPoly3D(px, py, mesh, [s * ratio[0], s * ratio[1], s * ratio[2]], [rx0 + wrx * qt, ry0 + wry * qt, rz0 + wrz * qt], Math.max(1.25, 2.1 * Math.min(1, sc)), { focal, zOff, accent });
    }, layer);
  }
}

// 1b. YOSHINARI ANGLED CRATER SMOKE PLUME: organic scalloped billowing cumulus column erupting outward FROM the shockwave rim (never poking the center card!)
function smokePlume(x, y, { ang = -0.76, startR = 62, len = 136, headR = 34, life = 0.78, layer } = {}) {
  startR *= tune.fxScale; len *= tune.fxScale; headR *= tune.fxScale;
  const seed = rnd(TAU);
  // Asymmetric multi-scale Yoshinari cloud crown lobes + tapering billowing neck puffs
  const lobes = [
    { u:  0.00, v:  0.00, r: 0.96 },
    { u:  0.54, v: -0.46, r: 0.76 },
    { u:  0.48, v:  0.52, r: 0.66 },
    { u: -0.36, v: -0.48, r: 0.58 },
    { u: -0.42, v:  0.44, r: 0.62 },
    { u:  0.90, v: -0.06, r: 0.50 },
    { u:  0.76, v:  0.34, r: 0.44 },
  ];
  add(life, (k, t) => {
    const enter = out(clamp(k / 0.28));
    const exit = inn(clamp((k - 0.52) / 0.48));
    const s = back(clamp(t / 0.12)) * (1 - exit);
    if (s < 0.08) return;
    const L = startR + (len - startR) * (0.34 + 0.74 * enter);
    const R = headR * (0.48 + 0.60 * enter) * (1 - exit * 0.85);
    const stalkAlive = 1 - inn(clamp((k - 0.14) / 0.34));
    const ca = Math.cos(ang), sa = Math.sin(ang);
    const nx = -sa, ny = ca;
    const hx = x + ca * L, hy = y + sa * L;
    // Build ONE unified Path2D: scalloped billowing cloud neck (starting cleanly at startR) + organic Yoshinari cloud head!
    const u = new Path2D();
    if (stalkAlive > 0.08) {
      // Soft tapered cloud neck puffs connecting the rim cleanly to the billowing head (no stiff cone!)
      const nNeck = 3;
      for (let i = 0; i < nNeck; i++) {
        const f = (i + 0.35) / nNeck;
        const d = lerp(startR * (1 + (1 - stalkAlive) * 0.45), L - R * 0.4, f);
        const rr = R * lerp(0.24, 0.54, f) * stalkAlive;
        const wobOff = Math.sin(f * 5 + seed) * R * 0.16;
        const cx = x + ca * d + nx * wobOff, cy = y + sa * d + ny * wobOff;
        if (rr > 2) { u.moveTo(cx + rr, cy); u.arc(cx, cy, rr, 0, TAU); }
      }
    }
    const pts = [];
    for (const lb of lobes) {
      const cx = hx + ca * (lb.u * R * 0.74) + nx * (lb.v * R * 0.74);
      const cy = hy + sa * (lb.u * R * 0.74) + ny * (lb.v * R * 0.74);
      const rr = R * lb.r * (1 + 0.06 * Math.sin(t * 7 + lb.u * 4 + seed));
      pts.push([cx, cy, rr]);
      u.moveTo(cx + rr, cy); u.arc(cx, cy, rr, 0, TAU);
    }
    // Unified crisp navy outline + deep/mid lavender two-tone cel shadow belly + bright white top-left crown + Yoshinari inner curl lines!
    g.save(); g.lineWidth = 4.2 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(u); g.restore();
    g.save(); g.clip(u);
    g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
    g.save(); g.translate(-R * 0.24, -R * 0.30); g.fillStyle = P.fill; g.fill(u); g.restore();
    g.strokeStyle = P.line; g.lineWidth = 1.4; g.beginPath();
    for (let i = 0; i < 5; i++) {
      const [cx, cy, rr] = pts[i];
      if (rr > 6) { g.moveTo(cx + Math.cos(-2.45) * rr * 0.78, cy + Math.sin(-2.45) * rr * 0.78); g.arc(cx, cy, rr * 0.78, -2.45, -0.45); }
    }
    g.stroke();
    g.restore();
  }, layer);
}

// 1c. PERSPECTIVE IMPACT RAYS & SHARP THRUST WEDGES (Promare / Trigger tapered diagonal energy darts + speed spikes — zero blunt caps!)
function impactRays(x, y, { innerR = 64, outerR = 196, life = 0.44, layer } = {}) {
  innerR *= tune.fxScale; outerR *= tune.fxScale;
  // 5 bold tapered cel thrust wedges pointing sharply outward in perspective (wide base at crater rim → razor tip!)
  const wedges = [
    { a: -2.42, hw: 0.085, l: 1.06 },
    { a: -0.72, hw: 0.095, l: 1.14 },
    { a:  0.68, hw: 0.090, l: 1.10 },
    { a:  2.36, hw: 0.082, l: 1.02 },
    { a:  1.62, hw: 0.068, l: 0.96 },
  ];
  // 22 razor radial navy & hot-pink Promare perspective needles
  const spikes = Array.from({ length: 22 }, (_, i) => ({
    a: (i / 22) * TAU + rnd(-0.07, 0.07),
    r0: innerR * rnd(0.84, 1.10),
    r1: outerR * rnd(0.86, 1.28),
    w: rnd(0.012, 0.034),
    pink: i % 3 === 0,
  }));
  add(life, (k) => {
    const enter = out(clamp(k / 0.22));
    const exit = inn(clamp((k - 0.34) / 0.66));
    if (exit > 0.96) return;
    // Bold tapered white+lavender cel perspective wedges with crisp navy outline
    for (const w of wedges) {
      const r0 = innerR * (0.76 + 0.65 * exit), r1 = outerR * w.l * (0.42 + 0.68 * enter);
      if (r1 - r0 < 12) continue;
      const hw = w.hw * (1 - exit * 0.82);
      const p = new Path2D();
      p.moveTo(x + Math.cos(w.a - hw) * r0, y + Math.sin(w.a - hw) * r0);
      p.lineTo(x + Math.cos(w.a) * r1, y + Math.sin(w.a) * r1);
      p.lineTo(x + Math.cos(w.a + hw) * r0, y + Math.sin(w.a + hw) * r0);
      p.closePath();
      g.fillStyle = P.fill; g.fill(p);
      g.strokeStyle = P.ink; g.lineWidth = 1.65 * (1 - exit * 0.6); g.stroke(p);
    }
    // Razor radial navy & hot-pink spikes
    for (const sp of spikes) {
      const r0 = sp.r0 + (sp.r1 - sp.r0) * exit * 0.85;
      const r1 = sp.r0 + (sp.r1 - sp.r0) * enter;
      if (r1 - r0 < 6) continue;
      const hw = sp.w * (1 - exit * 0.75);
      g.beginPath();
      g.moveTo(x + Math.cos(sp.a) * r1, y + Math.sin(sp.a) * r1);
      g.lineTo(x + Math.cos(sp.a - hw) * r0, y + Math.sin(sp.a - hw) * r0);
      g.lineTo(x + Math.cos(sp.a + hw) * r0, y + Math.sin(sp.a + hw) * r0);
      g.closePath();
      g.fillStyle = sp.pink ? P.accent : P.ink;
      g.fill();
    }
  }, layer);
}

// 2. KUTSUNA LIGHTNING: jagged branching cel lightning stepped on twos
function buildBoltPoly(x1, y1, x2, y2, segs, jag) {
  const pts = [[x1, y1]], dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1;
  const nx = -dy / len, ny = dx / len;
  for (let i = 1; i < segs; i++) {
    const u = i / segs, off = (i % 2 ? 1 : -1) * rnd(0.35, 1) * jag * Math.sin(u * Math.PI);
    pts.push([x1 + dx * u + nx * off, y1 + dy * u + ny * off]);
  }
  pts.push([x2, y2]);
  return pts;
}
function drawTaperedBolt(pts, w, fill, stroke) {
  if (pts.length < 2 || w < 0.3) return;
  const left = [], right = [];
  for (let i = 0; i < pts.length; i++) {
    const u = i / (pts.length - 1), prev = pts[Math.max(0, i - 1)], next = pts[Math.min(pts.length - 1, i + 1)];
    const dx = next[0] - prev[0], dy = next[1] - prev[1], l = Math.hypot(dx, dy) || 1;
    const nx = -dy / l, ny = dx / l;
    const half = w * (0.2 + 0.8 * Math.sin(u * Math.PI) ** 0.55) * (i === 0 || i === pts.length - 1 ? 0.08 : 1);
    left.push([pts[i][0] + nx * half, pts[i][1] + ny * half]);
    right.push([pts[i][0] - nx * half, pts[i][1] - ny * half]);
  }
  const p = new Path2D();
  p.moveTo(left[0][0], left[0][1]);
  for (let i = 1; i < left.length; i++) p.lineTo(left[i][0], left[i][1]);
  for (let i = right.length - 1; i >= 0; i--) p.lineTo(right[i][0], right[i][1]);
  p.closePath();
  g.save(); g.strokeStyle = stroke; g.lineWidth = Math.max(1.6, w * 0.62); g.lineJoin = 'miter'; g.miterLimit = 3; g.stroke(p); g.fillStyle = fill; g.fill(p); g.restore();
}
function kutsunaBolt(x1, y1, x2, y2, { width = 9, jag = 22, branches = 2, life = 0.42, stepHz = 14, pinkSparks = true } = {}) {
  width *= tune.fxScale; jag *= tune.fxScale;
  let lastStep = -1, main = [], forks = [];
  const regen = () => {
    main = buildBoltPoly(x1, y1, x2, y2, 6, jag);
    forks = [];
    for (let i = 0; i < branches; i++) {
      const idx = 1 + Math.floor(rnd(main.length - 2));
      const [bx, by] = main[idx];
      const ang = Math.atan2(y2 - y1, x2 - x1) + (i % 2 ? 1 : -1) * rnd(0.45, 1.05);
      const bl = Math.hypot(x2 - x1, y2 - y1) * rnd(0.26, 0.48);
      forks.push(buildBoltPoly(bx, by, bx + Math.cos(ang) * bl, by + Math.sin(ang) * bl, 4, jag * 0.55));
    }
  };
  regen();
  add(life, (k, t) => {
    const step = tune.onTwos ? Math.floor(t * stepHz) : Math.floor(t * 24);
    if (step !== lastStep) { lastStep = step; regen(); }
    const w = width * back(clamp(t / 0.06)) * (1 - inn(clamp((k - 0.35) / 0.65)));
    if (w < 0.4) return;
    // Shadow halo offset in lavender, then crisp white core with violet outline
    g.save(); g.translate(2.5, 2.5);
    drawTaperedBolt(main, w * 1.08, P.shade, P.line);
    g.restore();
    drawTaperedBolt(main, w, P.fill, P.line);
    for (const f of forks) drawTaperedBolt(f, w * 0.62, pinkSparks ? P.fill : P.shade, pinkSparks ? P.accent : P.line);
  });
}

// 3. MANGA FOCUS LINES (集中線): tapered radial concentration lines around a clear center box
function focusLines(cx, cy, { rx = 180, ry = 120, outer = 520, n = 48, life = 0.46, stepHz = 12 } = {}) {
  outer *= tune.fxScale;
  const makeSpokes = () => Array.from({ length: n }, (_, i) => ({
    a: (i / n) * TAU + rnd(-0.04, 0.04),
    inScale: rnd(0.88, 1.24),
    w: rnd(0.008, 0.026),
    heavy: Math.random() < 0.48,
    pink: Math.random() < 0.08,
  }));
  let spokes = makeSpokes(), lastStep = -1;
  add(life, (k, t) => {
    const step = tune.onTwos ? Math.floor(t * stepHz) : Math.floor(t * 24);
    if (step !== lastStep) { lastStep = step; spokes = makeSpokes(); }
    const enter = out(clamp(k / 0.22));
    const exit = inn(clamp((k - 0.42) / 0.58));
    for (const s of spokes) {
      const ca = Math.cos(s.a), sa = Math.sin(s.a);
      const rInnerBase = Math.hypot(rx * ca, ry * sa) * s.inScale;
      const r0 = lerp(outer * 0.85, rInnerBase, enter) + (outer - rInnerBase) * exit;
      const r1 = outer * (1 + exit * 0.25);
      if (r1 - r0 < 4) continue;
      const hw = s.w * (1 - exit * 0.7);
      g.beginPath();
      g.moveTo(cx + ca * r0, cy + sa * r0);
      g.lineTo(cx + Math.cos(s.a - hw) * r1, cy + Math.sin(s.a - hw) * r1);
      g.lineTo(cx + Math.cos(s.a + hw) * r1, cy + Math.sin(s.a + hw) * r1);
      g.closePath();
      g.fillStyle = s.pink ? P.accent : (s.heavy ? P.ink : P.line);
      g.fill();
    }
  });
}

// 4. WIND RIBBON: curling two-tone cel motion ribbon (Swipe Deck & Undo swirls)
function windRibbon(x, y, { len = 135, ang = 0, curl = 1, thick = 11, life = 0.48, layer } = {}) {
  len *= tune.fxScale; thick *= tune.fxScale;
  add(life, (k) => {
    const head = out(clamp(k / 0.46)), tail = inn(clamp((k - 0.18) / 0.82));
    if (head - tail < 0.02) return;
    const N = 26, pts = [];
    for (let i = 0; i <= N; i++) {
      const u = lerp(tail, head, i / N);
      const px = (u - 0.45) * len;
      const wave = Math.sin(u * Math.PI * 1.45) * 20 * curl + (u > 0.72 ? -Math.pow((u - 0.72) / 0.28, 2) * 26 * curl : 0);
      pts.push([px, wave, Math.sin((i / N) * Math.PI) ** 0.65 * thick * (1 - tail * 0.4)]);
    }
    const build = (scale, dyOff = 0) => {
      const top = [], bot = [];
      for (let i = 0; i < pts.length; i++) {
        const p = pts[i], prev = pts[Math.max(0, i - 1)], next = pts[Math.min(pts.length - 1, i + 1)];
        const dx = next[0] - prev[0], dy = next[1] - prev[1], l = Math.hypot(dx, dy) || 1;
        const nx = -dy / l, ny = dx / l, hw = p[2] * scale;
        top.push([p[0] + nx * hw, p[1] + ny * hw + dyOff]);
        bot.push([p[0] - nx * hw, p[1] - ny * hw + dyOff]);
      }
      const path = new Path2D();
      path.moveTo(top[0][0], top[0][1]);
      for (let i = 1; i < top.length; i++) path.lineTo(top[i][0], top[i][1]);
      for (let i = bot.length - 1; i >= 0; i--) path.lineTo(bot[i][0], bot[i][1]);
      path.closePath();
      return path;
    };
    g.translate(x, y); g.rotate(ang);
    const outer = build(1), inner = build(0.45, -thick * 0.22);
    g.fillStyle = P.shade; g.fill(outer);
    g.fillStyle = P.fill; g.fill(inner);
    g.strokeStyle = P.ink; g.lineWidth = 2; g.stroke(outer);
  }, layer);
}

// 5. SMEAR STREAKS: Nakamura-style tapered dry-brush smear wisps (zero blunt cutoff — every streak tapers to sharp points)
function smearTrail(x, y, w, h, { dir = 1, tail = 130, travel = 110, life = 0.34, vertical = false, layer } = {}) {
  tail *= tune.fxScale; travel *= tune.fxScale;
  // Asymmetric hand-drawn dry-brush streaks staggered across the card's height (or width)
  const streaks = [
    { u: -0.44, len: 1.05, th: 5.5, off: 0.05, fill: true },
    { u: -0.32, len: 0.72, th: 3.2, off: 0.14, fill: false },
    { u: -0.20, len: 1.18, th: 7.5, off: 0.00, fill: true },
    { u: -0.06, len: 0.85, th: 4.5, off: 0.12, fill: true },
    { u:  0.08, len: 0.62, th: 2.8, off: 0.20, fill: false },
    { u:  0.22, len: 1.12, th: 7.0, off: 0.02, fill: true },
    { u:  0.34, len: 0.78, th: 3.6, off: 0.10, fill: false },
    { u:  0.44, len: 0.96, th: 5.0, off: 0.06, fill: true },
  ].map((s) => ({ ...s, len: s.len * rnd(0.86, 1.14), th: s.th * tune.fxScale }));

  add(life, (k) => {
    const head = out(clamp(k / 0.34)), tailK = inn(clamp((k - 0.18) / 0.82));
    const span = head - tailK;
    if (span < 0.02) return;
    const shift = dir * travel * out(clamp(k / 0.65));
    for (const s of streaks) {
      const L = tail * s.len * span;
      if (L < 4) continue;
      const th = s.th * (1 - tailK * 0.85) * out(clamp(k / 0.16));
      if (th < 0.35) continue;
      if (!vertical) {
        const sy = y + s.u * h * 0.88;
        const xLead = x + shift + dir * (w * 0.12 - s.off * w * 0.25);
        const xTip = xLead - dir * L;
        const xMid = lerp(xLead, xTip, 0.35);
        if (s.fill) {
          // Two-tone cel dry-brush wisp tapering to razor points at BOTH ends (no blunt wall!)
          const p = new Path2D();
          p.moveTo(xLead + dir * th * 1.4, sy);
          p.quadraticCurveTo(xMid, sy - th, xTip, sy - th * 0.08);
          p.quadraticCurveTo(xMid, sy + th * 0.95, xLead + dir * th * 1.4, sy);
          p.closePath();
          g.save();
          g.fillStyle = P.shade; g.fill(p);
          g.save(); g.clip(p); g.translate(0, -th * 0.38); g.fillStyle = P.fill; g.fill(p); g.restore();
          g.strokeStyle = P.ink; g.lineWidth = Math.max(1.1, 1.8 * (1 - tailK * 0.6)); g.stroke(p);
          g.restore();
        } else {
          // Crisp tapered dark ink dry-brush needle
          const p = new Path2D();
          p.moveTo(xLead, sy);
          p.quadraticCurveTo(xMid, sy - th * 0.55, xTip, sy);
          p.quadraticCurveTo(xMid, sy + th * 0.55, xLead, sy);
          p.closePath();
          g.fillStyle = P.ink; g.fill(p);
        }
      } else {
        const sx = x + s.u * w * 0.88;
        const yLead = y + shift + dir * (h * 0.12 - s.off * h * 0.25);
        const yTip = yLead - dir * L;
        const yMid = lerp(yLead, yTip, 0.35);
        if (s.fill) {
          const p = new Path2D();
          p.moveTo(sx, yLead + dir * th * 1.4);
          p.quadraticCurveTo(sx - th, yMid, sx - th * 0.08, yTip);
          p.quadraticCurveTo(sx + th * 0.95, yMid, sx, yLead + dir * th * 1.4);
          p.closePath();
          g.save();
          g.fillStyle = P.shade; g.fill(p);
          g.save(); g.clip(p); g.translate(-th * 0.38, 0); g.fillStyle = P.fill; g.fill(p); g.restore();
          g.strokeStyle = P.ink; g.lineWidth = Math.max(1.1, 1.8 * (1 - tailK * 0.6)); g.stroke(p);
          g.restore();
        } else {
          const p = new Path2D();
          p.moveTo(sx, yLead);
          p.quadraticCurveTo(sx - th * 0.55, yMid, sx, yTip);
          p.quadraticCurveTo(sx + th * 0.55, yMid, sx, yLead);
          p.closePath();
          g.fillStyle = P.ink; g.fill(p);
        }
      }
    }
  }, layer);
}

// 6. SCULPTED SPLASH CROWN: flat two-tone anime water crown + teardrops + pink zig sparks
function splashCrown(x, y, { w = 132, h = 58, life = 0.68 } = {}) {
  w *= tune.fxScale; h *= tune.fxScale;
  const tongues = [
    { u: -0.5, hm: 0.95, lean: -0.55 },
    { u: -0.32, hm: 0.65, lean: -0.25 },
    { u: -0.14, hm: 0.88, lean: -0.1 },
    { u: 0.08, hm: 0.55, lean: 0.08 },
    { u: 0.28, hm: 0.92, lean: 0.24 },
    { u: 0.48, hm: 1.0, lean: 0.52 },
  ];
  add(life, (k) => {
    const rise = back(clamp(k / 0.28)) * (1 - inn(clamp((k - 0.58) / 0.42)));
    if (rise < 0.04) return;
    const hw = w * 0.5 * (0.72 + 0.34 * out(k));
    const p = new Path2D();
    p.moveTo(x - hw * 0.72, y);
    p.quadraticCurveTo(x - hw * 1.02, y - h * 0.35 * rise, x + tongues[0].u * w + tongues[0].lean * h * 0.55 * rise, y - tongues[0].hm * h * rise);
    for (let i = 0; i < tongues.length - 1; i++) {
      const a = tongues[i], b = tongues[i + 1];
      const ax = x + a.u * w + a.lean * h * 0.55 * rise, ay = y - a.hm * h * rise;
      const bx = x + b.u * w + b.lean * h * 0.55 * rise, by = y - b.hm * h * rise;
      const mx = (ax + bx) * 0.5, my = y - h * 0.22 * rise;
      p.quadraticCurveTo(mx, my, bx, by);
    }
    p.quadraticCurveTo(x + hw * 1.02, y - h * 0.35 * rise, x + hw * 0.72, y);
    p.quadraticCurveTo(x, y + 11 * rise, x - hw * 0.72, y);
    p.closePath();
    g.save(); g.lineWidth = 3.2; g.strokeStyle = P.ink; g.stroke(p); g.fillStyle = P.shade; g.fill(p); g.restore();
    g.save(); g.clip(p); g.translate(0, -h * 0.14 * rise); g.fillStyle = P.fill; g.fill(p); g.restore();
    // Crisp splash base oval shadow
    g.beginPath(); g.ellipse(x, y + 4, hw * 0.7, 5.5 * rise, 0, 0, TAU); g.strokeStyle = P.line; g.lineWidth = 1.6; g.stroke();
  });
  // Teardrops arcing outward
  for (let i = 0; i < 9; i++) {
    const u = (i / 8) - 0.5, a = -Math.PI / 2 + u * 2.15 + rnd(-0.14, 0.14);
    const v = rnd(145, 250) * tune.fxScale, r0 = rnd(3.2, 5.6) * tune.fxScale;
    add(life * rnd(0.85, 1.15), (k, t) => {
      const px = x + u * w * 0.75 + Math.cos(a) * v * t, py = y - 16 + Math.sin(a) * v * t + 540 * t * t;
      const r = r0 * (1 - inn(clamp((k - 0.58) / 0.42)));
      if (r < 0.6) return;
      const ang = Math.atan2(Math.sin(a) * v + 1080 * t, Math.cos(a) * v), d = new Path2D();
      g.translate(px, py); g.rotate(ang);
      d.moveTo(-r * 2.5, 0); d.quadraticCurveTo(-r * 0.6, -r * 1.05, r * 0.5, -r * 0.9); d.arc(r * 0.4, 0, r * 0.95, -1.4, 1.4); d.quadraticCurveTo(-r * 0.6, r * 1.05, -r * 2.5, 0);
      shape(d, 1.4, r * 0.45, P.fill, P.ink);
    });
  }
  // Twin hot-pink lightning-zig sparks flanking the crown
  for (const side of [-1, 1]) {
    add(life * 0.7, (k) => {
      const sc = out(clamp(k / 0.25)) * (1 - inn(clamp((k - 0.45) / 0.55)));
      if (sc < 0.08) return;
      g.save(); g.translate(x + side * w * 0.34, y - h * 0.75); g.scale(side * sc, sc);
      g.fillStyle = P.accent; g.beginPath();
      g.moveTo(0, 10); g.lineTo(14, -14); g.lineTo(6, -10); g.lineTo(22, -26); g.lineTo(14, 0); g.lineTo(8, -4); g.closePath();
      g.fill(); g.restore();
    });
  }
}

// 6b. SURROUNDING LIQUID SPLASH BURST: naturally tapered curving anime liquid plumes, fine spray wisps & arcing cel teardrops bursting OUTWARD around a component's perimeter (zero card overlap, zero hard blunt edges!)
function liquidBurst(x, y, { halfW = 128, topH = 46, life = 0.72 } = {}) {
  const sc = tune.fxScale;
  // Helper: draw one organically curved, double-tapered liquid plume along a parabolic arc in world space.
  // Both trailing tail (s=0) and leading tip (s=1) taper smoothly to fine points — zero flat/chopped edges!
  const drawPlume = (ox, oy, ang, bend, L, thick, u0, u1, decay, lw) => {
    const span = u1 - u0;
    if (span < 0.04 || thick * decay < 0.7) return;
    const ca = Math.cos(ang), sa = Math.sin(ang);
    const nx = -sa, ny = ca; // local +y normal
    const N = 20;
    const outer = [], inner = [];
    for (let i = 0; i <= N; i++) {
      const s = i / N;
      const u = lerp(u0, u1, s);
      // Spine point in local coords: advances along +x and curves smoothly along +y via parabolic bend
      const lx = L * u;
      const ly = bend * L * u * u;
      // Spine tangent in local coords: (L, 2 * bend * L * u)
      const tx = 1, ty = 2 * bend * u;
      const tLen = Math.hypot(tx, ty) || 1;
      // Local unit normal perpendicular to spine
      const pnx = -ty / tLen, pny = tx / tLen;
      // World-space spine point & perpendicular vector
      const wx = x + ox + ca * lx + nx * ly;
      const wy = y + oy + sa * lx + ny * ly;
      const wnx = ca * pnx + nx * pny;
      const wny = sa * pnx + ny * pny;
      // Natural teardrop-crest width profile: razor-tapered tail (s=0) → sleek wave crest (s≈0.58) → fine tapered whip tip (s=1)
      const env = Math.pow(s, 1.05) * Math.pow(1 - s, 0.78) * 3.25 * decay;
      const ripple = 1 + 0.08 * Math.sin(s * Math.PI * 3 - 0.5);
      const wOut = thick * env * 1.15 * ripple;
      const wIn  = thick * env * 0.62 * (1 - 0.24 * Math.sin(s * Math.PI));
      const sign = bend >= 0 ? -1 : 1; // proud outer crest sits on the outside of the bend!
      outer.push([wx + wnx * wOut * sign, wy + wny * wOut * sign]);
      inner.push([wx - wnx * wIn  * sign, wy - wny * wIn  * sign]);
    }
    const p = new Path2D();
    p.moveTo(outer[0][0], outer[0][1]);
    for (let i = 1; i < N; i++) {
      const mx = (outer[i][0] + outer[i + 1][0]) * 0.5;
      const my = (outer[i][1] + outer[i + 1][1]) * 0.5;
      p.quadraticCurveTo(outer[i][0], outer[i][1], mx, my);
    }
    p.lineTo(outer[N][0], outer[N][1]);
    for (let i = N - 1; i >= 1; i--) {
      const mx = (inner[i][0] + inner[i - 1][0]) * 0.5;
      const my = (inner[i][1] + inner[i - 1][1]) * 0.5;
      p.quadraticCurveTo(inner[i][0], inner[i][1], mx, my);
    }
    p.closePath();
    shape(p, lw, Math.min(2.8, thick * decay * 0.28), P.fill, P.ink);
  };

  // Sculpted asymmetric tapered liquid plumes & slender spray wisps bursting outward around the flanks & upper corners
  const plumes = [
    // Left flank main sweeping jet (launches left-up, arcs smoothly outward/down like a real water splash)
    { ox: -halfW - 6,  oy: 2,          ang: Math.PI + 0.28, bend: -0.34, len: 74, thick: 11.5, delay: 0.00, dur: 0.48, lw: 1.35 },
    // Left flank lower secondary flick
    { ox: -halfW - 7,  oy: 15,         ang: Math.PI - 0.24, bend: -0.26, len: 50, thick:  7.8, delay: 0.02, dur: 0.44, lw: 1.25 },
    // Left fine hairline spray needle shooting slightly ahead
    { ox: -halfW - 10, oy: -12,        ang: Math.PI + 0.52, bend: -0.22, len: 56, thick:  3.8, delay: 0.01, dur: 0.38, lw: 1.05 },

    // Right flank main sweeping jet (subtle asymmetry so it feels hand-drawn, never mirrored!)
    { ox:  halfW + 6,  oy: 0,          ang: -0.24,          bend:  0.36, len: 78, thick: 12.0, delay: 0.01, dur: 0.49, lw: 1.35 },
    // Right flank lower secondary flick
    { ox:  halfW + 7,  oy: 14,         ang:  0.26,          bend:  0.24, len: 48, thick:  7.6, delay: 0.03, dur: 0.43, lw: 1.25 },
    // Right fine hairline spray needle shooting slightly ahead
    { ox:  halfW + 10, oy: -13,        ang: -0.48,          bend:  0.20, len: 58, thick:  3.9, delay: 0.02, dur: 0.39, lw: 1.05 },

    // Upper-left corner flick (cleanly outside the topbar corner, sleek whipping arc outward-left)
    { ox: -halfW + 6,  oy: -topH - 11, ang: -2.28,          bend: -0.35, len: 54, thick:  5.8, delay: 0.02, dur: 0.42, lw: 1.20 },
    // Upper-right corner flick (cleanly outside the topbar corner, sleek whipping arc outward-right)
    { ox:  halfW - 6,  oy: -topH - 11, ang: -0.84,          bend:  0.37, len: 56, thick:  6.0, delay: 0.02, dur: 0.43, lw: 1.20 },
  ];
  for (const pl of plumes) {
    add(pl.delay + pl.dur, (_, t) => {
      if (t < pl.delay) return;
      const kk = clamp((t - pl.delay) / pl.dur);
      // Head shoots outward quickly while tail detaches and chases it, pinching cleanly to a vanishing whip!
      const u1 = 0.22 + 0.88 * out(clamp(kk / 0.56));
      const u0 = 0.02 + 0.94 * inn(clamp((kk - 0.10) / 0.90));
      const decay = back(clamp(kk / 0.20)) * (1 - inn(clamp((kk - 0.38) / 0.62)));
      drawPlume(pl.ox, pl.oy, pl.ang, pl.bend, pl.len * sc, pl.thick * sc, u0, u1, decay, pl.lw);
    });
  }

  // Arcing two-tone cel teardrop droplets & glossy round beads strictly OUTSIDE the card perimeter (never falling over the topbar!)
  const dropSpecs = [
    { ox: -halfW - 14, oy: -28,        a: -2.48, v: 215, r: 4.5 },
    { ox: -halfW - 12, oy: -42,        a: -2.18, v: 200, r: 3.8 },
    { ox: -halfW - 14, oy: 28,         a:  2.66, v: 205, r: 4.8 },
    { ox: -halfW - 10, oy: 48,         a:  2.38, v: 160, r: 3.6 },
    { ox: -halfW - 2,  oy: -topH - 14, a: -2.30, v: 215, r: 3.8 },
    { ox:  halfW + 14, oy: -28,        a: -0.66, v: 218, r: 4.6 },
    { ox:  halfW + 12, oy: -42,        a: -0.96, v: 200, r: 3.8 },
    { ox:  halfW + 14, oy: 28,         a:  0.48, v: 205, r: 4.8 },
    { ox:  halfW + 10, oy: 48,         a:  0.76, v: 160, r: 3.6 },
    { ox:  halfW + 2,  oy: -topH - 14, a: -0.84, v: 215, r: 3.8 },
  ];
  for (const ds of dropSpecs) {
    const v = ds.v * rnd(0.88, 1.12) * sc, r0 = ds.r * rnd(0.86, 1.14) * sc, a = ds.a + rnd(-0.07, 0.07);
    add(life * rnd(0.84, 1.08), (k, t) => {
      const vx = Math.cos(a) * v;
      const vy = Math.sin(a) * v + 760 * t;
      const px = x + ds.ox + vx * t;
      const py = y + ds.oy + Math.sin(a) * v * t + 380 * t * t;
      const r = r0 * back(clamp(t / 0.08)) * (1 - inn(clamp((k - 0.56) / 0.44)));
      if (r < 0.6) return;
      const ang = Math.atan2(vy, vx);
      // Fast drops stretch into sleek teardrops; slower/late drops contract into glossy Bahi JD beads!
      const spd = Math.hypot(vx, vy);
      const tail = lerp(1.5, 2.8, clamp(spd / 240));
      const d = new Path2D();
      g.translate(px, py); g.rotate(ang);
      d.moveTo(-r * tail, 0);
      d.quadraticCurveTo(-r * 0.55, -r * 1.02, r * 0.45, -r * 0.88);
      d.arc(r * 0.38, 0, r * 0.90, -1.42, 1.42);
      d.quadraticCurveTo(-r * 0.55, r * 1.02, -r * tail, 0);
      shape(d, 1.3, r * 0.48, P.fill, P.ink);
    });
  }
  // Crisp flanking hot-pink accent wedges punctuating the snap impact cleanly
  ticks(x - halfW - 14, y - 4, { dir: Math.PI + 0.14, n: 3, r: 9, len: 13, fan: 0.78, life: 0.28 });
  ticks(x + halfW + 14, y - 4, { dir: -0.14, n: 3, r: 9, len: 13, fan: 0.78, life: 0.28 });
}

// 7. LEVITATING 3D FACETED ROCKS & MINI-CUBES (Dropzone hover & AI Agent Thinking aura)
function pebble(x, y, { size = 7.5, vy = -44, life = 0.85, drift = 10, layer } = {}) {
  size *= tune.fxScale;
  const pick = Math.random();
  const mesh = pick < 0.52 ? MESH_CUBE : (pick < 0.82 ? MESH_FRUSTUM : MESH_PYRAMID);
  const sx = size * rnd(0.84, 1.12), sy = size * rnd(0.82, 1.10), sz = size * rnd(0.82, 1.08);
  const rx0 = oblique(), ry0 = oblique(), rz0 = rnd(-0.55, 0.55);
  const wrx = rnd(-2.2, 2.2), wry = rnd(-2.6, 2.6), wrz = rnd(-1.6, 1.6), vx = rnd(-drift, drift);
  add(life, (k, t) => {
    const qt = tune.onTwos ? Math.floor(t * 14) / 14 : t;
    const sc = back(clamp(t / 0.16)) * (1 - inn(clamp((k - 0.64) / 0.36)));
    if (sc < 0.12) return;
    const px = x + vx * t, py = y + vy * out(k) * life;
    drawPoly3D(px, py, mesh, [sx * sc * 0.86, sy * sc * 0.86, sz * sc * 0.86], [rx0 + wrx * qt, ry0 + wry * qt, rz0 + wrz * qt], Math.max(1.2, Math.min(2.0, size * 0.19 * sc)));
  }, layer);
}

// 8. AFTERIMAGE NUMBER ECHOES (Kinetic Stepper vertical launch trail with crisp flanking vertical motion streaks!)
function afterimageRoll(x, y, fromTxt, toTxt, { dir = -1, dist = 94, life = 0.46, font = '900 34px -apple-system, "Segoe UI", system-ui, sans-serif' } = {}) {
  dist *= tune.fxScale;
  add(life, (k) => {
    const p = out(clamp(k / 0.38)), fade = 1 - inn(clamp((k - 0.56) / 0.44));
    if (fade < 0.06) return;
    // Sleek full-height thin vertical anime motion lines cleanly flanking left & right of the rising number stack (matching concept-f!)
    const lineH = dist * (0.95 * p) * fade;
    if (lineH > 12) {
      g.strokeStyle = P.ink; g.lineCap = 'round';
      for (const [ox, u0, u1, lw] of [[-29, 0.08, 0.96, 1.8], [-35, 0.24, 0.84, 1.15], [29, 0.06, 0.94, 1.8], [35, 0.22, 0.80, 1.15]]) {
        g.lineWidth = lw * fade;
        g.beginPath();
        g.moveTo(x + ox, y + dir * dist * u0 * p);
        g.lineTo(x + ox, y + dir * dist * u1 * p);
        g.stroke();
      }
    }
    g.font = font; g.textAlign = 'center'; g.textBaseline = 'middle';
    // 5 stepped flat-lavender ghosts rising smoothly with subtle scale progression (matching concept-f!)
    const steps = [
      { u: 0.14, col: '#eceaff', sc: 0.84 },
      { u: 0.34, col: '#dcd8ff', sc: 0.89 },
      { u: 0.54, col: '#c7c2ff', sc: 0.94 },
      { u: 0.74, col: '#ada8fb', sc: 0.99 },
      { u: 0.92, col: '#9590f5', sc: 1.03 },
    ];
    for (const s of steps) {
      if (p < s.u * 0.38) continue;
      const py = y + dir * dist * (s.u * p);
      const sc = s.sc * fade;
      g.save(); g.translate(x, py); g.scale(sc, sc * (1 + (1 - p) * 0.14));
      g.fillStyle = s.col; g.fillText(fromTxt, 0, 0);
      g.restore();
    }
    // Bold crisp landing number always cleanly ABOVE all ghosts at the peak!
    const topY = y + dir * dist * (1.20 * p + 0.14);
    const topSc = back(clamp(k / 0.22)) * (1 - inn(clamp((k - 0.66) / 0.34)));
    if (topSc > 0.1) {
      g.save(); g.translate(x, topY); g.scale(topSc * 1.06, topSc * 1.06);
      g.lineWidth = 5.0; g.strokeStyle = P.fill; g.strokeText(toTxt, 0, 0);
      g.fillStyle = P.ink; g.fillText(toTxt, 0, 0);
      g.restore();
    }
  });
}

// 9. IMPACT FLASH STARBURST (Copy Pill 2-frame B&W inversion starburst + diagonal manga slash rays)
function impactFlash(x, y, { r = 92, life = 0.34, layer } = {}) {
  r *= tune.fxScale;
  const pts = Array.from({ length: 24 }, (_, i) => ({
    a: (i / 24) * TAU + (i % 2 ? 0 : rnd(-0.06, 0.06)),
    m: i % 2 ? rnd(0.32, 0.46) : rnd(0.82, 1.24),
  }));
  // Bold diagonal anime speed slashes cutting cleanly across NE-SW
  const slashes = [
    { a: -0.78, off: -16, len: 1.55, w: 4.5 },
    { a: -0.78, off:   0, len: 1.75, w: 6.2 },
    { a: -0.78, off:  14, len: 1.38, w: 3.4 },
    { a: -0.78 + Math.PI, off: -12, len: 1.48, w: 4.2 },
    { a: -0.78 + Math.PI, off:   6, len: 1.65, w: 5.5 },
    { a: -0.78 + Math.PI, off:  18, len: 1.25, w: 2.8 },
  ];
  add(life, (k) => {
    const enter = back(clamp(k / 0.24));
    const exit = inn(clamp((k - 0.38) / 0.62));
    const R = r * enter * (1 - exit * 0.92);
    if (R < 4) return;
    // Hot-pink jagged anime starburst
    const p = new Path2D();
    pts.forEach((q, i) => {
      const rr = R * (i % 2 ? q.m * (1 + exit * 0.85) : q.m);
      p[i ? 'lineTo' : 'moveTo'](x + Math.cos(q.a) * rr * 1.15, y + Math.sin(q.a) * rr * 0.86);
    });
    p.closePath();
    g.fillStyle = P.accent; g.fill(p);
    // Razor tapered dark-navy diagonal slash needles
    for (const s of slashes) {
      const ca = Math.cos(s.a), sa = Math.sin(s.a), nx = -sa, ny = ca;
      const r0 = R * (0.28 + 0.85 * exit), r1 = R * s.len * (0.65 + 0.45 * out(k));
      if (r1 - r0 < 6) continue;
      const w = s.w * (1 - exit * 0.85);
      const bx = x + nx * s.off, by = y + ny * s.off;
      const rMid = lerp(r0, r1, 0.35);
      g.beginPath();
      g.moveTo(bx + ca * r0, by + sa * r0);
      g.lineTo(bx + ca * rMid + nx * w * 0.5, by + sa * rMid + ny * w * 0.5);
      g.lineTo(bx + ca * r1, by + sa * r1);
      g.lineTo(bx + ca * rMid - nx * w * 0.5, by + sa * rMid - ny * w * 0.5);
      g.closePath();
      g.fillStyle = P.ink; g.fill();
    }
  }, layer);
}

// 10. SHUNPO AFTERIMAGE DASH (Segmented Bar bold shark-fin hot-pink speed wedges + layered razor horizontal navy speed needles!)
function afterimageDash(x0, x1, y, { w = 68, h = 34, r = 17, steps = 0, life = 0.32, layer } = {}) {
  const dir = x1 >= x0 ? 1 : -1;
  const cols = ['#eceaff', '#cfcaff', '#a39ef8'];
  add(life, (k) => {
    const head = out(clamp(k / 0.34)), tail = inn(clamp((k - 0.14) / 0.86));
    if (head - tail < 0.03) return;
    const shrink = 1 - inn(clamp((k - 0.44) / 0.56));
    for (let i = 0; i < steps; i++) {
      const u = (i + 0.35) / (steps + 0.35);
      if (head < u * 0.6 || tail > u + 0.18) continue;
      const cx = lerp(x0, x1, u);
      const cw = w * (1 + 0.28 * (1 - tail)) * shrink;
      const ch = h * (0.78 + 0.18 * (i / steps)) * shrink;
      if (cw < 4 || ch < 3) continue;
      const rr = Math.min(r * shrink, ch / 2, cw / 2);
      g.beginPath(); g.roundRect(cx - cw / 2, y - ch / 2, cw, ch, rr);
      g.fillStyle = cols[Math.min(cols.length - 1, i)]; g.fill();
    }
    const span = Math.max(120, Math.abs(x1 - x0) + 74);
    const mid = (x0 + x1) * 0.5;
    const xStart = mid - dir * (span * 0.56), xEnd = mid + dir * (span * 0.56);
    const xA = lerp(xStart, xEnd, tail), xB = lerp(xStart, xEnd, head);
    if (Math.abs(xB - xA) < 10) return;
    for (const side of [-1, 1]) {
      // Twin stacked razor-tapered navy speed lines slicing wide past the bar!
      for (const [dy, thM, leadOff] of [[h * 0.5 + 9, 2.8, 12], [h * 0.5 + 15, 1.9, -8]]) {
        const ly = y + side * dy;
        const th = thM * (1 - tail * 0.82);
        const lx0 = xA - dir * 10, lx1 = xB + dir * leadOff;
        const lMid = lerp(lx0, lx1, 0.72);
        g.beginPath();
        g.moveTo(lx0, ly); g.lineTo(lMid, ly - th * 0.5); g.lineTo(lx1, ly); g.lineTo(lMid, ly + th * 0.5);
        g.closePath(); g.fillStyle = P.ink; g.fill();
      }
      // Twin bold shark-fin hot-pink speed wedges flanking outside (matching concept-i Frame 3!)
      const py = y + side * (h * 0.5 + 22);
      const finH = 11.5 * tune.fxScale * (1 - tail * 0.78);
      for (const [u0, u1] of [[0.06, 0.56], [0.46, 0.96]]) {
        const fx0 = lerp(xA, xB, u0), fx1 = lerp(xA, xB, u1);
        if (Math.abs(fx1 - fx0) < 8) continue;
        g.beginPath();
        g.moveTo(fx0, py + side * 1.5);
        g.lineTo(fx0 + dir * 4, py + side * finH);
        g.lineTo(fx1 + dir * 16, py);
        g.closePath();
        g.fillStyle = P.accent; g.fill();
      }
    }
  }, layer);
}

// 10b. CAPE-WHIP SPIRAL WIND VORTEX + FLOOR CLOUD (Accordion Beat 3: sculpted diagonal wind-stem feeding billowing floor cloud + ukiyo-e spiral horn curling cleanly OUTWARD & UP!)
function capeVortex(x, y, { dir = 1, scale = 1, life = 0.30, layer } = {}) {
  const sc = scale * tune.fxScale;
  const lobes = [
    { ox: 0.0, oy: 0.0, r: 0.96 },
    { ox: 0.56, oy: -0.34, r: 0.76 },
    { ox: 0.62, oy:  0.34, r: 0.66 },
    { ox: -0.48, oy:  0.22, r: 0.68 },
    { ox: -0.34, oy: -0.44, r: 0.58 },
  ];
  add(life, (k, t) => {
    const enter = out(clamp(k / 0.22));
    const exit = inn(clamp((k - 0.54) / 0.46));
    const s = back(clamp(t / 0.06)) * (1 - exit);
    if (s < 0.08) return;
    // Floor cloud billows cleanly OUTWARD-DOWNWARD outside the cape corners
    const cx0 = x + dir * (46 + 26 * enter) * sc;
    const cy0 = y + (40 + 20 * enter) * sc;

    // 1. Diagonal sweeping two-tone cel wind-stem connecting cape lower corner straight into the billowing floor cloud!
    const stemS = (1 - exit * 0.9) * out(clamp(k / 0.18));
    if (stemS > 0.1) {
      const sx0 = x - dir * 18 * sc, sy0 = y - 10 * sc;
      const sx1 = cx0 - dir * 8 * sc, sy1 = cy0 - 6 * sc;
      const mx = lerp(sx0, sx1, 0.48) - dir * 4 * sc, my = lerp(sy0, sy1, 0.52) + 8 * sc;
      const sp = new Path2D();
      sp.moveTo(sx0, sy0);
      sp.quadraticCurveTo(mx - dir * 5 * sc, my - 7 * sc, sx1 + dir * 5 * sc, sy1 - 9 * sc);
      sp.lineTo(sx1 - dir * 9 * sc, sy1 + 9 * sc);
      sp.quadraticCurveTo(mx + dir * 9 * sc, my + 7 * sc, sx0 - dir * 2 * sc, sy0 + 4 * sc);
      sp.closePath();
      shape(sp, 1.4, 2.8, P.fill, P.ink);
    }

    // 2. Sculpted ukiyo-e anime wind spiral horn sweeping OUTWARD past the cape flank & curling UPWARD into a bold volute!
    const head = out(clamp(k / 0.26)), tail = inn(clamp((k - 0.34) / 0.66));
    if (head - tail > 0.04) {
      const N = 26, outer = [];
      for (let i = 0; i <= N; i++) {
        const f = i / N;
        const u = lerp(tail, head, f);
        let px, py;
        if (u < 0.46) {
          const q = u / 0.46;
          px = x + dir * (-8 + 56 * q) * sc;
          py = y + (-8 + 20 * Math.pow(q, 1.05)) * sc;
        } else {
          const q = (u - 0.46) / 0.54;
          const a = (Math.PI * 0.5) - q * Math.PI * 1.62;
          const rad = lerp(26, 8, q) * sc;
          const scx = x + dir * 50 * sc, scy = y - 14 * sc;
          px = scx + dir * Math.cos(a) * rad;
          py = scy + Math.sin(a) * rad;
        }
        const env = Math.pow(f, 0.65) * Math.pow(1 - f, 0.60) * 3.1 * (1 - exit * 0.85);
        outer.push([px, py, 13.0 * sc * env]);
      }
      const top = [], bot = [];
      for (let i = 0; i < outer.length; i++) {
        const p = outer[i], prev = outer[Math.max(0, i - 1)], next = outer[Math.min(outer.length - 1, i + 1)];
        const dx = next[0] - prev[0], dy = next[1] - prev[1], l = Math.hypot(dx, dy) || 1;
        const nx = -dy / l, ny = dx / l, hw = p[2];
        top.push([p[0] + nx * hw, p[1] + ny * hw]);
        bot.push([p[0] - nx * hw, p[1] - ny * hw]);
      }
      const sp = new Path2D();
      sp.moveTo(top[0][0], top[0][1]);
      for (let i = 1; i < top.length; i++) sp.lineTo(top[i][0], top[i][1]);
      for (let i = bot.length - 1; i >= 0; i--) sp.lineTo(bot[i][0], bot[i][1]);
      sp.closePath();
      shape(sp, 1.5, 3.2, P.fill, P.ink);
    }

    // 3. Sculpted billowing Yoshinari floor cloud erupting at the tip of the wind-stem!
    const baseR = 26 * sc * (0.54 + 0.54 * enter) * (1 - exit * 0.85);
    const cu = new Path2D();
    const pts = [];
    for (const lb of lobes) {
      const lx = cx0 + dir * lb.ox * baseR * 0.78;
      const ly = cy0 + lb.oy * baseR * 0.78;
      const rr = baseR * lb.r * (1 + 0.05 * Math.sin(t * 8 + lb.ox * 4));
      pts.push([lx, ly, rr]);
      cu.moveTo(lx + rr, ly); cu.arc(lx, ly, rr, 0, TAU);
    }
    g.save(); g.lineWidth = 4.2 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(cu); g.restore();
    g.save(); g.clip(cu);
    g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
    g.save(); g.translate(-dir * baseR * 0.18, -baseR * 0.30); g.fillStyle = P.fill; g.fill(cu); g.restore();
    g.strokeStyle = P.line; g.lineWidth = 1.3; g.beginPath();
    for (let i = 0; i < 4; i++) {
      const [lx, ly, rr] = pts[i];
      if (rr > 5) { g.moveTo(lx + Math.cos(-2.4) * rr * 0.75, ly + Math.sin(-2.4) * rr * 0.75); g.arc(lx, ly, rr * 0.75, -2.4, -0.45); }
    }
    g.stroke();
    g.restore();
  }, layer);
}

// 10c. HORIZONTAL WIND SPEAR GUST (Accordion Beat 2 seam crack: long razor-tapered cel wind blade!)
function windSpear(x, y, { dir = 1, len = 112, thick = 7.5, life = 0.28, layer } = {}) {
  len *= tune.fxScale; thick *= tune.fxScale;
  add(life, (k) => {
    const head = out(clamp(k / 0.34)), tail = inn(clamp((k - 0.16) / 0.84));
    if (head - tail < 0.03) return;
    const x0 = x + dir * len * tail * 0.65, x1 = x + dir * len * (0.28 + 0.82 * head);
    const xm = lerp(x0, x1, 0.38), th = thick * (1 - tail * 0.85);
    const p = new Path2D();
    p.moveTo(x0, y);
    p.quadraticCurveTo(xm, y - th, x1, y);
    p.quadraticCurveTo(xm, y + th * 0.85, x0, y);
    p.closePath();
    shape(p, 1.25, 2.2, P.fill, P.ink);
    // Flanking thinner speed needle just below
    const ly = y + 9 * tune.fxScale, l0 = x0 + dir * 10, l1 = x1 - dir * 12;
    if (Math.abs(l1 - l0) > 8) {
      g.beginPath();
      g.moveTo(l0, ly); g.lineTo(lerp(l0, l1, 0.5), ly - 1.4 * (1 - tail)); g.lineTo(l1, ly); g.lineTo(lerp(l0, l1, 0.5), ly + 1.4 * (1 - tail));
      g.closePath(); g.fillStyle = P.ink; g.fill();
    }
  }, layer);
}

// 10d. SKID-BRAKE CURLING ANIME DUST WAVE (Segmented Bar Beat 4: sculpted billowing brake dust with iconic spiral curl behind heel!)
function brakeDust(x, y, { dir = 1, scale = 1, life = 0.52, layer } = {}) {
  const sc = scale * tune.fxScale;
  // dir = travel direction (+1 moving right, so dust billows BEHIND to the left & curls up!)
  const backDir = -dir;
  const lobes = [
    { ox: 0.00, oy: 0.00, r: 0.95 },
    { ox: 0.68, oy: 0.16, r: 0.78 },
    { ox: 1.22, oy: 0.24, r: 0.56 },
    { ox: 0.42, oy: -0.52, r: 0.72 },
    { ox: 0.94, oy: -0.34, r: 0.58 },
    { ox: -0.45, oy: 0.20, r: 0.62 },
  ];
  add(life, (k, t) => {
    const enter = out(clamp(k / 0.18));
    const exit = inn(clamp((k - 0.54) / 0.46));
    const s = back(clamp(t / 0.05)) * (1 - exit);
    if (s < 0.08) return;
    const baseR = 21 * sc * (0.62 + 0.46 * enter) * (1 - exit * 0.85);
    const bx = x + backDir * (18 + 18 * enter) * sc;
    const by = y + 3 * sc;
    const u = new Path2D();
    for (const lb of lobes) {
      const cx = bx + backDir * lb.ox * baseR * 0.92;
      const cy = by + lb.oy * baseR * 0.82 - enter * 4 * sc;
      const rr = baseR * lb.r * (1 + 0.05 * Math.sin(t * 8 + lb.ox * 5));
      u.moveTo(cx + rr, cy); u.arc(cx, cy, rr, 0, TAU);
    }
    g.save(); g.lineWidth = 3.8 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(u); g.restore();
    g.save(); g.clip(u);
    g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
    g.save(); g.translate(dir * baseR * 0.18, -baseR * 0.36); g.fillStyle = P.fill; g.fill(u); g.restore();
    // Iconic anime interior spiral curl on the trailing lobe!
    const sx = bx + backDir * baseR * 0.98, sy = by + baseR * 0.04;
    g.strokeStyle = P.ink; g.lineWidth = 1.85; g.beginPath();
    for (let i = 0; i <= 18; i++) {
      const a = (i / 18) * Math.PI * 2.15;
      const rr = baseR * (0.38 - 0.30 * (i / 18));
      const px = sx + backDir * Math.cos(a) * rr, py = sy + Math.sin(a) * rr;
      g[i ? 'lineTo' : 'moveTo'](px, py);
    }
    g.stroke();
    g.restore();
    // Crisp skid-brake ground friction lines shooting back along the baseline
    for (const dy of [-2, 4]) {
      const lx0 = x + dir * 10 * sc, lx1 = x + backDir * (44 + 28 * enter) * sc;
      g.strokeStyle = P.ink; g.lineWidth = 2.1 * (1 - exit * 0.85);
      g.beginPath(); g.moveTo(lx0, y + (11 + dy) * sc); g.lineTo(lx1, y + (11 + dy) * sc); g.stroke();
    }
  }, layer);
}

// 10e. IGNITION CROSS-FLARE (AI Prompt Composer Beat 3: blazing 8-point hot-pink anime cross-flare + converging navy tension needles!)
function ignitionFlare(x, y, { r = 74, life = 0.22, layer } = {}) {
  r *= tune.fxScale;
  const needles = Array.from({ length: 14 }, (_, i) => ({
    a: (i / 14) * TAU + rnd(-0.08, 0.08),
    r0: r * rnd(0.54, 0.72),
    r1: r * rnd(0.95, 1.32),
    w: rnd(1.8, 3.0),
  }));
  add(life, (k, t) => {
    const enter = back(clamp(k / 0.34));
    const exit = inn(clamp((k - 0.56) / 0.44));
    const s = enter * (1 - exit * 0.9);
    if (s < 0.08) return;
    // 1. Converging radial navy tension speed needles
    for (const nd of needles) {
      const ca = Math.cos(nd.a), sa = Math.sin(nd.a), nx = -sa, ny = ca;
      const d0 = nd.r0 * (1.1 - 0.25 * out(k)), d1 = nd.r1 * (1.08 - 0.22 * out(k));
      const w = nd.w * (1 - exit * 0.8);
      g.beginPath();
      g.moveTo(x + ca * d0, y + sa * d0);
      g.lineTo(x + ca * lerp(d0, d1, 0.5) + nx * w * 0.45, y + sa * lerp(d0, d1, 0.5) + ny * w * 0.45);
      g.lineTo(x + ca * d1, y + sa * d1);
      g.lineTo(x + ca * lerp(d0, d1, 0.5) - nx * w * 0.45, y + sa * lerp(d0, d1, 0.5) - ny * w * 0.45);
      g.closePath();
      g.fillStyle = P.ink; g.fill();
    }
    // 2. Massive razor-sharp 8-point hot-pink anime cross-flare star!
    const drawStar = (R, innerR, rotOff, col) => {
      const p = new Path2D();
      for (let i = 0; i < 16; i++) {
        const a = rotOff + (i / 16) * TAU;
        const rr = i % 2 ? innerR : (i % 4 === 0 ? R : R * 0.84);
        p[i ? 'lineTo' : 'moveTo'](x + Math.cos(a) * rr, y + Math.sin(a) * rr);
      }
      p.closePath();
      g.fillStyle = col; g.fill(p);
    };
    drawStar(r * s, r * 0.16 * s, 0, P.accent);
    drawStar(r * 0.42 * s, r * 0.10 * s, 0, P.fill);
  }, layer);
}

// 11. VERTICAL ROCKET BEAM JET (AI Prompt Composer Beat 4: 3D launch collar + huge Yoshinari base clouds + tapered cel beam + wide shock ring + blazing pink nose flames + ↑ orb!)
function beamJet(x, y, { height = 148, width = 34, life = 0.46, drawOrb = true, layer } = {}) {
  height *= tune.fxScale; width *= tune.fxScale;
  const baseLobes = [
    { ox: 0.42, oy:  0.08, r: 0.78 },
    { ox: 0.88, oy: -0.10, r: 0.96 },
    { ox: 1.32, oy:  0.04, r: 0.74 },
    { ox: 1.12, oy: -0.44, r: 0.64 },
    { ox: 0.68, oy: -0.42, r: 0.58 },
  ];
  add(life, (k, t) => {
    const shoot = out(clamp(k / 0.28));
    const exit = inn(clamp((k - 0.36) / 0.64));
    const H = height * (0.30 + 0.78 * shoot);
    const W = width * back(clamp(t / 0.08)) * (1 - exit * 0.95);
    if (W < 1.4) return;
    const yBase = y + 8, yTop = y - H;

    // 1. Massive symmetrical Yoshinari billowing base clouds erupting wide left & right around the launch pad!
    const cloudR = 23 * tune.fxScale * (0.50 + 0.56 * shoot) * (1 - exit * 0.85);
    for (const side of [-1, 1]) {
      const cu = new Path2D();
      const pts = [];
      for (const lb of baseLobes) {
        const cx = x + side * (W * 0.42 + lb.ox * 52 * tune.fxScale * (0.55 + 0.52 * shoot));
        const cy = yBase + lb.oy * 38 * tune.fxScale * (0.45 + 0.62 * shoot);
        const rr = cloudR * lb.r * (1 + 0.05 * Math.sin(t * 7 + lb.ox * 5));
        pts.push([cx, cy, rr]);
        cu.moveTo(cx + rr, cy); cu.arc(cx, cy, rr, 0, TAU);
      }
      g.save(); g.lineWidth = 4.0 * (1 - exit * 0.5); g.strokeStyle = P.ink; g.stroke(cu); g.restore();
      g.save(); g.clip(cu);
      g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
      g.save(); g.translate(-side * cloudR * 0.16, -cloudR * 0.28); g.fillStyle = P.fill; g.fill(cu); g.restore();
      g.strokeStyle = P.line; g.lineWidth = 1.3; g.beginPath();
      for (let i = 0; i < 4; i++) {
        const [cx, cy, rr] = pts[i];
        if (rr > 5) { g.moveTo(cx + Math.cos(-2.4) * rr * 0.75, cy + Math.sin(-2.4) * rr * 0.75); g.arc(cx, cy, rr * 0.75, -2.4, -0.45); }
      }
      g.stroke();
      g.restore();
    }

    // 2. 3D oval launch pad pedestal collar anchored at the socket
    const pedW = W * 0.96, pedH = 11 * tune.fxScale * (1 - exit * 0.85);
    g.save();
    g.beginPath(); g.ellipse(x, yBase + 4, pedW, pedH, 0, 0, TAU);
    g.fillStyle = P.shadeDeep; g.fill(); g.strokeStyle = P.ink; g.lineWidth = 2.6 * (1 - exit * 0.5); g.stroke();
    g.beginPath(); g.ellipse(x, yBase - 2, pedW * 0.92, pedH * 0.82, 0, 0, TAU);
    g.fillStyle = P.shade; g.fill(); g.strokeStyle = P.ink; g.lineWidth = 2.2 * (1 - exit * 0.5); g.stroke();
    g.restore();

    // 3. Back half of wide 3D horizontal elliptical shockwave ring behind the beam
    const ringY = lerp(yBase, yTop, 0.52);
    const rRx = 78 * tune.fxScale * (0.42 + 0.68 * shoot);
    const rRy = 18 * tune.fxScale * (0.42 + 0.68 * shoot);
    const rLw = 6.5 * tune.fxScale * (1 - exit * 0.9);
    if (rLw > 0.5) {
      g.save();
      g.beginPath(); g.ellipse(x, ringY, rRx, rRy, 0, Math.PI, TAU);
      g.strokeStyle = P.ink; g.lineWidth = rLw + 3.2; g.stroke();
      g.strokeStyle = P.shade; g.lineWidth = rLw; g.stroke();
      g.restore();
    }

    // 4. Tapered cel beam column (crisp navy outline + flat lavender sheath + pure white core + inner vertical rush streaks!)
    const p = new Path2D();
    p.moveTo(x - W * 0.78, yBase - 2);
    p.lineTo(x - W * 0.30, yTop);
    p.lineTo(x + W * 0.30, yTop);
    p.lineTo(x + W * 0.78, yBase - 2);
    p.quadraticCurveTo(x, yBase + pedH * 0.55, x - W * 0.78, yBase - 2);
    p.closePath();
    g.save();
    g.lineWidth = 3.4 * (1 - exit * 0.5); g.strokeStyle = P.ink; g.stroke(p);
    g.fillStyle = P.shade; g.fill(p);
    g.save(); g.clip(p);
    const core = new Path2D();
    core.moveTo(x - W * 0.46, yBase + 4);
    core.lineTo(x - W * 0.16, yTop); core.lineTo(x + W * 0.16, yTop);
    core.lineTo(x + W * 0.46, yBase + 4); core.closePath();
    g.fillStyle = P.fill; g.fill(core);
    // Subtle anime vertical energy rush lines inside the beam
    g.strokeStyle = P.line; g.lineWidth = 1.3;
    g.beginPath();
    g.moveTo(x - W * 0.22, yBase - 6); g.lineTo(x - W * 0.08, yTop + 18);
    g.moveTo(x + W * 0.24, yBase - 12); g.lineTo(x + W * 0.10, yTop + 26);
    g.stroke();
    g.restore();

    // 5. Front half of wide 3D horizontal shockwave ring wrapping cleanly IN FRONT of the beam!
    if (rLw > 0.5) {
      g.beginPath(); g.ellipse(x, ringY, rRx, rRy, 0, 0, Math.PI);
      g.strokeStyle = P.ink; g.lineWidth = rLw + 3.2; g.stroke();
      g.strokeStyle = P.fill; g.lineWidth = rLw; g.stroke();
    }

    // 6. Fierce multi-spike blazing hot-pink & white rocket nose flames right under the launching ↑ orb!
    if (exit < 0.74) {
      const fSc = (1 - exit / 0.74) * back(clamp(t / 0.07));
      const fy = yTop + 4;
      const fl = new Path2D();
      fl.moveTo(x - W * 0.96 * fSc, fy + 22 * fSc);
      fl.lineTo(x - W * 0.48 * fSc, fy - 4 * fSc);
      fl.lineTo(x - W * 0.34 * fSc, fy + 32 * fSc);
      fl.lineTo(x - W * 0.14 * fSc, fy + 4 * fSc);
      fl.lineTo(x, fy + 42 * fSc);
      fl.lineTo(x + W * 0.14 * fSc, fy + 4 * fSc);
      fl.lineTo(x + W * 0.34 * fSc, fy + 32 * fSc);
      fl.lineTo(x + W * 0.48 * fSc, fy - 4 * fSc);
      fl.lineTo(x + W * 0.96 * fSc, fy + 22 * fSc);
      fl.lineTo(x + W * 0.54 * fSc, fy - 14 * fSc);
      fl.lineTo(x - W * 0.54 * fSc, fy - 14 * fSc);
      fl.closePath();
      g.fillStyle = P.accent; g.fill(fl);
      // White hot inner chevron core
      const fc = new Path2D();
      fc.moveTo(x - W * 0.36 * fSc, fy + 10 * fSc);
      fc.lineTo(x, fy + 24 * fSc);
      fc.lineTo(x + W * 0.36 * fSc, fy + 10 * fSc);
      fc.lineTo(x, fy - 8 * fSc);
      fc.closePath();
      g.fillStyle = P.fill; g.fill(fc);
    }

    // 7. Crisp dark-navy ↑ rocket button orb riding proudly RIGHT ON TOP of the flames!
    if (drawOrb && exit < 0.80) {
      const orbR = 19 * tune.fxScale * (1 - inn(clamp((k - 0.56) / 0.44)));
      if (orbR > 3) {
        const oy = yTop - orbR * 0.82;
        g.beginPath(); g.arc(x, oy, orbR, 0, TAU);
        g.fillStyle = P.ink; g.fill();
        g.strokeStyle = P.fill; g.lineWidth = 2.8; g.stroke();
        const ar = orbR * 0.46;
        g.beginPath();
        g.moveTo(x, oy + ar); g.lineTo(x, oy - ar);
        g.moveTo(x - ar * 0.85, oy - ar * 0.15); g.lineTo(x, oy - ar); g.lineTo(x + ar * 0.85, oy - ar * 0.15);
        g.strokeStyle = P.fill; g.lineWidth = Math.max(2.2, orbR * 0.16); g.lineCap = 'round'; g.lineJoin = 'round'; g.stroke();
      }
    }
    g.restore();
  }, layer);
}

// 11b. CURLING SMOKE RING WISP (AI Prompt Composer Beat 5: graceful S-tail rising smoothly into a wavy cel smoke ring!)
function smokeRingWisp(x, y, { r = 28, life = 0.96, layer } = {}) {
  r *= tune.fxScale;
  const ph = rnd(TAU);
  add(life, (k, t) => {
    const enter = out(clamp(k / 0.32));
    const exit = inn(clamp((k - 0.58) / 0.42));
    const s = back(clamp(t / 0.18)) * (1 - exit);
    if (s < 0.06) return;
    const rx = x - 14 * enter * tune.fxScale, ry = y - (24 + 34 * enter) * tune.fxScale;
    // 1. Delicate S-curved lavender+white rising smoke wisp connecting socket to the ring
    const tailAlive = 1 - inn(clamp((k - 0.24) / 0.56));
    if (tailAlive > 0.08) {
      const tp = new Path2D();
      const y0 = y - 6 * (1 - tailAlive), y1 = ry + r * 0.36;
      const w0 = 2.0 * tailAlive, w1 = 9.5 * tailAlive * s;
      tp.moveTo(x + 6, y0);
      tp.bezierCurveTo(x + 22, lerp(y0, y1, 0.35), rx - 22, lerp(y0, y1, 0.68), rx + w1, y1);
      tp.lineTo(rx - w1 * 0.6, y1);
      tp.bezierCurveTo(rx - 30, lerp(y0, y1, 0.68), x + 12, lerp(y0, y1, 0.35), x + 6 - w0, y0);
      tp.closePath();
      shape(tp, 1.15, 2.2, P.fill, P.line);
    }
    // 2. Wavy two-tone cel smoke ring halo floating at top
    const hole = 0.44 + 0.18 * k, p = new Path2D();
    for (const [m, bump] of [[1, 0.11], [hole, 0.06]]) {
      for (let i = 0; i <= 48; i++) {
        const a = (i / 48) * TAU;
        const rr = r * s * m * (1 + bump * Math.sin(a * 6 + ph + t * 2));
        const ex = Math.cos(a) * rr * 1.15, ey = Math.sin(a) * rr * 0.48;
        p[i ? 'lineTo' : 'moveTo'](rx + ex, ry + ey);
      }
    }
    g.save(); g.lineWidth = 2.8; g.strokeStyle = P.line; g.stroke(p); g.restore();
    g.save(); g.clip(p, 'evenodd');
    g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
    g.translate(-r * 0.08, -r * 0.22); g.fillStyle = P.fill; g.fill(p, 'evenodd');
    g.restore();
  }, layer);
}

// 12. TOWERING YOSHINARI GROUND-SLAM SMOKE CRATER (Modal Dialog Beat 3: massive symmetrical billowing smoke plumes curling UP past the top corners + jagged hot-pink bolts!)
function groundSlamSmoke(x, y, { halfW = 128, height = 112, life = 0.66, bolts = true, layer } = {}) {
  halfW *= tune.fxScale; height *= tune.fxScale;
  for (const side of [-1, 1]) {
    // 8 asymmetric Yoshinari lobes rolling wide along the floor AND towering high up past the squashed card corners!
    const lobes = [
      { ox: 0.36, oy:  0.02, r: 0.72 },
      { ox: 0.74, oy: -0.06, r: 0.92 },
      { ox: 1.14, oy: -0.02, r: 0.78 },
      { ox: 1.34, oy: -0.26, r: 0.68 },
      { ox: 1.06, oy: -0.52, r: 1.04 },
      { ox: 0.86, oy: -0.92, r: 0.96 },
      { ox: 0.56, oy: -1.10, r: 0.76 },
      { ox: 0.34, oy: -0.82, r: 0.58 },
    ];
    add(life, (k, t) => {
      const roll = out(clamp(k / 0.24));
      const exit = inn(clamp((k - 0.56) / 0.44));
      const s = back(clamp(t / 0.07)) * (1 - exit);
      if (s < 0.08) return;
      const baseR = 35 * tune.fxScale * (0.58 + 0.54 * roll) * (1 - exit * 0.85);
      const u = new Path2D();
      const pts = [];
      for (const lb of lobes) {
        const cx = x + side * (halfW * 0.24 + lb.ox * halfW * (0.48 + 0.52 * roll));
        const cy = y + lb.oy * height * (0.42 + 0.74 * roll) - exit * 12;
        const rr = baseR * lb.r * (1 + 0.05 * Math.sin(t * 7 + lb.ox * 5));
        pts.push([cx, cy, rr]);
        u.moveTo(cx + rr, cy); u.arc(cx, cy, rr, 0, TAU);
      }
      g.save(); g.lineWidth = 4.4 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(u); g.restore();
      g.save(); g.clip(u);
      g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
      g.save(); g.translate(-side * baseR * 0.22, -baseR * 0.34); g.fillStyle = P.fill; g.fill(u); g.restore();
      g.strokeStyle = P.line; g.lineWidth = 1.45; g.beginPath();
      for (let i = 0; i < 6; i++) {
        const [cx, cy, rr] = pts[i];
        if (rr > 7) { g.moveTo(cx + Math.cos(-2.45) * rr * 0.76, cy + Math.sin(-2.45) * rr * 0.76); g.arc(cx, cy, rr * 0.76, -2.45, -0.4); }
      }
      g.stroke();
      g.restore();

      // Jagged hot-pink crater impact bolts shooting diagonally above & below the smoke (matching concept-l Frame 3!)
      if (bolts && exit < 0.55) {
        const bSc = (1 - exit / 0.55) * back(clamp(t / 0.08));
        // Upper diagonal lightning zig stabbing proudly into the open crater gap above the squashed top lip!
        g.save(); g.translate(x + side * halfW * 0.22, y - height * 0.44); g.scale(side * bSc, bSc);
        g.fillStyle = P.accent; g.beginPath();
        g.moveTo(-4, 6); g.lineTo(14, -36); g.lineTo(2, -30); g.lineTo(26, -86); g.lineTo(0, -18); g.lineTo(12, -22); g.closePath();
        g.fill(); g.restore();
        // Lower outward floor impact spike
        g.save(); g.translate(x + side * halfW * 0.34, y + 8); g.scale(side * bSc, bSc);
        g.fillStyle = P.accent; g.beginPath();
        g.moveTo(0, 0); g.lineTo(48, 22); g.lineTo(26, 6); g.lineTo(62, 12); g.lineTo(14, -4); g.closePath();
        g.fill(); g.restore();
      }
    }, layer);
  }
}

// 12b. VERTICAL ZIP-UP SMEAR VORTEX TAIL + FLOOR CLOUD RING (Modal Dialog Beat 5: single sculpted tapered two-tone cel vortex tail pulling cleanly out of billowing floor cloud!)
function zipTail(x, y, { height = 175, width = 34, life = 0.38, layer } = {}) {
  height *= tune.fxScale; width *= tune.fxScale;
  const ringLobes = Array.from({ length: 9 }, (_, i) => {
    const a = (i / 9) * TAU;
    return { ox: Math.cos(a) * 52, oy: Math.sin(a) * 16, r: rnd(15, 22) };
  });
  add(life, (k, t) => {
    const zip = out(clamp(k / 0.34));
    const exit = inn(clamp((k - 0.34) / 0.66));
    const s = back(clamp(t / 0.08)) * (1 - exit);
    if (s < 0.06) return;
    // 1. Billowing circular floor smoke ring where the dialog vanished!
    const cu = new Path2D();
    for (const lb of ringLobes) {
      const cx = x + lb.ox * (0.58 + 0.56 * zip) * tune.fxScale;
      const cy = y + 48 * tune.fxScale + lb.oy * (0.58 + 0.56 * zip) * tune.fxScale;
      const rr = lb.r * tune.fxScale * s;
      if (rr > 1.5) { cu.moveTo(cx + rr, cy); cu.arc(cx, cy, rr, 0, TAU); }
    }
    g.save(); g.lineWidth = 3.8 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(cu); g.restore();
    g.save(); g.clip(cu);
    g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
    g.save(); g.translate(-4, -8); g.fillStyle = P.fill; g.fill(cu); g.restore();
    g.restore();

    // 2. Single sleek sculpted tapered cel smear vortex tail connecting the rising card down to the smoke ring center!
    const yBot = y + 46 * tune.fxScale;
    const yTop = yBot - height * (0.35 + 0.85 * zip);
    const wTop = width * (1 - exit * 0.92);
    if (wTop > 1.5) {
      const p = new Path2D();
      p.moveTo(x - wTop * 0.68, yTop);
      p.quadraticCurveTo(x - wTop * 0.22, lerp(yTop, yBot, 0.52), x, yBot);
      p.quadraticCurveTo(x + wTop * 0.22, lerp(yTop, yBot, 0.52), x + wTop * 0.68, yTop);
      p.closePath();
      shape(p, 1.4, 3.2, P.fill, P.ink);
    }
    // Flanking tiny upward motion ticks around the floor ring
    for (const side of [-1, 1]) {
      const tx = x + side * 68 * tune.fxScale;
      g.strokeStyle = P.ink; g.lineWidth = 2.0 * (1 - exit);
      g.beginPath();
      g.moveTo(tx, y + 32 * tune.fxScale); g.lineTo(tx + side * 6, y + 12 * tune.fxScale);
      g.moveTo(tx + side * 12, y + 40 * tune.fxScale); g.lineTo(tx + side * 18, y + 26 * tune.fxScale);
      g.stroke();
    }
  }, layer);
}

// 12c. UNIFIED DIALOG ZIP-UP DISMISS (answers s84 / crop-s84-2e.png: angled 3D blade seamlessly melting into sculpted vertical cel vortex tail + hollow O-ring floor smoke crater!)
function dialogZipDismiss(x, y, { bladeW = 54, bladeH = 128, tailH = 148, life = 0.40, layer } = {}) {
  const sc = tune.fxScale;
  const ringLobes = [
    { a: -0.05, rx: 1.00, ry: 0.96, r: 24 },
    { a:  0.48, rx: 1.04, ry: 1.02, r: 22 },
    { a:  1.05, rx: 0.98, ry: 1.08, r: 25 },
    { a:  1.62, rx: 0.96, ry: 1.12, r: 26 },
    { a:  2.20, rx: 1.02, ry: 1.04, r: 23 },
    { a:  2.76, rx: 1.05, ry: 0.96, r: 24 },
    { a:  3.32, rx: 1.02, ry: 0.94, r: 22 },
    { a:  3.96, rx: 0.96, ry: 0.92, r: 20 },
    { a:  4.68, rx: 0.92, ry: 0.90, r: 19 },
    { a:  5.38, rx: 0.98, ry: 0.92, r: 21 },
  ];
  add(life, (k, t) => {
    const zip = out(clamp(k / 0.34));
    const exit = inn(clamp((k - 0.42) / 0.58));
    const s = back(clamp(t / 0.06)) * (1 - exit);
    if (s < 0.06) return;

    const ringY = y + 54 * sc;
    const Rx = 56 * sc * (0.64 + 0.44 * zip), Ry = 21 * sc * (0.64 + 0.44 * zip);

    // 1. TRUE HOLLOW O-RING FLOOR CLOUD (billowing outer ring with clean open scalloped white center hole!)
    const outer = new Path2D();
    for (const lb of ringLobes) {
      const cx = x + Math.cos(lb.a) * Rx * lb.rx;
      const cy = ringY + Math.sin(lb.a) * Ry * lb.ry;
      const rr = lb.r * sc * s;
      if (rr > 1.5) { outer.moveTo(cx + rr, cy); outer.arc(cx, cy, rr, 0, TAU); }
    }
    g.save();
    g.lineWidth = 4.6 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(outer);
    g.save(); g.clip(outer);
    g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
    g.save(); g.translate(-4 * sc, -9 * sc); g.fillStyle = P.fill; g.fill(outer); g.restore();
    g.restore();
    // Carve clean open scalloped hollow center hole right in the middle of the floor cloud (matching crop-s84-2e.png!)
    const hole = new Path2D();
    const hRx = Rx * 0.60, hRy = Ry * 0.64;
    for (let i = 0; i <= 36; i++) {
      const a = (i / 36) * TAU;
      const wobR = 1 + 0.09 * Math.sin(a * 7 + 0.6);
      const px = x + Math.cos(a) * hRx * wobR, py = ringY - 2 * sc + Math.sin(a) * hRy * wobR;
      hole[i ? 'lineTo' : 'moveTo'](px, py);
    }
    hole.closePath();
    g.fillStyle = P.fill; g.fill(hole);
    g.strokeStyle = P.ink; g.lineWidth = 2.6 * Math.min(1, s + 0.2); g.stroke(hole);
    g.restore();

    // 2. Sharp dark-navy upward radial motion ticks bursting around the O-ring (matching crop-s84-2e.png!)
    const tickSpecs = [
      [-64, -16, -78, -38, 2.4], [-52, -22, -60, -34, 1.8], [-74, -4, -84, -12, 1.6],
      [ 48, -22,  58, -42, 2.5], [ 60, -18,  72, -32, 1.9], [ 72, -10,  82, -18, 1.5],
    ];
    g.save(); g.strokeStyle = P.ink; g.lineCap = 'round';
    for (const [x0, y0, x1, y1, lw] of tickSpecs) {
      g.lineWidth = lw * (1 - exit * 0.85);
      g.beginPath();
      g.moveTo(x + x0 * sc, ringY + y0 * sc);
      g.lineTo(x + x1 * sc, ringY + y1 * sc);
      g.stroke();
    }
    g.restore();

    // 3. SEAMLESS UNIFIED RISING 3D BLADE + MELTING VERTICAL CEL SMEAR VORTEX TAIL (zero dividing bottom border!)
    const tipY = ringY - 4 * sc;
    const rise = (42 + 64 * zip) * sc;
    const bH = bladeH * sc * (0.82 + 0.22 * zip);
    const bW = bladeW * sc * (1 - exit * 0.72);
    const cardBotY = tipY - tailH * sc * (0.64 + 0.36 * zip);
    const cardTopY = cardBotY - bH;
    const slant = 16 * sc; // angled 3D perspective top bevel sloping UP toward right (matching crop-s84-2e.png!)
    const thick3D = 10 * sc * (1 - exit * 0.65);

    if (bW > 3) {
      const lx = x - bW * 0.5, rx = x + bW * 0.5;
      const tailL = x - bW * 0.34, tailR = x + bW * 0.34;
      const r = 10 * sc;

      // 3a. Flat-lavender 3D right thickness bevel behind the rising white blade
      const edge3D = new Path2D();
      edge3D.moveTo(rx - 3, cardTopY - slant);
      edge3D.lineTo(rx + thick3D, cardTopY - slant + 4 * sc);
      edge3D.quadraticCurveTo(rx + thick3D + 2, cardTopY - slant + 12 * sc, rx + thick3D, cardTopY - slant + 22 * sc);
      edge3D.lineTo(rx + thick3D, cardBotY - slant * 0.55);
      edge3D.quadraticCurveTo(rx + thick3D, cardBotY - slant * 0.55 + 12 * sc, rx - 2, cardBotY - slant * 0.25);
      edge3D.closePath();
      g.save();
      g.fillStyle = P.shade; g.fill(edge3D);
      g.strokeStyle = P.ink; g.lineWidth = 2.8 * (1 - exit * 0.45); g.lineJoin = 'round'; g.stroke(edge3D);
      g.restore();

      // 3b. ONE CONTINUOUS UNBROKEN WHITE BLADE + TAPERING VORTEX TAIL SILHOUETTE!
      const body = new Path2D();
      body.moveTo(lx, cardTopY + r);
      body.quadraticCurveTo(lx, cardTopY, lx + r, cardTopY - slant * 0.25);
      body.lineTo(rx - r * 0.7, cardTopY - slant);
      body.quadraticCurveTo(rx, cardTopY - slant - 2, rx, cardTopY - slant + r);
      body.lineTo(rx, cardBotY - slant * 0.35);
      // Small organic shoulder lip where the outer right corner melts smoothly into the tapering smear tail!
      body.quadraticCurveTo(rx, cardBotY - slant * 0.1, tailR, cardBotY + 2 * sc);
      body.quadraticCurveTo(lerp(tailR, x, 0.38), lerp(cardBotY, tipY, 0.55), x, tipY);
      body.quadraticCurveTo(lerp(tailL, x, 0.38), lerp(cardBotY, tipY, 0.55), tailL, cardBotY + 8 * sc);
      body.quadraticCurveTo(lx, cardBotY + 6 * sc, lx, cardBotY - 4 * sc);
      body.closePath();

      g.save();
      g.fillStyle = P.fill; g.fill(body);
      // Clip inside the unified blade+tail to paint smooth lavender cel motion shading & razor vertical speed streaks!
      g.save(); g.clip(body);
      // Lower-left lavender smear shade tapering up from tip into tail
      const sh = new Path2D();
      sh.moveTo(tailL - 4, cardBotY - 8 * sc);
      sh.quadraticCurveTo(x - bW * 0.04, lerp(cardBotY, tipY, 0.46), x, tipY);
      sh.lineTo(x + 6 * sc, tipY);
      sh.quadraticCurveTo(tailR + 2, lerp(cardBotY, tipY, 0.60), tailL - 4, cardBotY - 8 * sc);
      sh.closePath();
      g.fillStyle = P.shade; g.fill(sh);
      // Crisp bright white central speed needle piercing straight down through the lavender tail!
      const core = new Path2D();
      core.moveTo(x - bW * 0.16, cardBotY - 22 * sc);
      core.lineTo(x + bW * 0.16, cardBotY - 26 * sc);
      core.lineTo(x + 1.5 * sc, tipY - 8 * sc);
      core.closePath();
      g.fillStyle = P.fill; g.fill(core);
      // Upper-right subtle vertical lavender highlight streak inside blade (matching crop-s84-2e.png!)
      g.beginPath();
      g.moveTo(x + bW * 0.08, cardTopY - slant * 0.55);
      g.lineTo(x + bW * 0.16, cardTopY - slant * 0.65);
      g.lineTo(x + bW * 0.06, cardTopY + bH * 0.42);
      g.closePath();
      g.fillStyle = P.shade; g.fill();
      // Razor-thin vertical cel speed lines melting out of blade down into the vortex tip
      g.strokeStyle = P.ink; g.lineCap = 'round';
      for (const [fx0, yA, yB, lw] of [
        [-0.22, cardBotY - 12 * sc, lerp(cardBotY, tipY, 0.72), 1.6],
        [ 0.24, cardBotY - 20 * sc, lerp(cardBotY, tipY, 0.68), 1.7],
        [ 0.04, cardBotY + 14 * sc, lerp(cardBotY, tipY, 0.92), 1.5],
      ]) {
        g.lineWidth = lw * (1 - exit * 0.6);
        g.beginPath(); g.moveTo(x + bW * fx0, yA); g.lineTo(x + bW * fx0 * 0.22, yB); g.stroke();
      }
      g.restore();

      // Thick crisp dark-navy outer ink contour around the ENTIRE seamless blade + melting vortex tail!
      g.strokeStyle = P.ink; g.lineWidth = 3.0 * (1 - exit * 0.45); g.lineJoin = 'round'; g.stroke(body);
      g.restore();
    }
  }, layer);
}

// 13. 360° WRAPPING ANIME SLASH RIBBON + FACETED CRYSTAL SHARDS (Command Palette Beat 2 matching concept-b!)
function slashWrap(x, y, w, h, { life = 0.36, backLayer } = {}) {
  const sc = tune.fxScale;
  const rx = w * 0.62, ry = h * 0.38;
  // Back half curving behind top-right & right flank of palette
  add(life, (k) => {
    const head = out(clamp(k / 0.34)), tail = inn(clamp((k - 0.22) / 0.78));
    if (head - tail < 0.04) return;
    const a0 = lerp(-0.95, 0.38, tail), a1 = lerp(-0.95, 0.38, head);
    const p = new Path2D();
    for (let i = 0; i <= 22; i++) {
      const f = i / 22, a = lerp(a0, a1, f);
      const th = Math.sin(f * Math.PI) * 14 * sc * (1 - tail * 0.7);
      const px = x + Math.cos(a) * (rx + th) - Math.sin(a) * 16, py = y + Math.sin(a) * (ry + th) - 10;
      p[i ? 'lineTo' : 'moveTo'](px, py);
    }
    for (let i = 22; i >= 0; i--) {
      const f = i / 22, a = lerp(a0, a1, f);
      const th = Math.sin(f * Math.PI) * 6 * sc * (1 - tail * 0.7);
      const px = x + Math.cos(a) * (rx - th) - Math.sin(a) * 16, py = y + Math.sin(a) * (ry - th) - 10;
      p.lineTo(px, py);
    }
    p.closePath();
    g.save(); g.fillStyle = P.accent; g.fill(p); g.strokeStyle = P.ink; g.lineWidth = 2.6; g.stroke(p); g.restore();
  }, backLayer);

  // Front bold sweeping hot-pink crescent ribbon wrapping cleanly across lower front of palette + crisp white highlight!
  add(life, (k) => {
    const head = out(clamp(k / 0.32)), tail = inn(clamp((k - 0.22) / 0.78));
    if (head - tail < 0.04) return;
    const a0 = lerp(0.18, 2.95, tail), a1 = lerp(0.18, 2.95, head);
    const p = new Path2D(), hi = new Path2D();
    for (let i = 0; i <= 26; i++) {
      const f = i / 26, a = lerp(a0, a1, f);
      const env = Math.pow(Math.sin(f * Math.PI), 0.78) * (1 - tail * 0.72);
      const px = x + Math.cos(a) * (rx + 14 * env * sc), py = y + 8 + Math.sin(a) * (ry + 12 * env * sc) - Math.cos(a) * 18;
      p[i ? 'lineTo' : 'moveTo'](px, py);
      const hx = x + Math.cos(a) * (rx + 5 * env * sc), hy = y + 8 + Math.sin(a) * (ry + 4 * env * sc) - Math.cos(a) * 18;
      hi[i ? 'lineTo' : 'moveTo'](hx, hy);
    }
    for (let i = 26; i >= 0; i--) {
      const f = i / 26, a = lerp(a0, a1, f);
      const env = Math.pow(Math.sin(f * Math.PI), 0.78) * (1 - tail * 0.72);
      const px = x + Math.cos(a) * (rx - 9 * env * sc), py = y + 8 + Math.sin(a) * (ry - 7 * env * sc) - Math.cos(a) * 18;
      p.lineTo(px, py);
    }
    p.closePath();
    g.save();
    g.fillStyle = P.accent; g.fill(p);
    g.strokeStyle = P.fill; g.lineWidth = 3.2 * (1 - tail * 0.7); g.lineCap = 'round'; g.stroke(hi);
    g.strokeStyle = P.ink; g.lineWidth = 2.6 * (1 - tail * 0.5); g.lineJoin = 'round'; g.stroke(p);
    g.restore();
  });

  // Large sharp faceted anime diamond crystal shards bursting cleanly OUTSIDE the palette perimeter (never covering row text!)
  const crystals = [
    { ox: -w * 0.30, oy: -h * 0.62, vx: -58, vy: -82, len: 30, wid: 13, rot: -0.68, pink: false },
    { ox:  w * 0.36, oy:  h * 0.44, vx:  72, vy:  46, len: 24, wid: 10, rot:  0.52, pink: false },
    { ox:  w * 0.16, oy:  h * 0.66, vx:  36, vy:  78, len: 28, wid: 12, rot:  1.15, pink: false },
    { ox: -w * 0.56, oy: -h * 0.24, vx: -84, vy: -32, len: 18, wid:  8, rot: -0.95, pink: false },
    { ox: -w * 0.16, oy: -h * 0.74, vx: -24, vy: -76, len: 16, wid:  7, rot: -0.35, pink: true },
    { ox:  w * 0.50, oy:  h * 0.62, vx:  68, vy:  64, len: 15, wid:  6, rot:  0.75, pink: true },
    { ox: -w * 0.42, oy:  h * 0.66, vx: -62, vy:  68, len: 16, wid:  6, rot: -1.10, pink: true },
  ];
  for (const cr of crystals) {
    add(life * 1.15, (k, t) => {
      const s = back(clamp(t / 0.08)) * (1 - inn(clamp((k - 0.52) / 0.48)));
      if (s < 0.1) return;
      const px = x + cr.ox + cr.vx * out(k) * 0.45, py = y + cr.oy + cr.vy * out(k) * 0.45;
      const L = cr.len * sc * s, W = cr.wid * sc * s;
      g.save(); g.translate(px, py); g.rotate(cr.rot + k * 0.35);
      if (cr.pink) {
        g.beginPath(); g.moveTo(0, -L * 0.65); g.lineTo(W * 0.55, L * 0.45); g.lineTo(-W * 0.55, L * 0.45); g.closePath();
        g.fillStyle = P.accent; g.fill(); g.strokeStyle = P.ink; g.lineWidth = 1.8; g.stroke();
      } else {
        // 2-facet cel diamond crystal (white left facet, flat lavender right facet, crisp dark-navy outline!)
        g.beginPath(); g.moveTo(0, -L); g.lineTo(W, -L * 0.1); g.lineTo(0, L); g.lineTo(-W, -L * 0.1); g.closePath();
        g.fillStyle = P.fill; g.fill();
        g.beginPath(); g.moveTo(0, -L); g.lineTo(W, -L * 0.1); g.lineTo(0, L); g.closePath();
        g.fillStyle = P.shade; g.fill();
        g.beginPath(); g.moveTo(0, -L); g.lineTo(W, -L * 0.1); g.lineTo(0, L); g.lineTo(-W, -L * 0.1); g.closePath();
        g.strokeStyle = P.ink; g.lineWidth = 2.0; g.lineJoin = 'round'; g.stroke();
      }
      g.restore();
    });
  }
}

// 14. BOLD HEAVY-INKED ANIME STARBURST (Command Palette Beat 3 & OTP Combo Finisher matching concept-b & concept-k!)
function inkBurst(x, y, { r = 138, spikes = 16, life = 0.38, doubleLayer = false, layer } = {}) {
  r *= tune.fxScale;
  const pts = Array.from({ length: spikes * 2 }, (_, i) => ({
    a: (i / (spikes * 2)) * TAU + (i % 2 ? 0 : rnd(-0.04, 0.04)),
    m: i % 2 ? rnd(0.42, 0.54) : rnd(0.84, 1.18),
  }));
  const innerPts = Array.from({ length: spikes * 2 }, (_, i) => ({
    a: (i / (spikes * 2)) * TAU + 0.14,
    m: i % 2 ? rnd(0.30, 0.40) : rnd(0.62, 0.84),
  }));
  add(life, (k, t) => {
    const sc = back(clamp(t / 0.07)) * (1 - inn(clamp((k - 0.52) / 0.48)));
    if (sc < 0.08) return;
    if (doubleLayer) {
      // OTP Finisher: massive outer flat-lavender starburst + blazing inner hot-pink starburst!
      const p1 = new Path2D();
      pts.forEach((q, i) => p1[i ? 'lineTo' : 'moveTo'](x + Math.cos(q.a) * r * q.m * sc, y + Math.sin(q.a) * r * q.m * 0.92 * sc));
      p1.closePath();
      g.fillStyle = P.shade; g.fill(p1);
      const p2 = new Path2D();
      innerPts.forEach((q, i) => p2[i ? 'lineTo' : 'moveTo'](x + Math.cos(q.a) * r * q.m * sc, y + Math.sin(q.a) * r * q.m * 0.88 * sc));
      p2.closePath();
      g.fillStyle = P.accent; g.fill(p2);
    } else {
      // Command Palette Execute Hit: alternating bold hot-pink & flat-lavender spikes with crisp thick navy ink outline!
      for (let i = 0; i < spikes; i++) {
        const q0 = pts[(i * 2 + spikes * 2 - 1) % (spikes * 2)];
        const tip = pts[i * 2];
        const q1 = pts[(i * 2 + 1) % (spikes * 2)];
        const sp = new Path2D();
        sp.moveTo(x, y);
        sp.lineTo(x + Math.cos(q0.a) * r * q0.m * sc, y + Math.sin(q0.a) * r * q0.m * 0.82 * sc);
        sp.lineTo(x + Math.cos(tip.a) * r * tip.m * sc, y + Math.sin(tip.a) * r * tip.m * 0.82 * sc);
        sp.lineTo(x + Math.cos(q1.a) * r * q1.m * sc, y + Math.sin(q1.a) * r * q1.m * 0.82 * sc);
        sp.closePath();
        g.fillStyle = i % 2 === 0 ? P.accent : P.shade; g.fill(sp);
        g.strokeStyle = P.ink; g.lineWidth = 2.6 * Math.min(1, sc + 0.2); g.lineJoin = 'miter'; g.stroke(sp);
      }
    }
  }, layer);
}

// 15. RAZOR-SHARP POLYGONAL ANIME LIGHTNING BOLT (Agent Status Tool Call & OTP Combo Heat/Finisher matching concept-d & concept-k!)
function animeBolt(x0, y0, x1, y1, { width = 13, color = 'lav', life = 0.34, layer } = {}) {
  const sc = tune.fxScale;
  const dx = x1 - x0, dy = y1 - y0, L = Math.hypot(dx, dy) || 1;
  const ux = dx / L, uy = dy / L, nx = -uy, ny = ux;
  const W = width * sc;
  // Crisp angular 3-bend anime lightning polygon (NO floppy curves!)
  const zig = [
    [0.00,  0.00, 0.22],
    [0.34, -0.22, 0.95],
    [0.28,  0.14, 0.65],
    [0.64, -0.18, 0.80],
    [0.56,  0.16, 0.50],
    [1.00,  0.00, 0.00],
  ];
  add(life, (k, t) => {
    const enter = back(clamp(t / 0.06)), exit = inn(clamp((k - 0.56) / 0.44));
    const s = enter * (1 - exit);
    if (s < 0.08) return;
    const left = [], right = [];
    for (const [u, off, wm] of zig) {
      const bx = x0 + ux * L * u + nx * L * off * 0.45;
      const by = y0 + uy * L * u + ny * L * off * 0.45;
      const hw = W * wm * 0.5 * s;
      left.push([bx + nx * hw, by + ny * hw]);
      right.push([bx - nx * hw, by - ny * hw]);
    }
    const p = new Path2D();
    p.moveTo(left[0][0], left[0][1]);
    for (let i = 1; i < left.length; i++) p.lineTo(left[i][0], left[i][1]);
    for (let i = right.length - 1; i >= 0; i--) p.lineTo(right[i][0], right[i][1]);
    p.closePath();
    g.save();
    if (color === 'pink') {
      g.strokeStyle = P.accent; g.lineWidth = 5.4 * s; g.lineJoin = 'miter'; g.stroke(p);
      g.fillStyle = P.fill; g.fill(p);
    } else {
      g.strokeStyle = P.ink; g.lineWidth = 4.2 * s; g.lineJoin = 'miter'; g.stroke(p);
      g.fillStyle = P.shade; g.fill(p);
      g.save(); g.clip(p); g.translate(-2 * sc, -2 * sc); g.fillStyle = P.fill; g.fill(p); g.restore();
    }
    g.restore();
  }, layer);
}

// 16. SWIRLING GROUND POWER-UP AURA RING (Agent Status Thinking matching concept-d Frame 2!)
function auraSwirl(x, y, halfW = 92, { life = 0.72, layer } = {}) {
  const sc = tune.fxScale;
  const rLobes = [
    { ox: 0.78, oy:  0.14, r: 19 },
    { ox: 1.02, oy:  0.02, r: 16 },
    { ox: 0.94, oy:  0.34, r: 14 },
    { ox: 0.56, oy:  0.36, r: 13 },
  ];
  const lLobes = [
    { ox: -0.92, oy:  0.04, r: 18 },
    { ox: -1.06, oy: -0.14, r: 14 },
    { ox: -0.78, oy:  0.26, r: 14 },
  ];
  add(life, (k, t) => {
    const enter = out(clamp(k / 0.24)), exit = inn(clamp((k - 0.58) / 0.42));
    const s = back(clamp(t / 0.10)) * (1 - exit);
    if (s < 0.08) return;
    // Sweeping curved lower aura tail linking left swirl → under bottom → right billowing cloud!
    const sweep = new Path2D();
    sweep.moveTo(x - halfW * 1.02, y - 4 * sc);
    sweep.bezierCurveTo(x - halfW * 1.15, y + 36 * sc, x - halfW * 0.10, y + 48 * sc, x + halfW * 0.28, y + 34 * sc);
    sweep.quadraticCurveTo(x - halfW * 0.34, y + 34 * sc, x - halfW * 0.74, y + 10 * sc);
    sweep.closePath();
    shape(sweep, 1.4, 2.8, P.fill, P.ink);

    const sweepR = new Path2D();
    sweepR.moveTo(x + halfW * 0.98, y + 8 * sc);
    sweepR.bezierCurveTo(x + halfW * 0.92, y + 44 * sc, x + halfW * 0.14, y + 48 * sc, x - halfW * 0.18, y + 38 * sc);
    sweepR.quadraticCurveTo(x + halfW * 0.42, y + 34 * sc, x + halfW * 0.68, y + 12 * sc);
    sweepR.closePath();
    shape(sweepR, 1.4, 2.8, P.fill, P.ink);

    for (const [lobes, side] of [[lLobes, -1], [rLobes, 1]]) {
      const cu = new Path2D();
      for (const lb of lobes) {
        const cx = x + lb.ox * halfW * (0.86 + 0.16 * enter);
        const cy = y + lb.oy * 36 * sc;
        const rr = lb.r * sc * s;
        cu.moveTo(cx + rr, cy); cu.arc(cx, cy, rr, 0, TAU);
      }
      g.save(); g.lineWidth = 3.8 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(cu); g.restore();
      g.save(); g.clip(cu);
      g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
      g.save(); g.translate(-side * 4 * sc, -7 * sc); g.fillStyle = P.fill; g.fill(cu); g.restore();
      g.restore();
    }
  }, layer);
}

// 17. DUAL-ARC KATANA SEAM SLASH (Select Dropdown Beat 2 matching concept-e!)
function seamSlash(x, y, w = 200, { life = 0.16, layer } = {}) {
  const sc = tune.fxScale;
  add(life, (k, t) => {
    const head = out(clamp(k / 0.34)), tail = inn(clamp((k - 0.32) / 0.68));
    if (head - tail < 0.04) return;
    const s = back(clamp(t / 0.05)) * (1 - tail * 0.85);
    // 1. Hot-pink & lavender underside crescent hugging the trigger's bottom belly!
    const belly = new Path2D();
    belly.moveTo(x - w * 0.46, y - 10 * sc);
    belly.quadraticCurveTo(x, y + 30 * sc * s, x + w * 0.46, y - 10 * sc);
    belly.quadraticCurveTo(x, y + 10 * sc * s, x - w * 0.46, y - 10 * sc);
    belly.closePath();
    g.save();
    g.fillStyle = P.accent; g.fill(belly);
    g.strokeStyle = P.ink; g.lineWidth = 2.6 * s; g.stroke(belly);
    g.restore();

    // 2. Wide dramatic curved white+lavender+pink katana slash crescent slicing from bottom-left up past right corner!
    const x0 = x - w * 0.68, y0 = y + 46 * sc;
    const x1 = x + w * 0.66, y1 = y - 28 * sc;
    const cxOut = x + w * 0.14, cyOut = y + 66 * sc;
    const cxIn  = x + w * 0.04, cyIn  = y + 36 * sc;
    const blade = new Path2D();
    blade.moveTo(x0, y0);
    blade.quadraticCurveTo(cxOut, cyOut, x1, y1);
    blade.quadraticCurveTo(cxIn, cyIn, x0, y0);
    blade.closePath();
    g.save();
    // Hot-pink under-edge glow
    g.save(); g.translate(0, 4.5 * sc * s); g.fillStyle = P.accent; g.fill(blade); g.restore();
    // Lavender shade + crisp white core + navy outline
    g.fillStyle = P.shade; g.fill(blade);
    g.save(); g.clip(blade); g.translate(-4 * sc, -6 * sc); g.fillStyle = P.fill; g.fill(blade); g.restore();
    g.strokeStyle = P.ink; g.lineWidth = 2.8 * s; g.lineJoin = 'round'; g.stroke(blade);
    g.restore();
  }, layer);
}

// 18. JAGGED DRY-BRUSH SMEAR FANGS (Swipe Card Deck trailing edge matching concept-f center — staggered organic double-tapered dry-brush wisps, zero flat cut-off!)
function dryBrushFangs(x, y, h = 148, { dir = 1, len = 138, life = 0.24, layer } = {}) {
  const sc = tune.fxScale;
  const rows = [
    { u: -0.45, m: 1.08, th: 7.2, off:  14, fill: true },
    { u: -0.33, m: 0.92, th: 4.5, off:  -8, fill: false },
    { u: -0.21, m: 1.04, th: 9.2, off:  20, fill: true },
    { u: -0.07, m: 0.80, th: 5.8, off:  -4, fill: true },
    { u:  0.07, m: 0.98, th: 9.8, off:  16, fill: true },
    { u:  0.21, m: 0.72, th: 4.2, off: -12, fill: false },
    { u:  0.33, m: 0.90, th: 8.4, off:  10, fill: true },
    { u:  0.45, m: 0.68, th: 3.8, off:  -6, fill: false },
  ];
  add(life, (k) => {
    const head = out(clamp(k / 0.26)), tail = inn(clamp((k - 0.30) / 0.70));
    const span = head - tail;
    if (span < 0.04) return;
    const shift = dir * 105 * out(clamp(k / 0.65));
    for (const r of rows) {
      const sy = y + r.u * h * 0.94;
      const L = len * sc * r.m * span;
      const th = r.th * sc * (1 - tail * 0.85);
      const xLead = x + shift + dir * r.off * sc;
      const xTip = xLead - dir * L;
      const xMid = lerp(xLead, xTip, 0.28);
      const p = new Path2D();
      p.moveTo(xLead + dir * th * 1.3, sy);
      p.quadraticCurveTo(xMid, sy - th * 0.62, xTip, sy);
      p.quadraticCurveTo(xMid, sy + th * 0.62, xLead + dir * th * 1.3, sy);
      p.closePath();
      if (r.fill) {
        g.save();
        g.fillStyle = P.shade; g.fill(p);
        g.save(); g.clip(p); g.translate(0, -th * 0.34); g.fillStyle = P.fill; g.fill(p); g.restore();
        g.strokeStyle = P.ink; g.lineWidth = 1.8 * (1 - tail * 0.5); g.stroke(p);
        g.restore();
      } else {
        g.fillStyle = P.ink; g.fill(p);
      }
    }
  }, layer);
}

// 19. INWARD SUCTION SPEED LINES (Hold-to-Confirm Beat 2 charging matching concept-m!)
function suctionLines(x, y, rx = 86, ry = 32, { n = 16, len = 44, life = 0.22, layer } = {}) {
  const sc = tune.fxScale;
  const rays = Array.from({ length: n }, (_, i) => ({
    a: (i / n) * TAU + rnd(-0.07, 0.07),
    d0: rnd(1.06, 1.24),
    L: len * rnd(0.74, 1.24) * sc,
    w: rnd(1.4, 2.3),
  }));
  add(life, (k) => {
    const pull = out(k);
    const fade = 1 - inn(clamp((k - 0.55) / 0.45));
    if (fade < 0.08) return;
    g.save(); g.strokeStyle = P.ink; g.lineCap = 'round';
    for (const r of rays) {
      const ca = Math.cos(r.a), sa = Math.sin(r.a);
      const bx = x + ca * (rx + 10 * sc), by = y + sa * (ry + 10 * sc);
      const shift = (1 - pull) * 26 * sc;
      const x0 = bx + ca * (shift + r.L * (1 - 0.25 * pull)), y0 = by + sa * (shift + r.L * (1 - 0.25 * pull));
      const x1 = bx + ca * shift, y1 = by + sa * shift;
      g.lineWidth = r.w * fade;
      g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke();
    }
    g.restore();
  }, layer);
}

// 20. Z-SLASH CHAIN COMBO RIBBON + CRYSTAL SPLINTERS (Star Rating Beat 3 matching concept-n!)
function zSlash(x, y, w = 196, h = 54, { life = 0.24, layer } = {}) {
  const sc = tune.fxScale;
  const hw = w * 0.52, hh = h * 0.88;
  // Classic razor Z path: top-left → top-right → bottom-left → bottom-right!
  const pts = [
    [x - hw * 1.10, y - hh * 0.42],
    [x + hw * 1.06, y - hh * 1.28],
    [x - hw * 1.02, y + hh * 1.26],
    [x + hw * 1.14, y + hh * 0.36],
  ];
  const crystals = [
    { ox: -hw * 0.82, oy: -hh * 1.05, len: 24, wid: 9.5, rot: -0.72 },
    { ox: -hw * 0.24, oy: -hh * 0.82, len: 18, wid: 7.5, rot: -0.28 },
    { ox:  hw * 0.96, oy: -hh * 0.88, len: 26, wid: 10.5, rot: 0.65 },
    { ox: -hw * 0.92, oy:  hh * 0.84, len: 18, wid: 7.5, rot: -1.15 },
    { ox:  hw * 0.28, oy:  hh * 1.05, len: 20, wid: 8.0, rot:  0.12 },
    { ox:  hw * 0.84, oy:  hh * 0.92, len: 24, wid: 9.5, rot:  0.88 },
  ];
  add(life, (k, t) => {
    const enter = back(clamp(t / 0.05)), exit = inn(clamp((k - 0.52) / 0.48));
    const s = enter * (1 - exit);
    if (s < 0.08) return;
    // Draw razor-tapered blazing hot-pink outer Z ribbon + crisp white inner Z core + dark-navy outline (pointed katana ends, zero round sausage caps!)
    const drawZPoly = (halfW, col, strokeW) => {
      const p = new Path2D();
      const [p0, p1, p2, p3] = pts;
      // Tapered outer silhouette around p0 -> p1 -> p2 -> p3
      p.moveTo(p0[0], p0[1]);
      p.lineTo(p1[0] + halfW * 1.4, p1[1] - halfW * 0.9);
      p.lineTo(p2[0] + halfW * 1.6, p2[1] - halfW * 0.5);
      p.lineTo(p3[0], p3[1]);
      p.lineTo(p2[0] - halfW * 1.4, p2[1] + halfW * 0.9);
      p.lineTo(p1[0] - halfW * 1.6, p1[1] + halfW * 0.5);
      p.closePath();
      if (strokeW > 0) { g.strokeStyle = P.ink; g.lineWidth = strokeW; g.lineJoin = 'miter'; g.stroke(p); }
      g.fillStyle = col; g.fill(p);
    };
    g.save();
    drawZPoly(8.2 * sc * s, P.accent, 2.8 * s);
    drawZPoly(3.4 * sc * s, P.fill, 0);
    g.restore();

    // Faceted 2-tone cel crystal splinters flanking outside the Z slash!
    for (const cr of crystals) {
      const L = cr.len * sc * s, W = cr.wid * sc * s;
      const px = x + cr.ox * (0.84 + 0.28 * out(k)), py = y + cr.oy * (0.84 + 0.28 * out(k));
      g.save(); g.translate(px, py); g.rotate(cr.rot);
      g.beginPath(); g.moveTo(0, -L); g.lineTo(W, -L * 0.1); g.lineTo(0, L); g.lineTo(-W, -L * 0.1); g.closePath();
      g.fillStyle = P.fill; g.fill();
      g.beginPath(); g.moveTo(0, -L); g.lineTo(W, -L * 0.1); g.lineTo(0, L); g.closePath();
      g.fillStyle = P.shade; g.fill();
      g.beginPath(); g.moveTo(0, -L); g.lineTo(W, -L * 0.1); g.lineTo(0, L); g.lineTo(-W, -L * 0.1); g.closePath();
      g.strokeStyle = P.ink; g.lineWidth = 2.0 * s; g.lineJoin = 'round'; g.stroke();
      g.restore();
    }
  }, layer);
}

// 21. GAINAX / TRIGGER 4-POINT CROSS-NOVA GLEAM (Star Rating Beat 4 matching concept-n!)
function starNova(x, y, { r = 84, life = 0.34, layer } = {}) {
  const sc = tune.fxScale;
  const miniStars = [
    { ox: -36, oy: -54, r: 9.5 },
    { ox: -98, oy:  52, r: 10.5 },
  ];
  add(life, (k, t) => {
    const enter = back(clamp(t / 0.06)), exit = inn(clamp((k - 0.54) / 0.46));
    const s = enter * (1 - exit);
    if (s < 0.08) return;
    const R = r * sc * s;
    const drawCross = (RadV, RadH, diagR, waist, col, strokeW) => {
      const p = new Path2D();
      const spikes = [
        [0, -RadV], [waist, -waist],
        [diagR, -diagR], [waist * 1.15, -waist * 0.45],
        [RadH, 0], [waist * 1.15, waist * 0.45],
        [diagR, diagR], [waist, waist],
        [0, RadV], [-waist, waist],
        [-diagR, diagR], [-waist * 1.15, waist * 0.45],
        [-RadH, 0], [-waist * 1.15, -waist * 0.45],
        [-diagR, -diagR], [-waist, -waist],
      ];
      spikes.forEach(([px, py], i) => p[i ? 'lineTo' : 'moveTo'](x + px, y + py));
      p.closePath();
      if (strokeW > 0) { g.strokeStyle = P.ink; g.lineWidth = strokeW; g.lineJoin = 'miter'; g.stroke(p); }
      g.fillStyle = col; g.fill(p);
    };
    drawCross(R * 1.12, R * 0.90, R * 0.46, R * 0.16, P.accent, 3.0 * s);
    drawCross(R * 0.68, R * 0.54, R * 0.24, R * 0.09, P.fill, 0);

    // Floating crisp pink 5-point mini-stars
    for (const ms of miniStars) {
      const mx = x + ms.ox * sc * (0.88 + 0.24 * out(k)), my = y + ms.oy * sc * (0.88 + 0.24 * out(k));
      const mr = ms.r * sc * s;
      const sp = new Path2D();
      for (let i = 0; i < 10; i++) {
        const a = -Math.PI / 2 + (i / 10) * TAU;
        const rr = i % 2 ? mr * 0.44 : mr;
        sp[i ? 'lineTo' : 'moveTo'](mx + Math.cos(a) * rr, my + Math.sin(a) * rr);
      }
      sp.closePath();
      g.fillStyle = P.accent; g.fill(sp); g.strokeStyle = P.ink; g.lineWidth = 2.0 * s; g.stroke(sp);
    }
  }, layer);
}

// 22. ITANO CIRCUS CORKSCREW SMOKE CONTRAIL + CONTINUOUS FLYING TOAST CARD (pixel-matched DOM card, C∞ banking with zero 180° flips, velocity-locked rocket flames, & frame-exact onArrive handoff!)
function itanoContrail(evalPt, { width = 16, life = 0.56, flightFrac = 0.62, cardLabel = '', flames = false, cardW = 224, cardH = 40, endW = null, endH = null, startScale = 1, alignStart = false, alignEnd = false, bankScale = 0.56, onArrive = null, trailLayer = null, layer } = {}) {
  const sc = tune.fxScale;
  const N = 46;
  const targetW = endW ?? cardW;
  const targetH = endH ?? cardH;
  let arrived = false;

  const drawRibbon = (k, t) => {
    const fk = clamp(k / flightFrac);
    const head = fk < 1 ? (0.5 - 0.5 * Math.cos(fk * Math.PI)) : 1;
    const tail = inn(clamp((k - 0.16) / 0.84));
    const exit = inn(clamp((k - flightFrac) / Math.max(0.01, 1 - flightFrac)));
    if (head - tail < 0.025 || exit > 0.96) return;
    const pts = [];
    for (let i = 0; i <= N; i++) pts.push(evalPt(lerp(tail, head, i / N)));
    const top = [], bot = [];
    for (let i = 0; i < pts.length; i++) {
      const f = i / (pts.length - 1);
      const p = pts[i], prev = pts[Math.max(0, i - 1)], next = pts[Math.min(pts.length - 1, i + 1)];
      const dx = next[0] - prev[0], dy = next[1] - prev[1], l = Math.hypot(dx, dy) || 1;
      const nx = -dy / l, ny = dx / l;
      const billow = 1 + 0.22 * Math.sin(f * 20 + t * 6);
      const env = Math.pow(f, 0.45) * (0.40 + 0.65 * Math.sin(f * Math.PI * 0.88)) * (1 - exit * 0.94);
      const hw = width * sc * env * billow * 0.52;
      top.push([p[0] + nx * hw, p[1] + ny * hw]);
      bot.push([p[0] - nx * hw, p[1] - ny * hw]);
    }
    const ribbon = new Path2D();
    ribbon.moveTo(top[0][0], top[0][1]);
    for (let i = 1; i < top.length; i++) ribbon.lineTo(top[i][0], top[i][1]);
    for (let i = bot.length - 1; i >= 0; i--) ribbon.lineTo(bot[i][0], bot[i][1]);
    ribbon.closePath();
    shape(ribbon, 1.45, 2.8 * (1 - exit * 0.5), P.fill, P.ink);
  };

  if (trailLayer && trailLayer !== layer) add(life, drawRibbon, trailLayer);

  add(life, (k, t) => {
    const fk = clamp(k / flightFrac);
    const head = fk < 1 ? (0.5 - 0.5 * Math.cos(fk * Math.PI)) : 1; // buttery ease-in-out S-curve!

    if (!arrived && k >= flightFrac) {
      arrived = true;
      if (onArrive) onArrive();
    }
    if (!trailLayer || trailLayer === layer) drawRibbon(k, t);

    // 2. Leading tip: full-fidelity toast card in flight (k < flightFrac), smoothly foreshortening & banking with ZERO 180° snaps!
    if (k < flightFrac) {
      const tip = evalPt(head);
      const du = 0.005;
      const pA = evalPt(Math.max(0, head - du));
      const pB = evalPt(Math.min(1, head + du));
      const vx = pB[0] - pA[0], vy = pB[1] - pA[1], vl = Math.hypot(vx, vy) || 1;
      const ux = vx / vl, uy = vy / vl;
      const velAng = Math.atan2(vy, vx);

      // C∞ continuous upright banking angle — NEVER wraps or flips by ±180°!
      let ang = clamp(ux * uy * 1.48, -bankScale, bankScale);
      if (alignStart) ang *= out(clamp(fk / 0.28));                // smoothly tilts from 0° horizontal at DOM lift-off!
      if (alignEnd)   ang *= (1 - inn(clamp((fk - 0.56) / 0.44))); // smoothly levels to 0° horizontal right into DOM slot!

      const morph = out(fk);
      const cSc = lerp(startScale, 1, out(clamp(fk / 0.42)));
      const cw = lerp(cardW, targetW, morph) * cSc;
      const ch = lerp(cardH, targetH, morph) * cSc;
      const rr = 12 * cSc;

      // Rocket thruster flame strictly aligned BEHIND true world velocity vector (-ux, -uy) so it NEVER flips to the nose!
      if (flames) {
        const fSc = out(clamp(fk / 0.16));
        const ca = Math.cos(ang), sa = Math.sin(ang);
        // Project card half-extents onto travel axis so flame attaches cleanly to the trailing silhouette edge
        const trailOff = Math.abs(ux * ca + uy * sa) * cw * 0.44 + Math.abs(-ux * sa + uy * ca) * ch * 0.44;
        g.save();
        g.translate(tip[0] - ux * trailOff, tip[1] - uy * trailOff);
        g.rotate(velAng);
        const fLen = 38 * sc * fSc;
        const fl = new Path2D();
        fl.moveTo(4, 0);
        fl.lineTo(-fLen * 0.68, -11.5 * sc * fSc);
        fl.lineTo(-fLen * 0.36, -3.8 * sc * fSc);
        fl.lineTo(-fLen * 1.08, 0);
        fl.lineTo(-fLen * 0.36, 3.8 * sc * fSc);
        fl.lineTo(-fLen * 0.68, 11.5 * sc * fSc);
        fl.closePath();
        g.fillStyle = P.accent; g.fill(fl);
        g.restore();
      }

      // Pixel-matched .toast card (exact border, shadow, left-aligned text + × close icon!)
      g.save();
      g.translate(tip[0], tip[1]);
      g.rotate(ang);
      g.beginPath(); g.roundRect(-cw * 0.5 + 4, -ch * 0.5 + 5, cw, ch, rr);
      g.fillStyle = P.shade; g.fill();
      g.beginPath(); g.roundRect(-cw * 0.5, -ch * 0.5, cw, ch, rr);
      g.fillStyle = P.fill; g.fill();
      g.strokeStyle = P.ink; g.lineWidth = 3.2; g.stroke();
      if (cardLabel && cw > 56) {
        g.save();
        g.beginPath(); g.roundRect(-cw * 0.5 + 4, -ch * 0.5 + 2, cw - 8, ch - 4, Math.max(4, rr - 3)); g.clip();
        g.font = `800 ${(13.5 * cSc).toFixed(1)}px -apple-system, "Segoe UI", system-ui, sans-serif`;
        g.fillStyle = P.ink; g.textAlign = 'left'; g.textBaseline = 'middle';
        g.fillText(cardLabel, -cw * 0.5 + 14 * cSc, 0.5);
        if (cw > 145) {
          g.font = `800 ${(13 * cSc).toFixed(1)}px -apple-system, "Segoe UI", system-ui, sans-serif`;
          g.fillStyle = '#7e79a8'; g.textAlign = 'right';
          g.fillText('×', cw * 0.5 - 14 * cSc, 0.5);
        }
        g.restore();
      }
      g.restore();
    }
  }, layer);
}

// 23. NINJA-SCROLL UNFURL & ROLL-UP (silky continuous 60fps lockstep 3D roller + twin wind ribbons + lively pop into expanding hollow O-ring cloud!)
function scrollUnfurl(x, y, w = 164, h = 128, { life = 0.34, startP = 0, onStep, onDone, isAlive, layer } = {}) {
  const sc = tune.fxScale;
  let done = false;
  add(life, (k, t) => {
    if (isAlive && !isAlive()) return;
    // Immediate silky unroll starting on frame 1 (smooth cubic ease-out, gentle settle at bottom!)
    const uk = clamp(k / 0.84);
    const p = lerp(startP, 1, out(uk));
    const tuck = inn(clamp((k - 0.80) / 0.20));
    if (onStep) onStep(p);
    if (!done && k >= 0.94) {
      done = true;
      if (onDone) onDone();
    }

    const ry = y + h * p + tuck * 5 * sc;
    const rSc = back(clamp(t / 0.055)) * (1 - tuck);
    if (rSc > 0.06) {
      // 1. Spinning 3D cylindrical wooden/lavender scroll roller tracking the EXACT bottom lip of the unrolling DOM popover!
      g.save(); g.translate(x, ry);
      const rw = (w + 14) * rSc, rh = (18 - 4.5 * p) * sc * rSc;
      const cyl = new Path2D();
      cyl.roundRect(-rw * 0.5, -rh * 0.5, rw, rh, rh * 0.5);
      g.fillStyle = P.shade; g.fill(cyl);
      g.save(); g.clip(cyl);
      g.fillStyle = P.fill; g.fillRect(-rw * 0.5, -rh * 0.5, rw, rh * 0.44);
      // Animated rolling paper grain band shifting continuously downward as the cylinder rotates!
      const bandY = (((p * 3.4) % 1) - 0.5) * rh * 0.9;
      g.strokeStyle = P.line; g.lineWidth = 1.4 * rSc;
      g.beginPath(); g.moveTo(-rw * 0.42, bandY); g.lineTo(rw * 0.42, bandY); g.stroke();
      g.restore();
      g.strokeStyle = P.ink; g.lineWidth = 2.8 * rSc; g.stroke(cyl);
      // Left & right concentric spiral roller end-caps
      for (const side of [-1, 1]) {
        const cx = side * rw * 0.45;
        g.beginPath(); g.ellipse(cx, 0, 5.2 * sc * rSc, rh * 0.46, 0, 0, TAU);
        g.fillStyle = P.ink; g.fill();
        g.beginPath(); g.arc(cx, 0, 2.0 * sc * rSc, 0, TAU);
        g.fillStyle = P.fill; g.fill();
      }
      g.restore();
    }

    // 2. Twin graceful S-curling cel wind ribbons blooming smoothly outward on left & right of the unrolling scroll!
    const wEnter = out(clamp((k - 0.08) / 0.24));
    const wFade = wEnter * (1 - inn(clamp((k - 0.62) / 0.38)));
    if (wFade > 0.06) {
      const hw = w * 0.5;
      for (const side of [-1, 1]) {
        const wr = new Path2D();
        const bx = x + side * (hw + 2), by = y + h * p * 0.44;
        const reach = (18 + 32 * p) * sc * wFade;
        wr.moveTo(bx, by);
        wr.bezierCurveTo(bx + side * reach * 0.9, by + 10 * sc, bx + side * reach * 0.25, by + 40 * sc, bx + side * reach * 1.12, by + 30 * sc);
        wr.quadraticCurveTo(bx + side * reach * 1.38, by + 20 * sc, bx + side * reach * 1.15, by + 11 * sc);
        wr.quadraticCurveTo(bx + side * reach * 0.92, by + 20 * sc, bx + side * reach * 0.72, by + 24 * sc);
        wr.bezierCurveTo(bx + side * reach * 0.12, by + 28 * sc, bx + side * reach * 0.60, by + 10 * sc, bx, by + 6.5 * sc);
        wr.closePath();
        shape(wr, 1.3, 2.1 * wFade, P.fill, P.ink);
      }
    }
  }, layer);
}

function scrollRollShut(x, y, w = 164, h = 128, { life = 0.40, startP = 1, onStep, onDone, isAlive, layer } = {}) {
  const sc = tune.fxScale;
  const ringLobes = Array.from({ length: 8 }, (_, i) => {
    const a = (i / 8) * TAU;
    return { ox: Math.cos(a) * 34, oy: Math.sin(a) * 21, r: i % 2 ? 18 : 15 };
  });
  let done = false;
  add(life, (k, t) => {
    if (isAlive && !isAlive()) return;
    // Phase 1 (0..0.52): Immediate S-curve roll UP from bottom → top seam (zero bottom stall!)
    // Phase 2 (0.44..1.0): Thick rolled scroll squashes & pops directly into a lively expanding hollow O-ring smoke cloud (zero frozen hang!)
    const rollK = clamp(k / 0.52);
    const easeRoll = 0.5 - 0.5 * Math.cos(rollK * Math.PI); // buttery immediate S-curve!
    const p = lerp(startP, 0, easeRoll);
    if (onStep) onStep(p);
    if (!done && k >= 0.94) {
      done = true;
      if (onDone) onDone();
    }

    const poofK = clamp((k - 0.44) / 0.56);
    const sy0 = y + h * p + 6 * sc;

    // 1. Expanding hollow O-ring ninja smoke cloud blooming continuously outward & drifting smoothly away as cylinder pops!
    if (poofK > 0.01) {
      const bloom = out(clamp(poofK / 0.36));
      const vanish = inn(clamp((poofK - 0.48) / 0.52));
      const cSc = bloom * (1 - vanish);
      if (cSc > 0.06) {
        const expand = 0.50 + 0.72 * out(poofK);
        const cy0 = y + (44 + 14 * out(poofK)) * sc;
        const outer = new Path2D();
        for (const lb of ringLobes) {
          const cx = x + lb.ox * sc * expand;
          const cy = cy0 + lb.oy * sc * expand;
          const rr = lb.r * sc * cSc;
          if (rr > 1.2) { outer.moveTo(cx + rr, cy); outer.arc(cx, cy, rr, 0, TAU); }
        }
        g.save(); g.lineWidth = 4.0 * Math.min(1, cSc + 0.15); g.strokeStyle = P.ink; g.stroke(outer);
        g.save(); g.clip(outer);
        g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
        g.save(); g.translate(-4 * sc, -7 * sc); g.fillStyle = P.fill; g.fill(outer); g.restore();
        g.restore();
        const holeExpand = 0.42 + 0.85 * out(poofK);
        g.beginPath(); g.ellipse(x, cy0 - 2 * sc, 21 * sc * holeExpand * Math.min(1, bloom * 1.2), 13 * sc * holeExpand * Math.min(1, bloom * 1.2), 0, 0, TAU);
        g.fillStyle = P.fill; g.fill(); g.strokeStyle = P.ink; g.lineWidth = 2.3 * cSc; g.stroke();
        g.restore();
      }
    }

    // 2. 3D spinning scroll cylinder winding smoothly UP, thickening as paper rolls in, then popping briskly away into the O-ring smoke (k = 0.56..0.78)!
    const popOut = inn(clamp((k - 0.56) / 0.22));
    const popPulse = k > 0.48 && k < 0.62 ? (1 + 0.10 * Math.sin(((k - 0.48) / 0.14) * Math.PI)) : 1;
    const cylSc = back(clamp(t / 0.045)) * popPulse * (1 - popOut);
    const grow = 1 - p;
    const rw = lerp(w + 10, 108, grow) * cylSc;
    const rh = lerp(14, 32, grow) * sc * cylSc;
    if (cylSc > 0.06 && rw > 6 && rh > 3) {
      const cyLift = sy0 - popOut * 10 * sc;
      g.save();
      const cyl = new Path2D();
      cyl.roundRect(x - rw * 0.5, cyLift - rh * 0.5, rw, rh, rh * 0.48);
      g.fillStyle = P.shade; g.fill(cyl);
      g.save(); g.clip(cyl);
      g.fillStyle = P.fill; g.fillRect(x - rw * 0.5, cyLift - rh * 0.5, rw, rh * 0.46);
      // Spinning upward grain stripe inside cylinder
      const bandY = cyLift + (0.5 - ((grow * 3.8) % 1)) * rh * 0.85;
      g.strokeStyle = P.line; g.lineWidth = 1.4 * cylSc;
      g.beginPath(); g.moveTo(x - rw * 0.26, bandY); g.lineTo(x + rw * 0.44, bandY); g.stroke();
      g.restore();
      g.strokeStyle = P.ink; g.lineWidth = 2.8 * cylSc; g.stroke(cyl);

      // Left concentric spiral end-cap showing rolled paper layers
      const capX = x - rw * 0.38;
      g.beginPath(); g.ellipse(capX, cyLift, rh * 0.34, rh * 0.48, 0, 0, TAU);
      g.fillStyle = P.shade; g.fill(); g.strokeStyle = P.ink; g.lineWidth = 2.4 * cylSc; g.stroke();
      g.beginPath(); g.ellipse(capX, cyLift, rh * 0.20, rh * 0.28, 0, 0, TAU);
      g.fillStyle = P.ink; g.fill();
      g.beginPath(); g.ellipse(capX, cyLift, rh * 0.08, rh * 0.11, 0, 0, TAU);
      g.fillStyle = P.fill; g.fill();

      // Spin motion arcs flanking cylinder while rolling
      if (grow > 0.14) {
        g.strokeStyle = P.ink; g.lineWidth = 2.0 * cylSc; g.lineCap = 'round';
        g.beginPath(); g.arc(x - rw * 0.5 - 5 * sc, cyLift, rh * 0.70, 2.55, 3.70); g.stroke();
        g.beginPath(); g.arc(x + rw * 0.5 + 5 * sc, cyLift, rh * 0.66, -0.55, 0.55); g.stroke();
      }
      g.restore();
    }
  }, layer);
}

// 24. MECHA-LOCK SYMMETRICAL SIDE EXHAUST STEAM JETS + CORNER PINK SPARKS (Sortable List Beat 4 matching concept-q!)
function mechaExhaust(x, y, halfW = 108, { life = 0.34, layer } = {}) {
  const sc = tune.fxScale;
  const lobes = [
    { ox: 0.0, oy: 0.0, r: 1.0 },
    { ox: 0.46, oy: -0.40, r: 0.72 },
    { ox: 0.54, oy:  0.34, r: 0.68 },
    { ox: -0.25, oy: -0.32, r: 0.58 },
  ];
  add(life, (k, t) => {
    const shoot = out(clamp(k / 0.28)), exit = inn(clamp((k - 0.50) / 0.50));
    const s = back(clamp(t / 0.06)) * (1 - exit);
    if (s < 0.08) return;

    // 1. Bold hot-pink diagonal corner impact starburst wedges at all 4 corners of the locked row!
    for (const sx of [-1, 1]) {
      for (const sy of [-1, 1]) {
        const bx = x + sx * (halfW - 6), by = y + sy * 20;
        const baseA = Math.atan2(sy * 0.85, sx * 0.9);
        for (const [da, L, W] of [[-0.22, 42, 11], [0.16, 30, 8.5]]) {
          const a = baseA + da, ca = Math.cos(a), sa = Math.sin(a), nx = -sa, ny = ca;
          const x1 = bx + ca * L * sc * s, y1 = by + sa * L * sc * s;
          g.beginPath();
          g.moveTo(bx, by); g.lineTo(x1 + nx * W * 0.5 * sc * s, y1 + ny * W * 0.5 * sc * s); g.lineTo(x1 - nx * W * 0.5 * sc * s, y1 - ny * W * 0.5 * sc * s);
          g.closePath(); g.fillStyle = P.accent; g.fill();
        }
      }
    }

    // 2. Symmetrical twin horizontal exhaust steam jets shooting straight left & right from the locked seam!
    for (const side of [-1, 1]) {
      for (const oy of [-10, 12]) {
        const x0 = x + side * (halfW - 2), y0 = y + oy * sc;
        const jetLen = (34 + 30 * shoot) * sc;
        const hx = x0 + side * jetLen;
        // Flared cel exhaust nozzle cone
        const cone = new Path2D();
        cone.moveTo(x0, y0 - 4 * sc * s);
        cone.lineTo(hx, y0 - 11 * sc * s);
        cone.lineTo(hx, y0 + 11 * sc * s);
        cone.lineTo(x0, y0 + 4 * sc * s);
        cone.closePath();
        shape(cone, 1.3, 2.2, P.fill, P.ink);
        // Billowing puff head at end of exhaust stream
        const baseR = 13 * sc * (0.55 + 0.52 * shoot) * (1 - exit * 0.85);
        const cu = new Path2D();
        for (const lb of lobes) {
          const cx = hx + side * lb.ox * baseR * 0.72, cy = y0 + lb.oy * baseR * 0.72, rr = baseR * lb.r;
          cu.moveTo(cx + rr, cy); cu.arc(cx, cy, rr, 0, TAU);
        }
        g.save(); g.lineWidth = 3.2 * Math.min(1, s + 0.2); g.strokeStyle = P.ink; g.stroke(cu); g.restore();
        g.save(); g.clip(cu);
        g.fillStyle = P.shade; g.fillRect(-1e4, -1e4, 2e4, 2e4);
        g.save(); g.translate(-side * 3 * sc, -5 * sc); g.fillStyle = P.fill; g.fill(cu); g.restore();
        g.restore();
      }
    }
  }, layer);
}

// 25. OVERDRIVE DIAL BIG BACKFIRE BURST (massive symmetrical Yoshinari exhaust plumes + roaring hot-pink flames + radial anime lightning + shockwave ring!)
function dialBackfire(x, y, rx = 74, { life = 0.42, big = true, layer } = {}) {
  const sc = tune.fxScale * (big ? 1.18 : 1.0);
  // Twin towering symmetrical Yoshinari exhaust smoke clouds erupting UP-LEFT & UP-RIGHT out of the dial!
  smokePlume(x - rx * 0.28, y - 6, { ang: -2.26, startR: 16, len: 142 * (big ? 1.1 : 1), headR: 34 * (big ? 1.12 : 1), life });
  smokePlume(x + rx * 0.28, y - 6, { ang: -0.88, startR: 16, len: 142 * (big ? 1.1 : 1), headR: 34 * (big ? 1.12 : 1), life });
  if (big) {
    // Secondary lower-flank steam bursts blasting wide left & right!
    smokePlume(x - rx * 0.62, y + 18, { ang: 2.86, startR: 10, len: 92, headR: 22, life: life * 0.88 });
    smokePlume(x + rx * 0.62, y + 18, { ang: 0.28, startR: 10, len: 92, headR: 22, life: life * 0.88 });
    // Crisp expanding hot-pink & navy overdrive shockwave ring blasting outward from the bezel rim!
    add(life * 0.80, (k) => {
      const r0 = rx * (0.98 + 1.05 * out(k));
      const lw = 7.5 * (1 - inn(k));
      if (lw < 0.7) return;
      g.save();
      g.beginPath(); g.arc(x, y, r0, 0, TAU);
      g.strokeStyle = P.accent; g.lineWidth = lw + 2.4; g.stroke();
      g.beginPath(); g.arc(x, y, r0 * 0.92, 0, TAU);
      g.strokeStyle = P.ink; g.lineWidth = Math.max(1.2, lw * 0.45); g.stroke();
      g.restore();
    }, layer);
    // 4 crackling radial anime lightning bolts blasting off the overdrive rim!
    animeBolt(x - rx * 0.72, y - rx * 0.48, x - rx * 1.55, y - rx * 1.18, { width: 13, color: 'pink', life: life * 0.76 });
    animeBolt(x + rx * 0.72, y - rx * 0.48, x + rx * 1.55, y - rx * 1.18, { width: 13, color: 'pink', life: life * 0.76 });
    animeBolt(x - rx * 0.22, y - rx * 0.84, x - rx * 0.54, y - rx * 1.65, { width: 11, color: 'lav',  life: life * 0.72 });
    animeBolt(x + rx * 0.26, y - rx * 0.84, x + rx * 0.60, y - rx * 1.62, { width: 11, color: 'lav',  life: life * 0.72 });
  }
  // Twin fierce jagged hot-pink exhaust flame bursts blasting out BOTH lower-left & lower-right bezel bases!
  add(life * 0.88, (k, t) => {
    const s = back(clamp(t / 0.055)) * (1 - inn(clamp((k - 0.46) / 0.54)));
    if (s < 0.08) return;
    for (const side of [-1, 1]) {
      const bx = x + side * (rx * 0.88), by = y + 18 * tune.fxScale;
      g.save(); g.translate(bx, by); g.scale(side * s * sc, s * sc);
      const fl = new Path2D();
      fl.moveTo(-4, -14); fl.lineTo(44, -36); fl.lineTo(22, -11); fl.lineTo(66, -13);
      fl.lineTo(28, 7); fl.lineTo(56, 25); fl.lineTo(16, 16); fl.lineTo(32, 40);
      fl.lineTo(-4, 18); fl.closePath();
      g.fillStyle = P.accent; g.fill(fl);
      g.strokeStyle = P.ink; g.lineWidth = 2.0; g.lineJoin = 'miter'; g.stroke(fl);
      const fc = new Path2D();
      fc.moveTo(0, -5); fc.lineTo(26, -14); fc.lineTo(14, 2); fc.lineTo(32, 9); fc.lineTo(0, 9); fc.closePath();
      g.fillStyle = P.fill; g.fill(fc);
      g.restore();
    }
  }, layer);
}

// ───────── the lettering ─────────
// Traced vector brush lettering written by trace_v2.py between WORDS markers: [width, height, svgPath].
// (WORDS hoisted to top for per-component registration)
const shapes = {}, baked = new Map();
const word = (name) => shapes[name] || (WORDS[name] && (shapes[name] = { w: WORDS[name][0], h: WORDS[name][1], p: new Path2D(WORDS[name][2]) }));
function bake(name, fc, oc, dots) {
  const key = name + fc + oc + dots; let c = baked.get(key); if (c) return c;
  const s = word(name), pad = 28, e = s.w * 0.036;
  c = document.createElement('canvas'); c.width = s.w + pad * 2; c.height = s.h + pad * 2;
  const x = c.getContext('2d'); x.translate(pad, pad); x.lineJoin = 'round';
  x.strokeStyle = x.fillStyle = oc; x.lineWidth = e * 2; x.stroke(s.p); x.fill(s.p);
  if (dots) {
    const t = document.createElement('canvas'); t.width = 22; t.height = 44; const y = t.getContext('2d'); y.fillStyle = '#fff'; y.fillRect(0, 0, 22, 44); y.fillStyle = oc; y.beginPath();
    for (const [px, py] of [[0, 0], [22, 0], [0, 44], [22, 44], [11, 22]]) { y.moveTo(px + 5.2, py); y.arc(px, py, 5.2, 0, TAU); } y.fill(); x.fillStyle = x.createPattern(t, 'repeat');
  } else x.fillStyle = fc;
  x.fill(s.p); baked.set(key, c); return c;
}
function sfx(name, x, y, { size = 68, rot = -0.12, life = 0.95, col, edge, dots } = {}) {
  if (!word(name)) return;
  size *= tune.sfxSize * tune.fxScale;
  const s = new Spring(0.2, 520, 17); s.to = 1; let lastT = 0;
  const c = bake(name, col || P.sfx[0], edge || P.sfx[1], !!dots), k0 = size / WORDS[name][0];
  add(life, (k, t) => {
    const sc = s.step(t - lastT) * (1 - inn(clamp((k - 0.85) / 0.15))) * k0; lastT = t;
    if (sc <= 0.001) return;
    g.translate(x + Math.sin(t * 31) * 0.8, y + Math.cos(t * 27) * 0.8); g.rotate(rot + Math.sin(t * 6) * 0.03);
    g.drawImage(c, -c.width / 2 * sc, -c.height / 2 * sc, c.width * sc, c.height * sc);
  });
}
const hollow = () => ({ col: '#ffffff', edge: P.ink }), dotted = () => ({ dots: true, edge: P.ink });

// ───────── for components ─────────
const at = (el, fx = 0.5, fy = 0.5) => { const b = el.getBoundingClientRect(); return { x: b.left + scrollX + b.width * fx, y: b.top + scrollY + b.height * fy, w: b.width, h: b.height }; };
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
function squashy(el, { low = 0.82, k = 520, d = 15, wide = 0.55 } = {}) {
  const s = new Spring(1, k, d), pop = new Spring(1, 300, 12), tilt = new Spring(0, 260, 10);
  el.addEventListener('pointerdown', () => { if (!el.disabled) s.to = low; });
  for (const e of ['pointerup', 'pointerleave', 'pointercancel', 'blur']) el.addEventListener(e, () => { s.to = 1; });
  return { s, pop, tilt, step(dt) { const y = s.step(dt), p = pop.step(dt), r = tilt.step(dt), still = Math.abs(y - 1) < 0.001 && Math.abs(s.v) < 0.01 && Math.abs(p - 1) < 0.001 && Math.abs(r) < 0.02;
    el.style.transform = still ? '' : `rotate(${r}deg) scale(${(1 + (1 - y) * wide) * p}, ${y * p})`; } };
}
const BASE_CSS = `:host{display:inline-block;position:relative;isolation:isolate;vertical-align:middle;color:var(--sk-ink);font:500 15px/1.4 -apple-system,BlinkMacSystemFont,"Inter","Segoe UI",system-ui,sans-serif;-webkit-tap-highlight-color:transparent}
:host([hidden]){display:none}*{box-sizing:border-box}button,input{font:inherit;color:inherit;-webkit-tap-highlight-color:transparent}
:focus-visible{outline:2.5px solid var(--sk-acc);outline-offset:3px}.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
canvas.back{position:absolute;left:-200px;top:-200px;width:calc(100% + 400px);height:calc(100% + 400px);pointer-events:none;z-index:-1}`;
class Base extends HTMLElement {
  constructor() { super(); this.root = this.attachShadow({ mode: 'open', delegatesFocus: !!this.constructor.delegates }); if (this.constructor.formAssociated) this.internals = this.attachInternals(); }
  connectedCallback() {
    if (!this.ready && this.constructor.fromChildren && document.readyState === 'loading') { if (!this.waiting) { this.waiting = true; document.addEventListener('DOMContentLoaded', () => { this.waiting = false; if (this.isConnected) this.connectedCallback(); }, { once: true }); } return; }
    if (!this.ready) { this.ready = true; this.root.innerHTML = `<style>${BASE_CSS}${this.constructor.css || ''}</style>${this.render()}`; this.setup(); }
    this.tickFn ||= (dt) => this.frame(dt); frames.add(this.tickFn); start();
  }
  disconnectedCallback() { frames.delete(this.tickFn); }
  $(s) { return this.root.querySelector(s); }
  $$(s) { return [...this.root.querySelectorAll(s)]; }
  render() { return ''; } setup() {} frame() {}
  backLayer() { const c = document.createElement('canvas'); c.className = 'back'; c.setAttribute('aria-hidden', 'true'); this.root.prepend(c); return backLayer(c); }
  emit(type, detail) { this.dispatchEvent(new CustomEvent(type, { bubbles: true, composed: true, detail })); }
}
const define = (tag, cls) => { if (!customElements.get(tag)) customElements.define(tag, cls); };

const api = window.SakugaFX = {
  version: 2, paused: false, tune, applyTune,
  get P() { return P; }, get calm() { return calm; }, get now() { return now; },
  TAU, clamp, lerp, rnd, out, inn, back, Spring,
  advance, later, persist, add, blob, shape, get g() { return g; },
  // v1 effects
  puff, burst, shards, ring, splash, slash, lines, ticks, donut, wob, kira, sfx, hollow, dotted,
  // v2 new effects
  yutaponCubes, smokePlume, impactRays, kutsunaBolt, focusLines, windRibbon, smearTrail, splashCrown, liquidBurst, pebble, afterimageRoll,
  impactFlash, afterimageDash, capeVortex, windSpear, brakeDust, ignitionFlare, beamJet, smokeRingWisp, groundSlamSmoke, zipTail,
  dialogZipDismiss, slashWrap, inkBurst, animeBolt, auraSwirl, seamSlash, dryBrushFangs,
  suctionLines, zSlash, starNova, itanoContrail, scrollUnfurl, scrollRollShut, mechaExhaust, dialBackfire,
  at, esc, squashy, Base, define,
  words: WORDS, registerWords: (dict) => { if (dict) Object.assign(WORDS, dict); }, paint: (name, { col, edge, dots } = {}) => word(name) && bake(name, col || P.sfx[0], edge || P.sfx[1], !!dots),
};
})();
// <<< sakuga core
component(window.SakugaFX);
})();
