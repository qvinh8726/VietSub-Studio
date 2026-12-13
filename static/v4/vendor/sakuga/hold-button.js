// Sakuga Power-Charge Hold-to-Confirm Button (<sakuga-hold-button>):
// idle ("Hold to deploy") → charging (lavender progress fill + inward suction lines + pulled 3D rocks + ギギギ...)
// → critical (95% tight squash + jagged hot-pink stress cracks + tension lines)
// → release shatter (inverted dark core + double-layer pink/lavender starburst + tilted 3D shockwave ring + 3D cubes & pink diamonds + twin Yoshinari plumes + ズバァン!!)
// → deployed (calm white "✓ Deployed" + twin pink sparkles)
(() => {
function component(fx) {
const { Spring, clamp, rnd, later, at, esc, suctionLines, inkBurst, ring, smokePlume, yutaponCubes, pebble, shards, ticks, kira, sfx } = fx;

class SakugaHoldButton extends fx.Base {
  static delegates = true;
  static observedAttributes = ['label', 'done-label'];
  static css = `
    :host { display: inline-block; }
    .wrap { position: relative; display: flex; flex-direction: column; align-items: center; gap: 12px; user-select: none; -webkit-user-select: none; }
    .btn { position: relative; min-width: 196px; height: 54px; padding: 0 24px; border: var(--sk-bw) solid var(--sk-ink); border-radius: 16px; background: var(--sk-card); color: var(--sk-ink); box-shadow: 5px 6px 0 var(--sk-soft); overflow: hidden; cursor: pointer; touch-action: none; display: inline-flex; align-items: center; justify-content: center; gap: 8px; font: 800 16px/1 -apple-system, "Segoe UI", system-ui, sans-serif; will-change: transform; }
    .btn.inv { background: var(--sk-ink); color: var(--sk-card); }
    .fill { position: absolute; left: 0; top: 0; bottom: 0; width: 0%; background: var(--sk-soft); z-index: 0; pointer-events: none; }
    .btn.inv .fill { opacity: 0; }
    svg.cracks { position: absolute; inset: 0; width: 100%; height: 100%; z-index: 2; pointer-events: none; opacity: 0; }
    .btn.crit svg.cracks { opacity: 1; }
    svg.cracks path { fill: none; stroke: var(--sk-acc); stroke-width: 3.4; stroke-linecap: round; stroke-linejoin: round; }
    .lbl { position: relative; z-index: 3; display: inline-flex; align-items: center; gap: 8px; }
    .chk { display: none; width: 20px; height: 16px; fill: none; stroke: var(--sk-acc); stroke-width: 4.2; stroke-linecap: round; stroke-linejoin: round; }
    .btn.done .chk { display: block; }
    .tri { display: none; width: 16px; height: 16px; fill: var(--sk-soft); }
    .btn.inv .tri { display: block; }
    .btn.inv .txt, .btn.inv .chk { display: none; }
    .demo-btn { padding: 6px 12px; border: 2px solid var(--sk-ink); border-radius: 9px; background: var(--sk-card); color: var(--sk-ink); font: 700 12px/1 -apple-system, "Segoe UI", system-ui, sans-serif; cursor: pointer; }
    .demo-btn:hover { background: #efeeff; }
  `;

  render() {
    const label = esc(this.getAttribute('label') || 'Hold to deploy');
    return `<div class="wrap">
      <button class="btn" part="button" type="button">
        <span class="fill" aria-hidden="true"></span>
        <svg class="cracks" viewBox="0 0 200 54" preserveAspectRatio="none" aria-hidden="true">
          <path d="M0 24 L26 20 L38 29 L56 19 M26 20 L42 0 M38 29 L30 54 M200 30 L170 25 L154 33 L138 22 M170 25 L156 0 M154 33 L166 54"/>
        </svg>
        <span class="lbl">
          <svg class="chk" viewBox="0 0 20 16" aria-hidden="true"><path d="M2.5 8.5l4.8 4.8L17.5 2.5"/></svg>
          <svg class="tri" viewBox="0 0 16 16" aria-hidden="true"><polygon points="2,3 14,3 8,14"/></svg>
          <span class="txt">${label}</span>
        </span>
      </button>
      <button class="demo-btn" type="button">Simulate full charge ▶</button>
    </div>`;
  }

  setup() {
    this.btn = this.$('.btn');
    this.fill = this.$('.fill');
    this.txt = this.$('.txt');
    this.back = this.backLayer();

    this.baseLabel = this.getAttribute('label') || 'Hold to deploy';
    this.doneLabel = this.getAttribute('done-label') || 'Deployed';
    this.holding = false;
    this.demoing = false;
    this.done = false;
    this.charge = 0; // 0..1
    this.seq = 0;
    this.acc = 0;
    this.sfxDone = { gigigi: false, crit: false };

    this.sy = new Spring(1, 520, 14);
    this.pop = new Spring(1, 340, 12);
    this.jit = 0;

    const startHold = (e) => {
      if (e.button && e.button !== 0) return;
      if (this.done) { this.reset(); return; }
      this.seq++;
      this.holding = true;
      this.demoing = false;
      this.sfxDone = { gigigi: false, crit: false };
      this.btn.setPointerCapture?.(e.pointerId);
    };
    const endHold = () => {
      if (!this.holding) return;
      this.holding = false;
      if (!this.done) {
        this.btn.classList.remove('crit');
        this.charge = 0;
        this.fill.style.width = '0%';
        this.txt.textContent = this.baseLabel;
      }
    };
    this.btn.addEventListener('pointerdown', startHold);
    this.btn.addEventListener('pointerup', endHold);
    this.btn.addEventListener('pointercancel', endHold);
    this.btn.addEventListener('keydown', (e) => {
      if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); this.simulateCharge(); }
    });
    this.$('.demo-btn').addEventListener('click', () => this.simulateCharge());
  }

  reset() {
    this.seq++;
    this.holding = false;
    this.demoing = false;
    this.done = false;
    this.charge = 0;
    this.btn.classList.remove('done', 'inv', 'crit');
    this.fill.style.width = '0%';
    this.txt.textContent = this.baseLabel;
    this.sy.x = 0.9; this.sy.to = 1;
  }

  simulateCharge() {
    this.reset();
    const n = ++this.seq;
    this.demoing = true;
    this.sfxDone = { gigigi: false, crit: false };
    // Drive smoothly from 0% → 60% → 95% → 100% release over ~0.58s (matches 5-beat storyboard cleanly!)
    later(10, () => { if (n === this.seq) this.holding = true; });
  }

  triggerRelease() {
    const n = this.seq;
    this.holding = false;
    this.demoing = false;
    this.done = true;
    this.charge = 1;
    this.btn.classList.remove('crit');
    this.btn.classList.add('inv');
    this.sy.x = 0.68; this.sy.to = 1;
    this.pop.x = 1.24; this.pop.to = 1;

    const c = at(this.btn);
    // Beat 4: RELEASE SHATTER! Inverted dark core + huge double-layer pink/lavender starburst + tilted 3D shockwave ring + twin Yoshinari plumes + 3D cubes & pink crystal diamonds + ズバァン!!
    inkBurst(c.x, c.y, { r: 128, spikes: 14, life: 0.28, doubleLayer: true, layer: this.back });
    ring(c.x, c.y, { rx: 108, ry: 34, rot: -0.34, life: 0.28, w: 12 });
    smokePlume(c.x, c.y, { ang: -0.78, startR: 48, len: 108, headR: 26, life: 0.28 });
    smokePlume(c.x, c.y, { ang:  2.36, startR: 48, len: 108, headR: 26, life: 0.28 });
    yutaponCubes(c.x, c.y, { n: 6, speed: 245, size: 14.5, life: 0.30, grav: 220, spread: 34, focal: 175 });
    shards(c.x, c.y, { n: 6, speed: 240, size: 7.0, dir: 0, arc: fx.TAU, grav: 160, life: 0.28, col: fx.P.accent });
    sfx('zubaan', c.x + 2, c.y - 84, { size: 158, rot: -0.07, life: 0.28 });

    // Beat 5: DEPLOYED! Clean calm white button ("✓ Deployed") + twin hot-pink sparkles top-right & bottom-left!
    later(320, () => {
      if (n !== this.seq) return;
      this.btn.classList.remove('inv');
      this.btn.classList.add('done');
      this.fill.style.width = '0%';
      this.txt.textContent = this.doneLabel;
      this.sy.x = 1.12; this.sy.to = 1;
      const topR = at(this.btn, 1, 0), botL = at(this.btn, 0, 1);
      kira(topR.x + 12, topR.y - 6,  { r: 19, life: 0.85 });
      kira(topR.x - 10, topR.y - 24, { r: 10, life: 0.70 });
      kira(botL.x - 14, botL.y + 10, { r: 14, life: 0.80 });
      later(60, () => kira(botL.x + 10, botL.y + 22, { r: 8.5, life: 0.64 }));
    });

    this.emit('confirm');
  }

  frame(dt) {
    if (this.holding && !this.done) {
      const rate = this.demoing ? 1.85 : 1.05;
      this.charge = clamp(this.charge + dt * rate);
      const pct = Math.round(this.charge * 100);
      this.fill.style.width = `${pct}%`;
      this.txt.textContent = `${pct}%`;
      this.jit += dt * 48;

      const c = at(this.btn);
      if (this.charge >= 0.22 && !this.sfxDone.gigigi) {
        this.sfxDone.gigigi = true;
        suctionLines(c.x, c.y, c.w * 0.46, c.h * 0.46, { n: 18, len: 42, life: 0.20 });
        for (const [ox, oy] of [[-78, -42], [78, -46], [-72, 46], [80, 44]]) {
          pebble(c.x + ox, c.y + oy, { size: rnd(8.5, 11.5), vy: oy > 0 ? -38 : 34, drift: ox > 0 ? -36 : 36, life: 0.22 });
        }
        sfx('gigigi', c.x + 4, c.y - 62, { size: 112, rot: -0.06, life: 0.22 });
      }
      if (this.charge >= 0.74 && !this.sfxDone.crit) {
        this.sfxDone.crit = true;
        this.btn.classList.add('crit');
        this.sy.x = 0.84; this.sy.to = 0.88;
        ticks(c.x - c.w * 0.48, c.y - 28, { dir: -2.35, n: 2, r: 6, len: 18, life: 0.16 });
        ticks(c.x + c.w * 0.48, c.y - 28, { dir: -0.78, n: 2, r: 6, len: 18, life: 0.16 });
        ticks(c.x - c.w * 0.48, c.y + 28, { dir:  2.35, n: 2, r: 6, len: 18, life: 0.16 });
        ticks(c.x + c.w * 0.48, c.y + 28, { dir:  0.78, n: 2, r: 6, len: 18, life: 0.16 });
      }
      if (this.charge >= 1) this.triggerRelease();
    }

    const y = this.sy.step(dt), p = this.pop.step(dt);
    const vibX = this.holding ? Math.sin(this.jit) * (1.2 + this.charge * 2.8) : 0;
    const vibY = this.holding ? Math.cos(this.jit * 1.3) * (0.8 + this.charge * 1.8) : 0;
    const still = !this.holding && Math.abs(y - 1) < 0.001 && Math.abs(this.sy.v) < 0.01 && Math.abs(p - 1) < 0.001;
    this.btn.style.transform = still ? '' : `translate(${vibX.toFixed(1)}px, ${vibY.toFixed(1)}px) scale(${((1 + (1 - y) * 0.24) * p).toFixed(3)}, ${(y * p).toFixed(3)})`;
  }
}
fx.define('sakuga-hold-button', SakugaHoldButton);
}
// >>> sakuga core (copied from core.js by tools/build.mjs — do not edit between these markers)
// Sakuga VFX v2 Core: springs, front & back canvas layers, expanded 2D anime FX primitives, and brushed katakana lettering.
// Backwards-compatible superset of Sakuga VFX v1 (`window.SakugaFX`).
(() => {
'use strict';
// >>> words (written by trace_v2.py)
const WORDS = {"gigigi":[520,275,"M143 261C142 260 139 256 137 252C131 244 130 244 130 248C130 250 130 250 128 249C125 246 108 207 98 182C97 180 96 179 96 179C94 179 71 195 69 198C64 204 53 207 47 204C45 202 44 202 39 204C28 208 20 204 28 199C32 197 33 194 30 192C27 189 30 184 38 180C40 179 43 177 44 176C46 175 51 171 72 159C80 155 86 150 86 150C86 148 80 132 79 131C78 130 67 136 54 146C51 149 50 149 48 148C46 148 44 148 40 148C35 149 34 149 32 147C30 145 28 145 25 145C21 146 15 144 12 142C11 140 11 140 13 138C16 136 18 131 17 128C17 127 19 125 22 124C25 122 28 120 30 119C34 116 63 102 67 101C68 100 69 99 69 98C69 95 61 72 59 70C51 62 49 52 54 50C55 49 57 47 58 46C59 42 62 42 67 45C69 47 72 48 74 49C85 52 87 53 88 55C91 59 96 75 97 82C97 85 98 87 98 86C100 85 122 76 124 76C125 76 123 77 120 79C116 81 113 82 113 83C111 84 114 83 124 79C128 77 131 76 132 76C133 77 135 76 137 76L139 75L136 68C135 64 133 56 132 51C131 46 129 40 128 37C128 35 127 31 128 30C128 27 130 26 130 28C130 29 131 27 131 25C132 23 133 20 133 19C134 17 134 17 142 27C144 29 145 30 148 29C153 29 156 36 159 60C160 68 160 72 161 72C163 73 163 73 161 75C161 77 160 79 160 81C161 84 160 86 159 88C158 91 158 98 159 103C160 106 157 104 154 100C153 97 151 96 150 96C150 96 148 95 147 93C145 89 144 88 141 90C140 91 133 95 126 99C113 105 108 109 120 103C128 99 141 95 142 95C142 96 135 99 126 104C105 115 106 113 110 125C111 131 113 135 113 136C114 136 118 134 123 131C134 125 145 119 149 119C151 118 151 118 149 120C144 124 146 124 154 121C158 119 162 117 163 117C164 117 168 116 173 115C178 113 182 112 183 112C183 113 179 118 170 124C163 129 160 132 155 136C152 139 152 139 154 137C156 136 158 135 159 134C161 134 162 133 163 133C167 133 152 144 132 157C127 159 124 162 123 163C123 164 126 178 134 200C138 212 140 221 140 222C140 222 137 217 134 210C128 196 127 195 131 208C137 225 139 235 140 240C140 244 142 254 145 260C146 263 145 264 143 261ZM261 246C260 243 258 241 257 241C257 241 256 240 255 238C254 237 253 236 253 236C251 236 247 225 240 207C237 197 234 189 234 188C233 188 215 201 213 203C210 207 206 208 200 207C197 206 192 205 190 205C187 205 186 205 185 203C185 201 183 200 182 200C178 198 180 195 188 189C201 180 211 174 219 170C227 166 227 167 223 155L221 149L212 156C200 165 194 165 178 155C171 151 171 149 174 148C176 147 177 146 177 145C177 142 178 141 185 139C188 138 196 134 202 131C208 128 214 126 214 126C216 126 214 120 210 106C206 93 205 84 208 82C208 81 209 80 209 79C209 74 210 73 213 75C214 76 215 76 215 76C216 75 230 82 233 85C235 86 235 88 235 92C235 94 235 97 235 98C236 99 237 102 237 106C238 115 238 115 243 113C252 110 260 108 261 109C262 111 271 108 271 106C270 105 270 105 270 104C270 104 269 104 268 104C265 104 260 89 258 70C257 59 258 56 262 57C263 57 265 56 266 55C268 52 275 56 277 60C278 64 278 98 276 99C276 100 275 102 274 104L274 108L279 108C285 107 285 108 279 111C274 114 273 116 275 116C278 117 269 125 257 131L244 137L246 143C247 146 248 150 248 152C248 155 249 155 260 151C271 146 277 144 286 144C290 143 294 143 295 142C300 141 298 143 292 148C289 150 284 154 281 157C278 160 274 164 272 164C270 165 266 168 262 171C254 176 254 176 258 190C261 202 266 223 266 224C265 224 265 224 265 223C262 215 261 214 262 216C262 218 262 223 263 228C263 232 263 239 264 242C265 251 265 251 261 246ZM389 243C388 241 385 238 384 238C382 237 380 235 379 233C376 229 370 211 368 204C367 198 360 177 360 176C359 175 343 185 338 190C334 193 328 194 317 190C310 188 309 188 309 186C310 184 309 184 307 183C303 181 305 178 311 176C313 176 317 173 319 172C325 168 342 159 348 157C351 155 352 155 351 153C351 152 350 149 349 146C348 144 348 141 347 141C347 140 343 142 339 145C328 151 324 151 315 147C307 144 306 143 310 141L312 140L309 138C306 137 304 134 306 133C307 132 337 119 340 118L342 117L340 112C339 109 337 103 335 98C328 83 330 75 338 77C354 81 360 87 362 100C363 110 363 110 368 108C378 104 385 103 392 104C395 104 398 104 398 104C398 104 397 100 395 96C390 81 392 63 399 63C406 63 410 67 411 75C413 100 413 107 410 108C410 108 409 110 409 112C409 120 407 122 404 116C402 108 401 107 397 111C395 113 389 117 383 120C378 123 373 126 371 127L369 128L371 136C372 141 373 145 374 145C374 145 377 144 381 142C391 138 399 135 400 136C400 137 402 137 405 136C412 134 414 134 415 135C415 136 417 137 420 136C425 136 425 136 424 137C423 138 423 139 424 139C428 139 412 149 388 161C380 166 380 166 380 169C380 171 385 191 391 210C391 213 389 212 388 209C386 204 386 207 388 214C392 227 393 231 392 231C391 232 392 236 394 245C395 248 392 247 389 243ZM437 187C437 186 436 185 435 185C428 185 422 169 426 162C428 160 433 160 437 162C440 163 442 164 443 164C446 165 446 181 444 182C443 183 442 184 442 185C441 188 438 189 437 187ZM466 181C461 177 459 172 460 165L460 159L464 160C474 161 476 163 478 172C478 175 478 176 476 177C475 178 473 179 473 181C472 184 470 184 466 181ZM497 178C491 174 489 170 490 164L490 160L497 160C505 161 506 162 508 165C510 169 509 171 506 176C503 181 502 181 497 178ZM426 113C425 109 424 105 423 102L422 98L422 102C421 104 420 106 420 106C419 106 416 76 416 71C416 64 433 64 435 70C436 71 436 78 436 86C435 98 435 99 432 105C430 108 429 112 429 113C429 119 427 119 426 113ZM293 117C292 115 292 112 291 103C290 94 288 88 288 94C288 98 286 98 285 95C285 93 285 83 284 73C284 54 284 53 285 51C288 49 292 50 296 52C297 54 299 55 300 55C304 55 306 65 304 83C302 96 302 97 300 97C299 97 298 98 298 100C298 104 293 120 293 117ZM181 86C180 85 178 80 176 77C173 70 172 70 172 73C171 82 167 68 163 40C161 28 161 17 163 18C164 18 165 17 165 16C166 14 166 14 167 15C169 16 169 16 169 14C170 11 175 12 178 15C180 18 181 19 183 18C188 18 189 20 190 50C190 64 190 65 189 64C188 62 187 61 187 59C187 58 187 57 186 57C185 57 185 59 185 62C186 64 186 69 185 72C184 75 184 80 184 82C183 88 183 89 181 86Z"],"zubaan":[520,237,"M12 224C13 223 16 218 19 213C25 203 26 200 24 203C21 206 21 204 25 199C27 196 31 190 33 186C35 181 39 175 41 172C43 168 46 164 47 163C48 161 48 160 49 161C49 162 50 161 51 159C52 158 53 157 53 156C52 156 52 156 52 157C52 157 52 158 51 158C50 158 55 149 63 136C66 132 70 126 72 124C73 121 80 110 87 100C101 78 101 79 97 81C82 88 61 102 52 111C43 119 41 119 31 116C24 114 12 102 13 100C14 99 14 98 14 97C12 96 16 91 19 89C21 89 24 86 26 85C31 81 33 81 30 85C29 86 28 87 28 88C29 88 38 84 56 76C65 72 80 65 90 61C105 54 109 52 113 49C118 43 122 42 126 45C127 46 130 48 133 49C137 51 146 65 145 70C144 73 138 79 132 83C129 85 123 92 119 98C112 106 100 122 93 129C92 131 94 132 107 141C144 165 145 167 146 180C146 191 142 195 134 195C127 195 124 193 103 168C97 161 89 152 87 150L82 144L79 148C78 149 74 155 69 161C65 167 61 173 60 174C59 175 57 177 56 178C56 180 54 181 54 180C54 180 53 180 52 181C52 182 52 182 53 182C55 180 54 183 51 186C49 188 49 188 50 186C52 183 52 182 51 182C49 184 50 182 53 178C55 175 57 173 57 174C58 174 58 174 58 173C57 173 58 171 59 169C61 165 62 164 62 164C61 164 50 179 45 187C44 189 40 193 37 197C34 200 30 204 28 206C26 209 24 211 22 213C21 214 19 217 17 220C13 225 10 228 12 224ZM153 206C155 196 155 194 154 196C150 203 157 162 163 135C168 114 169 106 168 100C167 97 167 97 169 96C171 96 172 95 172 95C172 93 178 94 181 96C183 98 186 100 188 102C194 105 196 110 194 115C190 130 180 155 179 155C177 154 175 160 177 161C178 162 178 162 177 162C176 162 175 163 174 166C173 168 171 173 170 176C168 180 166 185 165 187C164 189 163 190 163 190C163 189 162 191 161 193C160 198 154 210 153 210C153 210 153 208 153 206ZM407 203C405 201 403 199 403 198C403 197 403 197 402 198C400 200 400 200 399 198C399 196 397 195 396 195C393 195 393 195 399 183C407 167 407 167 412 169C422 173 423 178 419 192C415 207 414 208 407 203ZM267 203C267 203 268 197 269 192C273 178 277 141 276 139C275 139 273 140 271 141C264 145 257 143 251 137C247 132 247 130 253 128C255 127 261 125 265 124C274 120 298 113 300 113C301 113 303 112 304 111C308 106 325 114 325 121C325 123 307 140 300 145C295 149 293 151 293 152C293 160 284 185 282 183C282 183 282 183 282 184C283 184 283 185 282 185C282 185 281 186 280 187C280 188 279 189 278 189C278 189 275 192 273 197C269 204 267 206 267 203ZM441 203C439 203 438 201 430 195L428 193L431 186C437 174 439 171 440 172C441 173 442 173 442 172C443 171 449 174 453 177C457 180 457 182 453 192C449 202 445 205 441 203ZM242 194C239 189 235 180 233 174C229 162 228 162 231 174C236 189 234 187 228 171C223 155 217 139 215 132C205 107 202 88 208 89C210 89 210 88 210 86C210 84 210 83 211 83C211 83 212 82 213 81C214 78 214 78 218 79C223 79 224 81 230 103C243 147 255 198 249 183C247 180 247 181 247 190C248 196 248 201 248 202C249 202 249 203 248 203C248 203 245 199 242 194ZM43 195C43 195 44 193 45 192C46 191 47 189 46 188C46 188 47 186 48 185C50 183 50 183 49 185C48 186 48 187 48 188C48 189 44 196 43 196C43 196 43 196 43 195ZM334 190C332 189 330 187 329 186C328 185 326 182 324 180C319 175 319 170 324 158C327 152 329 151 329 155C329 164 332 162 353 138C359 132 370 120 378 111C387 102 395 93 396 91C398 89 399 88 400 88C401 89 419 69 423 63C424 62 425 62 426 62C426 63 423 68 419 74C415 80 411 86 410 88C408 91 406 95 404 98C402 102 401 103 402 102C407 96 413 90 413 91C413 92 409 99 403 107C398 115 392 123 391 125C391 127 388 131 386 133C385 136 381 142 378 147C375 152 370 160 366 164C362 169 357 177 355 181C349 192 341 196 334 190ZM452 162C452 159 452 159 450 160C448 162 449 160 453 148C461 125 465 112 465 111C464 111 463 114 461 119C453 139 446 155 451 140C451 139 454 131 457 124C463 105 484 53 485 52C486 51 488 51 489 51C491 52 492 51 493 50C495 48 498 49 499 52C500 54 501 55 503 54C506 54 508 56 508 62C508 65 505 71 496 92C489 106 483 118 483 119C483 120 466 154 465 154C464 154 466 147 468 144C470 140 473 132 472 132C472 132 470 137 467 142C464 148 460 154 458 157C456 159 454 162 453 163C452 164 452 164 452 162ZM419 158C418 151 421 139 425 124C430 108 431 105 430 106C430 106 428 110 426 115C425 120 423 126 421 129C420 132 419 134 419 135C419 135 419 136 418 137C417 137 417 136 417 134C420 124 449 35 451 30C452 28 457 27 457 29C457 30 458 29 460 27C464 23 466 24 467 29C468 32 469 32 472 32C479 31 478 40 467 65C462 75 458 87 456 92C454 96 452 102 451 105C449 108 446 115 444 120C442 126 439 132 437 134C436 135 435 137 435 138C435 138 434 139 433 139C433 140 431 142 430 143C429 146 428 147 428 146C427 145 427 145 428 147C428 148 428 149 427 149C427 148 425 151 423 154C420 161 419 162 419 158ZM295 135C297 131 299 128 299 127C298 127 279 136 279 137C279 138 280 138 281 138C283 138 289 141 291 142C291 142 293 139 295 135ZM361 106C359 105 355 103 354 102C351 101 347 100 349 102C353 105 346 103 339 99C322 90 315 84 318 79C318 78 319 75 319 72C319 69 319 68 321 67C322 67 323 66 323 65C323 64 323 64 324 64C329 64 334 65 335 66C339 68 357 88 356 89C356 89 357 92 361 98C369 109 369 109 361 106ZM238 101C233 95 231 83 231 66C232 53 231 53 241 57C249 60 251 63 251 70C250 73 250 80 249 85C248 93 248 95 245 99C242 104 241 104 238 101ZM260 101C259 100 259 97 259 96C259 94 258 93 257 92C255 91 254 84 254 64L254 51L258 51C261 50 264 51 268 53C275 56 276 57 275 66C273 77 268 99 267 96C267 93 265 94 263 99C262 103 261 104 260 101ZM400 90C400 88 397 91 395 95L393 98L396 94C398 92 400 90 400 90ZM156 82C155 80 154 80 154 81C154 84 152 83 151 79C148 73 145 59 144 49C143 44 142 37 142 33C141 27 141 25 142 24C142 23 143 21 143 20C143 17 144 15 146 17C147 17 148 17 149 17C150 17 151 18 151 19C152 20 155 22 158 23C165 26 165 25 165 55C165 76 164 77 163 79C162 79 161 81 161 82C160 85 159 85 156 82ZM179 76C179 73 178 69 177 65C176 58 175 57 175 63C175 65 175 67 175 67C172 67 169 17 172 14C173 14 174 13 175 12C177 10 182 12 188 15C193 18 193 18 193 22C193 30 191 49 190 50C189 52 188 55 188 57C187 63 186 65 185 65C185 64 184 67 183 70C181 79 180 80 179 76Z"]};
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
