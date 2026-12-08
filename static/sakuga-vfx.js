/* VietSub Studio Full Sakuga + Aura Clash + Rubber Hose VFX Engine (100% Offline).
 * Adapted and ported to Vanilla Canvas 2D / WAAPI from:
 * - Sakuga VFX (springs, cel-shaded puffs, bursts, slashes, shards, splash crowns,
 *   smoke donuts, speedlines, ticks, wobbles, glints, traced manga SFX lettering):
 *   https://github.com/finktheartist/sakuga-vfx (MIT License, Justin Finkelman)
 * - Aura Clash UI (2-frame B&W polar impact frames, refractive shockwaves,
 *   stepped-leader fractal lightning bolts, crescent ribbons, hex crystal shatter,
 *   anticipation compression rings, motion-stretched sparks & debris):
 *   https://github.com/finktheartist/aura-clash-ui (MIT License, Justin Finkelman)
 * - Rubber Hose UI (damped ring spring physics & volume-preserving squash-and-stretch):
 *   https://github.com/finktheartist/rubber-hose-ui (MIT License, Justin Finkelman)
 * Full licenses: /static/sakuga-LICENSE.txt.
 *
 * Performance & safety invariants:
 * - Single shared lazy Canvas 2D overlay (pointer-events: none, aria-hidden="true").
 * - Auto-stops requestAnimationFrame when idle (0% idle CPU/GPU).
 * - Zero timers, polling, or DOM observers (no setInterval/setTimeout/MutationObserver/ResizeObserver).
 * - Strict bounds on effects/motions/WAAPI animations; respects prefers-reduced-motion.
 */
(() => {
    'use strict';
    const TAU = Math.PI * 2, MAX_EFFECTS = 48, MAX_MOTIONS = 24, MAX_ANIMATIONS = 16;
    const INTENSITIES = new Set(['full', 'balanced', 'minimal']);
    const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
    const lerp = (a, b, t) => a + (b - a) * t;
    const out = t => 1 - (1 - t) ** 3;
    const inn = t => t * t * t;
    const back = t => 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2;
    const rnd = (a = 1, b) => (b === undefined ? Math.random() * a : a + Math.random() * (b - a));
    const rubberRing = (k, life = 14, w = .95, d = 3.4) => (k < 0 || k > life ? 0 : Math.exp(-k / d) * Math.cos(k * w));
    const controls = 'button, [role="button"], [role="tab"], [data-pitch-preset], [data-editor-preset], [data-vfx], summary';
    const excluded = '[data-vfx="off"], [data-editor-handle], .crop-handle, [role="separator"], #settings-backdrop';
    const auraTargets = '.btn-primary, .source-load-btn, .source-card, .queue-item, .workspace-tab, .inspector-tab, .settings-tab, .vfx-tier-card, .handoff-card, .editor-option-section, .local-source-copy, .source-session-row';
    const palette = {
        fill: '#ffffff', shade: '#4c8bf5', line: '#07090f', accent: '#3df5a5',
        coral: '#ff5268', gold: '#ffd447', cyan: '#38e8ff', violet: '#b47cff', magenta: '#ff4fd8',
    };
    // Traced manga sound-effect vector paths from Sakuga VFX (MIT, Justin Finkelman): [width, height, SVG path].
    const WORDS = {
        don: [520, 297, 'M3 290C4 287 6 283 7 281C9 277 18 252 19 248C20 246 19 246 15 250C13 253 11 255 11 254C12 253 15 242 19 230C24 218 30 195 34 180C38 165 43 144 46 133C49 122 51 113 51 113C50 113 50 110 51 107C52 104 52 98 52 94C53 86 57 69 63 54C69 41 69 40 70 41C71 42 72 42 74 40L76 38L75 40C75 43 76 42 85 34C90 28 94 24 95 24C95 24 94 27 92 30C87 40 88 40 100 28C106 22 111 18 111 18C111 18 110 20 109 22C107 28 108 28 114 23C123 15 124 15 122 19C120 21 120 22 121 21C124 20 132 14 136 10C141 5 141 5 136 14C132 23 132 23 135 23C136 22 136 22 135 24C133 29 131 36 132 36C132 36 133 35 135 34C136 32 138 31 138 31C138 31 136 39 132 48C123 71 97 147 98 148C98 148 101 147 105 145C108 144 116 141 122 138C128 136 141 131 150 128C179 117 232 98 234 98C235 98 233 101 229 104C226 108 223 111 223 111C224 111 222 114 219 117C213 124 213 124 216 123C218 123 218 124 214 128C209 133 205 139 204 142C203 143 203 143 205 142C208 140 208 141 204 147C201 150 200 152 201 152C204 151 203 152 197 159C193 163 192 166 194 166C196 166 192 169 182 173C176 175 172 177 170 176C169 176 166 177 163 178C157 180 144 185 143 185C143 185 143 184 144 184C144 183 144 183 143 183C142 183 137 185 132 186C122 189 99 198 90 201L85 204L80 216C73 232 61 258 59 261C57 263 57 263 58 258L58 252L55 255C54 256 52 259 51 260C50 261 49 262 50 261C51 258 48 261 43 267C37 274 36 274 39 268C40 265 41 262 41 262C41 261 36 266 29 273C23 280 18 285 17 285C17 284 18 282 19 279C23 271 22 272 14 281C10 286 5 291 4 292L1 296L3 290ZM223 274C222 274 221 273 220 273C219 273 218 272 218 271C218 266 214 260 212 260C211 261 210 260 210 258C208 251 208 247 208 247C208 246 208 246 207 246C207 246 206 243 207 239C207 234 207 232 206 232C205 233 205 232 206 227C207 225 210 222 214 218C222 213 223 212 220 217C218 221 220 220 233 211C244 203 247 201 243 205C242 207 241 208 241 208C242 210 296 172 333 144C343 137 352 131 353 130C356 129 382 110 397 98C403 94 408 90 408 90C408 91 403 99 397 107C393 112 393 116 396 111C397 111 398 110 398 110C398 111 394 116 390 122C379 135 379 136 382 134C384 133 384 133 383 134C379 140 373 148 372 149C371 151 371 151 381 143C385 140 388 138 389 138C389 138 386 142 382 147C378 151 375 155 375 156C377 158 353 182 344 189C342 191 332 199 323 206C304 222 280 241 277 242C276 242 273 244 269 247C259 255 226 276 225 276C225 276 224 275 223 274ZM373 264C372 264 372 263 372 262C372 261 371 259 370 259C369 257 369 257 370 252C373 244 372 243 370 246C366 249 366 248 369 243C373 237 378 226 378 225C378 222 386 217 398 211C411 204 415 202 413 204C412 205 412 206 412 207C413 207 429 203 432 202C434 201 435 200 429 212C425 222 425 222 432 217C436 214 436 214 428 226C424 231 420 238 418 242L414 249L403 255C397 258 391 261 389 263C384 266 384 266 385 263C385 261 383 261 378 264C375 265 374 265 373 264ZM392 199C392 196 438 54 441 46C444 41 453 28 458 23C463 18 463 18 462 21C461 23 460 25 459 27L458 29L461 27C462 26 467 22 470 19C477 13 477 13 473 21C471 24 470 27 470 27C471 27 476 24 483 20C496 12 497 11 495 14C491 17 494 16 505 9C512 5 517 2 517 2C518 2 515 6 512 10C507 17 500 29 502 29C502 29 504 28 506 26C509 25 511 23 512 23C514 22 514 21 507 32C499 44 497 49 502 44C505 41 504 44 498 55C488 70 483 79 477 92C473 98 470 103 470 104C467 107 455 132 456 131C460 128 459 131 450 145C446 153 438 166 434 174C425 190 425 191 426 184L426 179L420 184C416 188 412 191 411 193C409 196 408 194 410 189C411 185 410 185 405 191C403 193 401 195 401 194C402 191 401 192 396 196C394 199 392 200 392 199ZM226 147C228 140 228 140 226 141C225 141 225 140 227 136C232 128 235 122 234 121C234 120 235 118 237 115C245 103 245 103 242 104C241 105 241 104 244 102C250 96 260 88 264 87C268 86 282 87 281 88C281 89 283 89 285 89C287 89 289 90 289 90C289 91 294 92 299 94C304 95 309 96 309 97C310 98 319 102 325 102C331 103 331 103 326 108C325 110 323 113 323 113C323 114 320 118 316 121C312 125 309 129 309 129C310 129 307 132 304 136L299 142L290 142C279 141 265 142 245 148C235 150 226 152 225 153L223 153L226 147ZM133 121C133 103 157 28 160 39C160 41 161 41 166 35C173 28 174 28 173 32C171 36 172 36 180 32C184 30 188 28 188 29C189 29 192 28 195 26C201 22 202 22 199 29C197 31 196 36 195 39C192 46 167 99 165 101C164 102 164 102 164 100C164 99 163 100 158 104C153 109 153 109 153 107L153 104L149 107C147 108 143 112 139 116C136 120 133 122 133 121ZM180 104C180 97 192 64 203 43C210 29 220 16 218 22L218 25L225 21C231 16 233 15 231 18C226 25 230 23 245 13C251 10 255 7 255 8C255 8 253 12 251 15C246 22 245 25 248 22C251 20 250 22 246 30C241 38 240 39 243 38C245 37 245 36 228 62C212 85 208 91 209 87C209 85 208 84 207 86C206 86 204 88 202 90L198 93L199 90C200 87 198 88 188 98C184 102 180 105 180 104Z'],
        kachi: [520, 295, 'M28 292C28 290 53 225 68 186C72 175 75 167 75 167C73 167 30 186 15 193C8 196 2 199 1 199C1 198 25 138 26 137C26 136 41 132 59 127C76 122 91 118 92 118C92 117 97 103 102 85C108 68 113 53 114 53C114 52 118 51 122 51C126 50 138 48 147 46C157 45 166 43 166 44C168 45 167 49 156 74C149 89 144 101 144 102C144 103 171 94 195 86C218 78 216 78 220 84C221 87 224 92 227 96L231 102L221 122C208 150 203 160 188 196C163 260 160 265 148 265C143 265 139 262 125 247C114 235 111 231 102 228C97 226 97 226 111 223C117 223 125 221 130 220L139 218L141 213C143 208 168 136 168 135C167 135 157 138 145 142L124 149L108 180C90 219 84 232 82 236C80 241 79 243 73 246C70 248 60 259 49 270C26 295 28 294 28 292ZM258 263C258 261 271 217 281 187C287 168 292 152 292 151C291 151 235 175 220 183C214 186 210 188 209 188C209 187 217 151 219 145C220 142 221 142 262 126C285 117 304 110 304 110C304 109 310 81 310 80C309 80 289 89 263 101C252 106 244 110 243 110C243 109 245 106 247 102C252 92 252 92 245 92C242 92 239 92 239 92C240 88 378 1 383 1C384 1 383 3 382 5C379 10 379 11 384 15C387 17 387 18 387 20C386 25 388 28 395 35L402 42L399 43C396 44 358 60 357 60C357 61 347 94 347 95C347 96 359 92 373 87C403 77 428 69 429 69C429 69 425 75 419 82C413 89 406 98 403 101C398 109 401 108 362 124C348 129 336 134 336 134C336 135 333 141 330 150C307 205 308 203 301 210C297 214 292 221 288 226C273 245 258 264 258 263ZM427 204C427 199 485 90 490 84C491 84 494 84 500 85C505 86 512 87 514 87C517 88 519 89 520 90C520 90 510 105 497 124L475 156L451 180C438 194 427 204 427 204ZM406 136C407 124 408 114 408 113C409 112 433 98 435 98C436 98 437 96 432 121L427 143L417 150C412 155 407 158 406 158C406 158 406 148 406 136ZM439 135C440 124 445 90 445 89C447 88 469 80 470 81C470 81 468 91 465 103L460 124L450 134C445 139 440 143 440 143C439 143 439 140 439 135Z'],
        pon: [520, 297, 'M323 296C302 290 292 271 300 254C305 244 313 239 330 234C383 222 420 197 456 149C473 126 477 123 490 123C502 123 515 131 518 142C527 165 495 216 452 248C410 280 348 303 323 296ZM154 295C141 292 137 288 134 273C132 265 125 222 120 190C116 160 116 163 113 164C112 164 99 168 85 172C41 186 32 187 19 183C4 179-3 162 2 147C10 127 29 118 84 107C96 104 107 102 107 101C107 101 106 98 105 94C99 74 97 61 101 53C107 40 128 29 147 29C169 29 177 40 177 73C177 83 177 88 178 88C179 88 185 86 193 84L207 81L204 76C191 56 197 29 217 14C242-4 271-4 289 15C314 42 302 84 266 96L260 98L260 105C259 125 245 133 191 145C180 148 180 147 182 159C186 175 192 223 194 242C197 276 193 286 175 293C169 295 157 296 154 295ZM42 292C26 286 21 269 27 246C35 221 50 196 62 189C69 185 86 185 93 189C109 197 110 213 97 249C85 281 74 292 55 293C48 293 44 293 42 292ZM240 251C227 246 218 234 203 204C192 183 192 175 203 165C220 149 242 154 266 178C284 196 288 209 282 227C276 243 253 256 240 251ZM366 172C350 167 309 151 303 147C289 136 289 116 303 100C316 85 333 83 360 94C389 106 404 122 404 138C404 160 386 177 366 172ZM256 63C268 57 270 40 258 34C244 26 226 43 234 56C238 64 248 67 256 63Z'],
        shu: [520, 266, 'M8 258C11 255 14 252 14 251C14 251 15 250 16 249C17 248 19 244 19 242C19 242 20 241 20 240C22 237 22 236 19 238C16 239 16 238 21 234C25 231 26 229 26 227C26 226 27 225 27 224C28 223 29 222 28 222C28 221 60 197 61 198C62 198 86 181 120 157C144 140 146 138 171 118C216 81 246 58 270 42C277 37 277 37 256 58C235 78 217 98 182 138C139 187 131 194 76 230C56 242 57 242 63 236C66 233 68 230 68 230C67 230 67 230 51 240C45 244 38 249 36 250L32 252L36 247L42 242L37 245C35 246 31 249 28 250C24 253 22 254 24 252C24 251 24 251 23 252C22 252 17 255 12 258L2 264L8 258ZM192 189C192 188 194 187 197 185C202 182 203 180 200 181C199 182 202 179 206 175C210 171 213 168 212 168C211 168 211 168 212 166C216 161 216 160 213 161C211 162 209 162 209 162C209 161 217 156 218 156C218 156 220 155 222 153C227 149 250 140 277 132C287 129 290 128 291 127C291 125 294 118 298 109C301 101 304 94 304 93C304 93 291 99 276 106C261 113 247 119 244 120L240 122L242 120C243 118 244 117 244 116C244 116 245 115 246 114C246 113 247 112 247 111C246 111 247 109 247 108C249 106 248 103 246 103C245 104 246 102 248 100C253 94 253 94 249 94C247 95 245 95 245 95C245 94 257 88 258 88C258 89 262 87 266 86C282 78 340 57 341 58C341 59 340 60 338 62C335 67 336 67 344 64C347 63 349 62 350 62C350 62 346 68 342 74C333 88 313 122 314 123C314 123 325 121 336 118C361 111 367 110 366 111C366 112 365 112 364 112C363 112 363 112 364 113C365 114 366 115 365 115C365 116 368 116 373 116L380 115L376 117C373 118 360 123 348 127C336 132 323 136 321 138C319 139 300 146 280 154C259 162 233 172 222 177C192 189 192 189 192 189ZM379 158C380 157 386 149 392 141C411 116 432 84 453 48C463 32 471 22 472 22C472 23 475 22 477 20C480 18 482 17 483 17C483 17 487 15 492 13C497 11 501 9 502 9C503 10 513 5 516 3C526-6 468 68 451 84C441 95 413 124 392 146C384 154 378 160 379 158Z'],
        zuza: [520, 287, 'M3 282C6 279 27 251 63 203C78 183 99 155 109 141C119 128 128 115 129 113C130 111 131 110 131 110C130 108 61 142 35 157C28 161 22 164 22 164C22 163 23 161 25 158C31 146 40 118 40 112C40 111 39 109 38 108C38 107 37 106 37 106C37 105 48 101 67 94C82 89 92 85 155 61C177 53 195 46 195 46C195 46 195 52 193 60C192 67 190 79 189 85L188 97L166 126C153 142 143 155 143 156C143 156 148 159 154 162C172 171 213 194 215 196C215 197 213 199 211 202C203 210 189 236 189 241C189 242 189 243 188 243C188 243 152 217 132 201L119 191L101 207C79 226 53 248 52 248C52 248 52 247 53 247C53 246 54 245 54 245C54 244 52 245 26 266C16 275 6 282 4 283L2 285L3 282ZM287 256C297 230 308 203 314 189C326 161 340 127 340 126C339 126 307 137 306 138C306 138 303 147 299 158L293 176L285 183C281 187 274 193 271 197C268 201 266 204 265 204C265 204 270 173 273 154C273 151 273 148 273 148C270 148 223 167 211 173C203 177 202 177 205 171C207 167 217 136 217 134C217 133 216 131 216 130C214 128 214 128 247 119C265 114 280 110 280 110C280 109 281 102 283 93C290 64 289 66 295 63C303 59 336 45 336 45C337 45 334 52 330 61C322 81 316 99 316 100C317 100 325 98 334 95L351 90L356 77C363 57 368 44 370 42C372 39 412 20 413 21C413 22 411 28 408 35C400 52 391 78 391 79C391 80 395 80 407 77C416 75 428 72 434 71L445 68L443 71C417 103 415 105 410 106C407 107 399 109 393 111L381 114L372 136C354 181 351 186 344 194C340 197 333 205 328 212C323 218 311 231 302 242C293 252 286 261 285 261C285 261 286 259 287 256Z'],
    };

    class Spring {
        constructor(x = 1, k = 420, d = 23) { this.x = x; this.to = x; this.v = 0; this.k = k; this.d = d; }
        step(dt) {
            if (!(dt > 0)) return this.x;
            const count = Math.ceil(dt / .008), h = dt / count;
            for (let n = 0; n < count; n++) {
                this.v += (-this.k * (this.x - this.to) - this.d * this.v) * h;
                this.x += this.v * h;
            }
            return this.x;
        }
        get settled() { return Math.abs(this.x - this.to) < .001 && Math.abs(this.v) < .01; }
    }

    let enabled = false, intensity = 'full', initialized = false, media = null, canvas = null, ctx = null, canvasFailed = false;
    let raf = 0, last = 0, dpr = 1, held = null, lifecycle = 0, auraHover = null;
    const effects = [], motions = new Map(), animations = new Map(), jobs = new Map(), completions = new Map();
    const listeners = [], tabs = new Map(), tabButtons = new Map(), signals = new Set(), bakedWords = new Map();
    let springs = new WeakMap(), revealed = new WeakMap(), smoked = new WeakMap();
    const active = () => initialized && enabled && !media?.matches && !document.hidden;
    const isFull = () => intensity === 'full';
    const isMinimal = () => intensity === 'minimal';
    const $ = id => typeof id === 'string' ? document.getElementById(id) : id;

    function visible(el) {
        if (!el || el.isConnected === false || el.hidden || el.inert) return false;
        return !el.closest?.('[hidden], [inert]');
    }
    function usable(el) {
        return visible(el) && !el.disabled && el.getAttribute?.('aria-disabled') !== 'true' &&
            !el.matches?.(':disabled') && !el.closest?.(excluded);
    }
    function point(target) {
        const el = $(target);
        if (!el) return null;
        if (!el.getBoundingClientRect) {
            if (!Number.isFinite(el.x) || !Number.isFinite(el.y)) return null;
            return {x: el.x, y: el.y, w: Number.isFinite(el.w) ? Math.max(0, el.w) : 0, h: Number.isFinite(el.h) ? Math.max(0, el.h) : 0};
        }
        if (!visible(el)) return null;
        const r = el.getBoundingClientRect();
        if (![r.left, r.top, r.width, r.height].every(Number.isFinite) || r.width <= 0 || r.height <= 0) return null;
        if (r.left + r.width < 0 || r.top + r.height < 0 || r.left > window.innerWidth || r.top > window.innerHeight) return null;
        return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height};
    }
    function resize() {
        if (!canvas) return;
        const w = Math.max(1, window.innerWidth), h = Math.max(1, window.innerHeight);
        // Cap both density and total backing pixels on large desktop/WebView monitors.
        dpr = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(8294400 / (w * h)));
        canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    }
    function ensureCanvas() {
        if (canvas) return Boolean(ctx);
        if (canvasFailed) return false;
        const node = document.createElement('canvas');
        try { ctx = node.getContext('2d'); } catch (_) { ctx = null; }
        if (!ctx) { canvasFailed = true; return false; }
        canvas = node; canvas.className = 'sakuga-fx';
        canvas.setAttribute('aria-hidden', 'true');
        Object.assign(canvas.style, {position: 'fixed', inset: '0', width: '100%', height: '100%', pointerEvents: 'none', zIndex: '9999'});
        document.body.appendChild(canvas); resize();
        return true;
    }
    function start() {
        if (!raf && active()) { last = performance.now(); raf = requestAnimationFrame(frame); }
    }
    function add(life, draw, delay = 0) {
        if (!active() || effects.length >= MAX_EFFECTS || !ensureCanvas()) return;
        effects.push({life, t: -Math.max(0, delay), draw}); canvas.hidden = false; start();
    }
    function restore(el, spring) {
        if (el.style.transform === spring.applied) el.style.transform = spring.original;
        spring.x = spring.to = 1; spring.v = 0;
        springs.delete(el); motions.delete(el);
    }
    function cancelAnimation(el) {
        const animation = animations.get(el);
        if (!animation) return;
        animations.delete(el); animation.onfinish = animation.oncancel = null;
        animation.cancel();
    }
    function clearAuraHover() {
        if (!auraHover) return;
        if (auraHover.dataset) delete auraHover.dataset.auraHot;
        auraHover = null;
    }
    function stop() {
        if (raf) cancelAnimationFrame(raf);
        raf = 0; effects.length = 0;
        for (const [el, spring] of motions) restore(el, spring);
        if (held) {
            const spring = springs.get(held);
            if (spring) restore(held, spring);
            held = null;
        }
        clearAuraHover();
        for (const el of animations.keys()) cancelAnimation(el);
        for (const el of signals) delete el.dataset.vfxStep;
        signals.clear();
        if (ctx) { ctx.clearRect(0, 0, canvas.width / dpr, canvas.height / dpr); canvas.hidden = true; }
    }
    function frame(now) {
        raf = 0;
        if (!active()) { stop(); return; }
        const elapsed = Math.max(0, (now - last) / 1000), dt = Math.min(elapsed, .034); last = now;
        const wide = isFull() ? .58 : isMinimal() ? .24 : .38;
        for (const [el, spring] of motions) {
            if (el.isConnected === false) { restore(el, spring); if (held === el) held = null; continue; }
            if ((el.style.transform || '') !== spring.applied && (el.style.transform || '') !== spring.original) {
                motions.delete(el); springs.delete(el); if (held === el) held = null; continue;
            }
            spring.age += elapsed;
            const y = spring.step(dt);
            const sx = 1 + (1 - y) * wide;
            el.style.transform = `${spring.original && spring.original !== 'none' ? spring.original + ' ' : ''}scale(${sx}, ${y})`;
            spring.applied = el.style.transform;
            if (spring.settled || spring.age >= .8) {
                spring.x = spring.to; spring.v = 0;
                if (spring.to === 1) restore(el, spring);
                else motions.delete(el);
            }
        }
        if (ctx) {
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            ctx.clearRect(0, 0, canvas.width / dpr, canvas.height / dpr);
            ctx.lineJoin = ctx.lineCap = 'round';
            for (let i = effects.length - 1; i >= 0; i--) {
                const fx = effects[i]; fx.t += elapsed;
                if (fx.t < 0) continue;
                if (fx.t >= fx.life) { effects.splice(i, 1); continue; }
                ctx.save(); fx.draw(fx.t / fx.life, fx.t); ctx.restore();
            }
        }
        if (motions.size || effects.length) raf = requestAnimationFrame(frame);
        else if (ctx) { ctx.clearRect(0, 0, canvas.width / dpr, canvas.height / dpr); canvas.hidden = true; }
    }
    function springTo(el, target, kick = false) {
        if (!active() || !usable(el)) return;
        let spring = springs.get(el);
        if (!spring) {
            if (motions.size >= MAX_MOTIONS) return;
            const k = isFull() ? 490 : isMinimal() ? 380 : 420;
            const d = isFull() ? 16 : isMinimal() ? 27 : 22;
            spring = new Spring(1, k, d); spring.original = el.style.transform || ''; spring.applied = spring.original;
            springs.set(el, spring);
        }
        spring.to = target; spring.age = 0;
        if (kick) {
            spring.x = isFull() ? .89 : isMinimal() ? .982 : .955;
            spring.v = isFull() ? 1.72 : isMinimal() ? .48 : .92;
        }
        motions.set(el, spring); start();
    }

    // =========================================================================
    // DRAWING HELPERS (Sakuga 2-tone cel + Aura Clash additive plasma)
    // =========================================================================
    const hasPath2D = () => typeof Path2D === 'function';
    const hasEllipse = () => typeof ctx?.ellipse === 'function';
    const hasScale = () => typeof ctx?.scale === 'function';
    const hasClip = () => typeof ctx?.clip === 'function';
    const setAdditive = () => { if (ctx && 'globalCompositeOperation' in ctx) ctx.globalCompositeOperation = 'lighter'; };
    const fullBoost = (fullVal, balVal, minVal = balVal) => (isFull() ? fullVal : isMinimal() ? minVal : balVal);

    function drawStar(x, y, radius, spikes, rotation, inner, jitter) {
        ctx.beginPath();
        for (let i = 0; i < spikes * 2; i++) {
            const angle = rotation + i * Math.PI / spikes;
            const j = jitter ? jitter[i % jitter.length] : 1;
            const r = radius * (i % 2 ? inner * j : j);
            const px = x + Math.cos(angle) * r, py = y + Math.sin(angle) * r;
            if (!i) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        ctx.closePath();
    }
    function drawStar4(x, y, rLong, rShort, rot = 0) {
        ctx.save();
        ctx.translate(x, y); ctx.rotate(rot);
        ctx.beginPath();
        ctx.moveTo(0, -rLong);
        ctx.quadraticCurveTo(0, 0, rShort, 0);
        ctx.quadraticCurveTo(0, 0, 0, rLong);
        ctx.quadraticCurveTo(0, 0, -rShort, 0);
        ctx.quadraticCurveTo(0, 0, 0, -rLong);
        ctx.closePath();
        ctx.restore();
    }
    function drawRingStroke(x, y, r0, r1, k, {color = palette.shade, outerColor = palette.cyan, width = 6, aspect = 1, tilt = 0} = {}) {
        const s = out(k), r = lerp(r0, r1, s), boost = fullBoost(1.38, .92, .7);
        const lw = Math.max(.8, width * boost * (1 - k * .84)), a = (1 - k * k) * fullBoost(1, .76, .55);
        ctx.save();
        ctx.translate(x, y);
        if (tilt) ctx.rotate(tilt);
        if (aspect !== 1 && hasScale()) ctx.scale(1, aspect);
        setAdditive();
        ctx.beginPath();
        ctx.arc(0, 0, Math.max(.5, r), 0, TAU);
        ctx.strokeStyle = outerColor; ctx.globalAlpha = a * .52; ctx.lineWidth = lw * 2.5; ctx.stroke();
        ctx.strokeStyle = color; ctx.globalAlpha = a * .95; ctx.lineWidth = lw; ctx.stroke();
        ctx.strokeStyle = '#ffffff'; ctx.globalAlpha = a; ctx.lineWidth = Math.max(.9, lw * .42); ctx.stroke();
        ctx.restore();
    }
    function drawBurstCore(x, y, r, k, rotation, pins, jitter, withRing) {
        const scaleMult = fullBoost(1.42, .95, .7);
        const radius = r * scaleMult * out(clamp(k / .34));
        const hollow = 1 + inn(clamp((k - .34) / .66)) * 1.18;
        const r0 = radius * .54 * Math.min(1.85, hollow);
        const alpha = fullBoost(1, .8, .45) * (1 - k * .78);
        // Accent needles (Sakuga electric gold/magenta pins)
        if (!isMinimal()) {
            ctx.save(); setAdditive(); ctx.globalAlpha = alpha;
            for (let idx = 0; idx < pins.length; idx++) {
                const n = pins[idx], l = radius * n.l * fullBoost(1.22, .95);
                if (l <= r0) continue;
                ctx.fillStyle = isFull() && idx % 3 === 0 ? palette.magenta : idx % 2 === 0 ? palette.gold : palette.cyan;
                ctx.beginPath();
                ctx.moveTo(x + Math.cos(n.a - n.w) * r0, y + Math.sin(n.a - n.w) * r0);
                ctx.lineTo(x + Math.cos(n.a) * l, y + Math.sin(n.a) * l);
                ctx.lineTo(x + Math.cos(n.a + n.w) * r0, y + Math.sin(n.a + n.w) * r0);
                ctx.closePath(); ctx.fill();
            }
            ctx.restore();
        }
        // Cel-shaded shadow-tone jagged starburst
        ctx.globalAlpha = alpha * .96;
        drawStar(x, y, radius * 1.30, 10, rotation + .16, clamp(.36 * hollow, .28, .94), jitter);
        ctx.fillStyle = isFull() ? palette.cyan : palette.shade; ctx.fill();
        ctx.strokeStyle = palette.line; ctx.lineWidth = isFull() ? 2.2 : 1.1; ctx.stroke();
        // Foreground hot white starburst
        drawStar(x, y, radius * .92, 10, rotation, clamp(.28 + k * .56, .26, .92), jitter);
        ctx.fillStyle = '#ffffff'; ctx.fill();
        ctx.strokeStyle = palette.line; ctx.lineWidth = isFull() ? 1.4 : .9; ctx.stroke();
        if (withRing && !isMinimal()) drawRingStroke(x, y, r * .5, r * fullBoost(3.1, 2.2), k, {color: palette.cyan, outerColor: palette.magenta, width: 5.5});
    }
    function drawCrescentRibbon(x, y, length, ang, bend, thick, k, col, midCol) {
        const head = out(clamp(k / .38)), tail = inn(clamp((k - .18) / .82));
        if (head - tail < .015) return;
        const fade = k < .64 ? 1 : 1 - (k - .64) / .36;
        const lenScale = fullBoost(1.38, .96, .75), bendS = bend * fullBoost(1.35, .95, .8), thickS = thick * fullBoost(1.4, .95, .75);
        const L = length * lenScale;
        ctx.save();
        ctx.translate(x, y); ctx.rotate(ang);
        const half = L / 2, xTail = -half + L * tail, xHead = -half + L * head;
        // Outer additive neon aura pass
        if (isFull()) {
            ctx.save(); setAdditive();
            ctx.globalAlpha = fade * .62;
            ctx.beginPath();
            ctx.moveTo(xTail, 4);
            ctx.quadraticCurveTo(0, bendS * 1.24, xHead, -2);
            ctx.quadraticCurveTo(0, bendS * .24, xTail, 4);
            ctx.fillStyle = midCol; ctx.fill();
            ctx.restore();
        }
        // Core crescent ribbon with crisp cel outline
        ctx.globalAlpha = fade * fullBoost(1, .86, .5);
        ctx.beginPath();
        ctx.moveTo(xTail, 3.2);
        ctx.quadraticCurveTo(0, bendS, xHead, -1.2);
        ctx.quadraticCurveTo(0, bendS * .34, xTail, 3.2);
        ctx.fillStyle = col; ctx.fill();
        ctx.strokeStyle = isFull() ? palette.line : '#ffffff'; ctx.lineWidth = isFull() ? 1.8 : 1; ctx.stroke();
        if (!isMinimal()) {
            // Blazing additive plasma core + star glint tip
            ctx.save(); setAdditive();
            ctx.globalAlpha = fade;
            ctx.beginPath();
            ctx.moveTo(lerp(xTail, xHead, .14), 1.6);
            ctx.quadraticCurveTo(0, bendS * .78, xHead, -1);
            ctx.quadraticCurveTo(0, bendS * .52, lerp(xTail, xHead, .14), 1.6);
            ctx.fillStyle = '#ffffff'; ctx.fill();
            ctx.fillStyle = palette.gold;
            drawStar4(xHead, -1.2, thickS * .72 * fade, thickS * .18 * fade, .35); ctx.fill();
            ctx.fillStyle = '#ffffff';
            drawStar4(xHead, -1.2, thickS * .46 * fade, thickS * .12 * fade, .35); ctx.fill();
            ctx.restore();
        }
        ctx.restore();
    }
    function buildFractalBolt(x1, y1, x2, y2, jag = .22, maxBranches = 4) {
        const L = Math.hypot(x2 - x1, y2 - y1) || 1, branches = [];
        let branchCount = 0;
        function subdivide(ax, ay, bx, by, disp, depth, pts, level) {
            if (depth <= 0) { pts.push([bx, by]); return; }
            const dx = bx - ax, dy = by - ay, segLen = Math.hypot(dx, dy) || 1;
            const nx = -dy / segLen, ny = dx / segLen;
            const off = (Math.random() - .5) * disp, along = .42 + Math.random() * .16;
            const mx = ax + dx * along + nx * off, my = ay + dy * along + ny * off;
            subdivide(ax, ay, mx, my, disp * .54, depth - 1, pts, level);
            if (level < 2 && depth >= 2 && branchCount < maxBranches && Math.random() < (level === 0 ? .34 : .22)) {
                branchCount++;
                const baseAng = Math.atan2(by - ay, bx - ax);
                const forkAng = baseAng + (Math.random() < .5 ? -1 : 1) * rnd(.32, .85);
                const forkLen = segLen * rnd(.5, .95) * (level === 0 ? .82 : .62);
                const bPts = [[mx, my]];
                subdivide(mx, my, mx + Math.cos(forkAng) * forkLen, my + Math.sin(forkAng) * forkLen, disp * .56, Math.max(2, depth - 1), bPts, level + 1);
                branches.push({pts: bPts, level: level + 1});
            }
            subdivide(mx, my, bx, by, disp * .54, depth - 1, pts, level);
        }
        const main = [[x1, y1]];
        subdivide(x1, y1, x2, y2, L * jag, 4, main, 0);
        return [{pts: main, level: 0}, ...branches];
    }
    function drawBoltPaths(paths, x1, y1, x2, y2, k, width, midCol, outerCol) {
        const a = k < .15 ? 1 : k < .24 ? .35 : k < .42 ? 1 : k < .56 ? .48 : k < .70 ? .88 : Math.max(0, (1 - (k - .70) / .30) * .82);
        if (a <= .01) return;
        const wBoost = width * fullBoost(1.45, 1, .8);
        ctx.save();
        setAdditive();
        const pass = (color, multW, alphaMult) => {
            ctx.strokeStyle = color;
            for (const {pts, level} of paths) {
                const lvScale = level === 0 ? 1 : level === 1 ? .58 : .36;
                ctx.globalAlpha = clamp(a * alphaMult * (level === 0 ? 1 : .85), 0, 1);
                ctx.lineWidth = Math.max(.7, wBoost * lvScale * multW);
                ctx.beginPath();
                ctx.moveTo(pts[0][0], pts[0][1]);
                for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
                ctx.stroke();
            }
        };
        pass(outerCol, 4.2, .38);
        pass(midCol, 1.85, .92);
        pass('#ffffff', .78, 1);
        if (k < .66) {
            const fs = (1 - k / .66) * a;
            for (const [ax, ay] of [[x1, y1], [x2, y2]]) {
                ctx.globalAlpha = fs * .88; ctx.fillStyle = midCol;
                drawStar4(ax, ay, 13 * fs + 3.5, 3 * fs + 1, .2); ctx.fill();
                ctx.globalAlpha = fs; ctx.fillStyle = '#ffffff';
                drawStar4(ax, ay, 7.5 * fs + 2, 1.6 * fs + .6, .2); ctx.fill();
            }
        }
        ctx.restore();
    }
    function bakeWord(name, fc, oc, glowCol) {
        const spec = WORDS[name];
        if (!spec || !hasPath2D() || typeof ctx?.drawImage !== 'function') return null;
        const key = `${name}:${fc}:${oc}:${glowCol}`;
        if (bakedWords.has(key)) return bakedWords.get(key);
        const [w, h, d] = spec, pad = 34, e = w * .048;
        let off = null, ox = null;
        try {
            off = document.createElement('canvas'); off.width = w + pad * 2; off.height = h + pad * 2;
            ox = off.getContext('2d');
        } catch (_) { return null; }
        if (!ox) return null;
        const p = new Path2D(d);
        ox.translate(pad, pad); ox.lineJoin = 'round';
        // Outer cel neon halo + bold dark manga ink outline + vibrant foreground fill
        ox.strokeStyle = glowCol; ox.lineWidth = e * 3.1; ox.stroke(p);
        ox.strokeStyle = ox.fillStyle = oc; ox.lineWidth = e * 1.9; ox.stroke(p); ox.fill(p);
        ox.fillStyle = fc; ox.fill(p);
        bakedWords.set(key, off);
        return off;
    }
    function drawWordSfx(name, x, y, k, t, size, rot, spring, state) {
        const off = bakeWord(name, '#ffffff', palette.line, name === 'don' ? palette.gold : name === 'kachi' ? palette.cyan : palette.magenta);
        if (!off) return;
        const sc = spring.step(Math.max(0, t - state.lastT)) * (1 - inn(clamp((k - .80) / .20))) * ((size * 1.48) / WORDS[name][0]);
        state.lastT = t;
        if (sc <= .005) return;
        ctx.save();
        ctx.globalAlpha = clamp(1 - inn(clamp((k - .76) / .24)), 0, 1);
        ctx.translate(x + Math.sin(t * 38) * 1.4, y + Math.cos(t * 32) * 1.4);
        ctx.rotate(rot + Math.sin(t * 7) * .035);
        ctx.drawImage(off, -off.width / 2 * sc, -off.height / 2 * sc, off.width * sc, off.height * sc);
        ctx.restore();
    }
    function drawImpactFrameOverlay(x, y, rMax, k, speedLines, rays) {
        const R0 = rMax * fullBoost(1.38, 1, .8);
        if (k < .24) {
            const invert = k < .12, R = R0 * (.84 + .26 * (k / .24));
            ctx.save();
            ctx.translate(x, y);
            if (hasClip()) {
                ctx.beginPath(); ctx.arc(0, 0, R, 0, TAU); ctx.clip();
                ctx.globalAlpha = .94;
                ctx.fillStyle = invert ? '#ffffff' : '#06070c';
                ctx.fillRect(-R, -R, R * 2, R * 2);
                ctx.fillStyle = invert ? '#06070c' : '#ffffff';
                for (const sl of speedLines) {
                    const rIn = R * sl.inR;
                    ctx.beginPath();
                    ctx.moveTo(Math.cos(sl.a - sl.w) * R * 1.08, Math.sin(sl.a - sl.w) * R * 1.08);
                    ctx.lineTo(Math.cos(sl.a) * rIn, Math.sin(sl.a) * rIn);
                    ctx.lineTo(Math.cos(sl.a + sl.w) * R * 1.08, Math.sin(sl.a + sl.w) * R * 1.08);
                    ctx.closePath(); ctx.fill();
                }
            }
            // Electric ring slicing over the impact frame
            setAdditive();
            ctx.globalAlpha = 1;
            ctx.strokeStyle = invert ? palette.magenta : palette.cyan; ctx.lineWidth = 6.2;
            ctx.beginPath(); ctx.arc(0, 0, R * .66, 0, TAU); ctx.stroke();
            ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2.2; ctx.stroke();
            ctx.restore();
            return;
        }
        // Chromatic refractive glass shockwave aftermath (cyan + magenta + gold split)
        const pk = (k - .24) / .76, ease = out(pk), fade = (1 - pk) ** 1.1;
        const bubR = R0 * (.46 + .92 * ease);
        ctx.save();
        ctx.translate(x, y);
        setAdditive();
        const rimW = Math.max(1.4, 8.5 - 6.5 * pk);
        ctx.globalAlpha = fade * .85; ctx.strokeStyle = palette.magenta; ctx.lineWidth = rimW * .9;
        ctx.beginPath(); ctx.arc(3.5 * (1 - pk * .5), 2.2 * (1 - pk * .5), Math.max(2, bubR - 2.5), 0, TAU); ctx.stroke();
        ctx.globalAlpha = fade * .85; ctx.strokeStyle = palette.gold; ctx.lineWidth = rimW * .75;
        ctx.beginPath(); ctx.arc(-3 * (1 - pk * .5), -1.8 * (1 - pk * .5), Math.max(2, bubR + 2), 0, TAU); ctx.stroke();
        ctx.globalAlpha = fade; ctx.strokeStyle = palette.cyan; ctx.lineWidth = rimW;
        ctx.beginPath(); ctx.arc(0, 0, bubR, 0, TAU); ctx.stroke();
        ctx.globalAlpha = fade; ctx.strokeStyle = '#ffffff'; ctx.lineWidth = Math.max(1.1, rimW * .4);
        ctx.beginPath(); ctx.arc(0, 0, bubR - .5, -Math.PI * .84, -Math.PI * .18); ctx.stroke();
        ctx.beginPath(); ctx.arc(0, 0, bubR - .5, Math.PI * .14, Math.PI * .68); ctx.stroke();
        if (pk < .58) {
            const rk = pk / .58;
            for (const r of rays) {
                const r0 = R0 * (.22 + .5 * rk), r1 = R0 * r.len * (.74 + .4 * rk), hw = r.w * (1 - rk * .68);
                ctx.globalAlpha = (1 - rk) * .88; ctx.fillStyle = r.col;
                ctx.beginPath();
                ctx.moveTo(Math.cos(r.a - hw) * r0, Math.sin(r.a - hw) * r0);
                ctx.lineTo(Math.cos(r.a) * r1, Math.sin(r.a) * r1);
                ctx.lineTo(Math.cos(r.a + hw) * r0, Math.sin(r.a + hw) * r0);
                ctx.closePath(); ctx.fill();
            }
        }
        ctx.restore();
    }

    // =========================================================================
    // FULL SAKUGA + AURA CLASH GALLERY PRIMITIVES
    // =========================================================================
    function burst(x, y, r = 16, {delay = 0} = {}) {
        if (![x, y, r].every(Number.isFinite)) return;
        const rotation = rnd(0, TAU);
        r = clamp(r, 4, 68);
        const jitter = Array.from({length: 20}, (_, i) => i % 2 ? rnd(.84, 1.16) : rnd(.80, 1.18));
        const pins = Array.from({length: isFull() ? 10 : 8}, (_, i) => ({a: i / (isFull() ? 10 : 8) * TAU + rnd(.32), l: rnd(1.3, 1.85), w: rnd(.034, .062)}));
        add(.38, k => drawBurstCore(x, y, r, k, rotation, pins, jitter, isFull()), delay);
    }
    function slash(x, y, length = 54, {ang = -.18, bend = -11, thick = 12, col = palette.cyan, midCol = palette.magenta, delay = 0} = {}) {
        if (![x, y, length].every(Number.isFinite)) return;
        length = clamp(length, 14, 220);
        add(.34, k => drawCrescentRibbon(x, y, length, ang, bend, thick, k, col, midCol), delay);
    }
    function sparks(target, count = 4, {debris = false, delay = 0} = {}) {
        if (!active()) return;
        const c = point(target); if (!c) return;
        count = Number.isFinite(count) ? clamp(Math.floor(count), 1, 12) : 4;
        const colors = [palette.cyan, palette.gold, palette.magenta, palette.accent, palette.shade, '#ffffff'];
        for (let i = 0; i < count; i++) {
            const a = rnd(-Math.PI + .15, -.15), velocity = rnd(isFull() ? 68 : 34, isFull() ? 168 : 72);
            const size = rnd(2.0, isFull() ? 4.2 : 2.6), spin = rnd(-7, 7);
            const isCube = debris && isFull() && i % 3 === 0;
            const col = colors[i % colors.length];
            add(.50, (k, t) => {
                const drag = (1 - Math.exp(-t * 3.0)) / 3.0;
                const px = c.x + Math.cos(a) * velocity * drag;
                const py = c.y + Math.sin(a) * velocity * drag + 96 * t * t;
                const fade = k < .56 ? 1 : 1 - (k - .56) / .44;
                if (isCube) {
                    const s = size * 1.75 * (1 - k * .48);
                    ctx.globalAlpha = fade * .95;
                    ctx.translate(px, py); ctx.rotate(a + spin * t);
                    ctx.fillStyle = palette.line; ctx.fillRect(-s * .55, -s * .55, s * 1.1, s * .85);
                    ctx.fillStyle = col; ctx.fillRect(-s * .45, -s * .45, s * .9, s * .42);
                    return;
                }
                if (isFull()) {
                    setAdditive();
                    const vx = Math.cos(a) * velocity * Math.exp(-t * 3.0), vy = Math.sin(a) * velocity * Math.exp(-t * 3.0) + 192 * t;
                    const tx = px - vx * .055, ty = py - vy * .055;
                    ctx.strokeStyle = col; ctx.globalAlpha = fade * .95; ctx.lineWidth = size * 1.25 * (1 - k * .42);
                    ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(px, py); ctx.stroke();
                    ctx.strokeStyle = '#ffffff'; ctx.globalAlpha = fade; ctx.lineWidth = Math.max(.9, size * .52);
                    ctx.beginPath(); ctx.moveTo((tx + px) * .5, (ty + py) * .5); ctx.lineTo(px, py); ctx.stroke();
                } else {
                    ctx.globalAlpha = .72 * (1 - k);
                    ctx.fillStyle = col;
                    ctx.translate(px, py); ctx.rotate(a + t * 3.2);
                    ctx.fillRect(-size, -size / 2, size * 2, size);
                }
            }, delay);
        }
    }
    function smoke(target, {size = 7.5, donutRing = false, delay = 0} = {}) {
        if (!active()) return;
        const c = point(target); if (!c) return;
        if (target?.getBoundingClientRect) {
            const now = performance.now();
            if (now - (smoked.get(target) ?? -Infinity) < 60) return;
            smoked.set(target, now);
        }
        const sMult = fullBoost(1.32, 1, .78), sz = size * sMult;
        const n = isFull() ? 7 : 4;
        const lobes = Array.from({length: n}, (_, i) => ({
            a: i / n * TAU + rnd(0, .4), r: rnd(sz * .58, sz), d: rnd(4, sz * 1.3), sp: rnd(.7, 1.25),
        }));
        lobes.unshift({a: 0, r: sz * .95, d: 0, sp: 1});
        add(.50, (k, t) => {
            const grow = back(clamp(t / .16)), die = 1 - inn(clamp((k - .52) / .48));
            const scale = Math.max(0, grow * die);
            if (scale < .02) return;
            ctx.globalAlpha = fullBoost(.76, .52, .26) * (1 - k * .38);
            ctx.beginPath();
            for (const l of lobes) {
                const r = Math.max(.4, l.r * scale);
                const x = c.x + Math.cos(l.a + t * l.sp) * l.d * (.5 + out(k) * .95);
                const y = c.y + Math.sin(l.a + t * l.sp) * l.d * (.5 + out(k) * .95) - 18 * out(k);
                ctx.moveTo(x + r, y); ctx.arc(x, y, r, 0, TAU);
            }
            ctx.fillStyle = isFull() ? '#d7e6ff' : palette.shade; ctx.fill();
            ctx.strokeStyle = isFull() ? palette.line : '#ffffff'; ctx.lineWidth = isFull() ? 1.8 : .9; ctx.stroke();
            if (isFull()) {
                ctx.strokeStyle = '#ffffff'; ctx.globalAlpha = .72 * (1 - k); ctx.lineWidth = 1.2;
                ctx.beginPath();
                for (const l of lobes) {
                    const r = l.r * scale * .68;
                    if (r < 2) continue;
                    const x = c.x + Math.cos(l.a + t * l.sp) * l.d * (.5 + out(k) * .95) - r * .16;
                    const y = c.y + Math.sin(l.a + t * l.sp) * l.d * (.5 + out(k) * .95) - 18 * out(k) - r * .16;
                    ctx.moveTo(x + Math.cos(-2.7) * r, y + Math.sin(-2.7) * r);
                    ctx.arc(x, y, r, -2.7, -.5);
                }
                ctx.stroke();
            }
            if (donutRing && isFull()) drawRingStroke(c.x, c.y - 8 * out(k), sz, sz * 2.8, k, {color: palette.cyan, outerColor: palette.shade, width: 3.0, aspect: .48, tilt: -.2});
        }, delay);
    }
    function puff(x, y, opts) { smoke({x, y}, opts); }
    function donut(x, y, {r = 16, vx = 22, vy = -38, life = .72, tilt = -.22} = {}) {
        if (![x, y, r].every(Number.isFinite) || isMinimal()) return;
        const ph = rnd(0, TAU);
        add(life, (k, t) => {
            const s = back(clamp(t / .18)) * (1 - inn(clamp((k - .58) / .42)));
            if (s < .03) return;
            const px = x + vx * out(k) * life, py = y + vy * out(k) * life;
            ctx.globalAlpha = .58 * (1 - k * .65);
            ctx.strokeStyle = palette.shade; ctx.lineWidth = Math.max(1, 3.6 * s);
            ctx.beginPath();
            for (let i = 0; i <= 24; i++) {
                const a = i / 24 * TAU, rr = r * s * (1 + .08 * Math.sin(a * 6 + ph + t * 2));
                const ex = Math.cos(a) * rr, ey = Math.sin(a) * rr * .52;
                const rx = px + ex * Math.cos(tilt) - ey * Math.sin(tilt);
                const ry = py + ex * Math.sin(tilt) + ey * Math.cos(tilt);
                if (!i) ctx.moveTo(rx, ry); else ctx.lineTo(rx, ry);
            }
            ctx.closePath(); ctx.stroke();
            ctx.strokeStyle = palette.fill; ctx.lineWidth = Math.max(.6, 1.3 * s); ctx.stroke();
        });
    }
    function shockwave(x, y, opts = {}) {
        if (![x, y].every(Number.isFinite) || isMinimal()) return;
        const {r0 = 10, r1 = 68, life = .38, color = palette.shade, outerColor = palette.cyan, width = 6, aspect = 1, tilt = 0, delay = 0} = opts;
        add(life, k => drawRingStroke(x, y, r0, r1, k, {color, outerColor, width, aspect, tilt}), delay);
    }
    function ring(x, y, opts) { shockwave(x, y, opts); }
    function speedLines(x1, y1, x2, y2, {n = 9, spread = 22, life = .28, color = palette.cyan, delay = 0} = {}) {
        if (![x1, y1, x2, y2].every(Number.isFinite) || isMinimal()) return;
        const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1;
        const nx = -dy / len, ny = dx / len;
        const count = isFull() ? Math.max(n, 10) : n;
        const strokes = Array.from({length: count}, (_, i) => ({
            off: rnd(-spread, spread), s0: rnd(0, .22), s1: rnd(.74, 1.12), w: rnd(1.5, isFull() ? 3.4 : 2.2),
            col: isFull() && i % 3 === 0 ? palette.gold : color,
        }));
        add(life, k => {
            const fade = 1 - k;
            ctx.save(); setAdditive();
            for (const l of strokes) {
                const u0 = l.s0 + (l.s1 - l.s0) * clamp(k * .9), u1 = clamp(l.s1 + k * .15, 0, 1.18);
                const sx = x1 + dx * u0 + nx * l.off, sy = y1 + dy * u0 + ny * l.off;
                const ex = x1 + dx * u1 + nx * l.off, ey = y1 + dy * u1 + ny * l.off;
                ctx.globalAlpha = fade * .92; ctx.strokeStyle = l.col; ctx.lineWidth = l.w * (1 - k * .4);
                ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo(ex, ey); ctx.stroke();
                ctx.globalAlpha = fade; ctx.strokeStyle = '#ffffff'; ctx.lineWidth = Math.max(.8, l.w * .45);
                ctx.beginPath(); ctx.moveTo(lerp(sx, ex, .4), lerp(sy, ey, .4)); ctx.lineTo(ex, ey); ctx.stroke();
            }
            ctx.restore();
        }, delay);
    }
    function bolt(x1, y1, x2, y2, {life = .32, width = 2.6, jag = .26, midCol = palette.cyan, outerCol = palette.magenta, delay = 0, force = false} = {}) {
        if (![x1, y1, x2, y2].every(Number.isFinite) || (!isFull() && !force)) return;
        let paths = buildFractalBolt(x1, y1, x2, y2, jag, 5), lastRe = 0;
        add(life, (k, t) => {
            if (t - lastRe > .07 && k > .18 && k < .74 && Math.random() < .65) {
                paths = buildFractalBolt(x1, y1, x2, y2, jag * 1.08, 4); lastRe = t;
            }
            drawBoltPaths(paths, x1, y1, x2, y2, k, width, midCol, outerCol);
        }, delay);
    }
    function impactFrame(x, y, {rMax = 96, spikes = 26, life = .46, delay = 0, force = false} = {}) {
        if (![x, y, rMax].every(Number.isFinite) || (!isFull() && !force)) return;
        const speedL = Array.from({length: 44}, (_, i) => ({a: i / 44 * TAU + rnd(-.02, .02), inR: rnd(.28, .58), w: rnd(.014, .038)}));
        const rays = Array.from({length: spikes}, (_, i) => ({
            a: i / spikes * TAU + rnd(-.06, .06), len: rnd(.62, 1.08), w: rnd(.028, .068),
            col: [palette.cyan, palette.magenta, palette.gold, palette.accent][i % 4],
        }));
        add(life, k => drawImpactFrameOverlay(x, y, rMax, k, speedL, rays), delay);
    }
    function auraCharge(target, {life = .38, delay = 0} = {}) {
        if (!active() || !isFull()) return;
        const c = point(target); if (!c) return;
        const hw = Math.max(28, c.w * .52), hh = Math.max(16, c.h * .52);
        add(life, k => {
            const pull = 1 - k ** 1.4, alpha = Math.sin(k * Math.PI) * .92;
            if (alpha <= .01) return;
            ctx.save(); ctx.translate(c.x, c.y); setAdditive();
            for (let i = 0; i < 3; i++) {
                const pad = (10 + i * 13) * (.22 + .78 * pull);
                const rx = hw + pad, ry = hh + pad * .82;
                ctx.globalAlpha = alpha * (1 - i * .22);
                ctx.strokeStyle = i === 0 ? palette.cyan : i === 1 ? palette.magenta : palette.gold;
                ctx.lineWidth = Math.max(1.4, 3.2 - i * .6);
                if (hasEllipse()) {
                    ctx.beginPath(); ctx.ellipse(0, 0, rx, ry, 0, Math.PI * .64, Math.PI * 1.36); ctx.stroke();
                    ctx.beginPath(); ctx.ellipse(0, 0, rx, ry, 0, -Math.PI * .36, Math.PI * .36); ctx.stroke();
                } else {
                    const r = (rx + ry) * .5;
                    ctx.beginPath(); ctx.arc(0, 0, r, Math.PI * .64, Math.PI * 1.36); ctx.stroke();
                    ctx.beginPath(); ctx.arc(0, 0, r, -Math.PI * .36, Math.PI * .36); ctx.stroke();
                }
            }
            ctx.restore();
        }, delay);
    }
    function splash(x, y, {w = 34, h = 26, life = .54, delay = 0} = {}) {
        if (![x, y].every(Number.isFinite) || isMinimal()) return;
        const n = 6, ts = Array.from({length: n}, (_, i) => ({
            u: i / (n - 1) - .5, h: h * rnd(.65, 1.15) * (1 - Math.abs(i / (n - 1) - .5) * .6), lean: rnd(-.35, .35), d: rnd(0, .12),
        }));
        const drops = Array.from({length: 7}, () => ({a: -Math.PI / 2 + rnd(-1.1, 1.1), v: rnd(85, 175), r0: rnd(2.2, 4.0)}));
        add(life, (k, t) => {
            ctx.globalAlpha = .92 * (1 - k * .6);
            ctx.beginPath(); ctx.moveTo(x - w * .62, y);
            for (const s of ts) {
                const kk = clamp((k - s.d) / .8), up = Math.sin(kk * Math.PI) * s.h * (1 - kk * .22);
                const bx = x + s.u * w, half = w / n * .62, tx = bx + (s.u * 1.5 + s.lean) * up * .45;
                ctx.quadraticCurveTo(bx - half, y - up * .25, tx, y - up);
                ctx.quadraticCurveTo(bx + half * .5, y - up * .3, bx + half, y);
            }
            ctx.lineTo(x + w * .62, y); ctx.closePath();
            ctx.fillStyle = palette.cyan; ctx.fill();
            ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1.6; ctx.stroke();
            for (const d of drops) {
                const px = x + Math.cos(d.a) * d.v * t, py = y - 4 + Math.sin(d.a) * d.v * t + 380 * t * t;
                const r = d.r0 * (1 - inn(clamp((k - .55) / .45)));
                if (r > .4) { ctx.beginPath(); ctx.arc(px, py, r, 0, TAU); ctx.fillStyle = '#ffffff'; ctx.fill(); }
            }
        }, delay);
    }
    function kira(x, y, {r = 13, life = .44, col = palette.gold, delay = 0} = {}) {
        if (![x, y, r].every(Number.isFinite)) return;
        const rr = r * fullBoost(1.38, 1, .8);
        add(life, (k, t) => {
            const s = rr * Math.sin(k * Math.PI) ** .55;
            if (s < .5) return;
            ctx.save(); setAdditive();
            ctx.globalAlpha = Math.sin(k * Math.PI);
            ctx.fillStyle = col; drawStar4(x, y, s * 1.28, s * .25, .25 + t * 1.4); ctx.fill();
            ctx.fillStyle = '#ffffff'; drawStar4(x, y, s * .84, s * .15, .25 + t * 1.4); ctx.fill();
            ctx.restore();
        }, delay);
    }
    function glint(x, y, opts) { kira(x, y, opts); }
    function ticks(x, y, {n = 4, r = 14, len = 9, dir = -.9, life = .34, fan = .48} = {}) {
        if (![x, y].every(Number.isFinite) || isMinimal()) return;
        add(life, k => {
            const a = out(clamp(k / .5)), b = inn(clamp((k - .4) / .6));
            ctx.fillStyle = palette.gold; ctx.globalAlpha = .88 * (1 - k * .6);
            ctx.beginPath();
            for (let i = 0; i < n; i++) {
                const an = dir + (i - (n - 1) / 2) * fan, r0 = r + len * b * 1.2, r1 = r + len * a * 1.2, hw = .07 + 2 / (r1 + 8);
                if (r1 - r0 < .5) continue;
                ctx.moveTo(x + Math.cos(an) * r0, y + Math.sin(an) * r0);
                ctx.lineTo(x + Math.cos(an - hw) * r1, y + Math.sin(an - hw) * r1);
                ctx.lineTo(x + Math.cos(an + hw) * r1, y + Math.sin(an + hw) * r1);
                ctx.closePath();
            }
            ctx.fill();
        });
    }
    function wob(x, y, {dir = 1, r = 14, life = .38} = {}) {
        if (![x, y].every(Number.isFinite) || isMinimal()) return;
        add(life, k => {
            const lw = 2 * (1 - k); if (lw < .2) return;
            ctx.strokeStyle = palette.fill; ctx.globalAlpha = .68 * (1 - k); ctx.lineWidth = lw;
            ctx.beginPath();
            for (const d of [0, 6]) {
                const rr = r + d + out(k) * 7, c = dir > 0 ? 0 : Math.PI;
                ctx.moveTo(x - dir * r + Math.cos(c - .45) * rr, y + Math.sin(c - .45) * rr);
                ctx.arc(x - dir * r, y, rr, c - .45, c + .45);
            }
            ctx.stroke();
        });
    }
    function shards(target, {n = 8, speed = 155, size = 5.2, life = .60, dir = -Math.PI / 2, arc = Math.PI * 1.2, grav = 320, delay = 0} = {}) {
        if (!active() || isMinimal()) return;
        const c = point(target); if (!c) return;
        const items = Array.from({length: clamp(Math.floor(n), 1, 12)}, () => ({
            a: dir + rnd(-arc, arc) / 2, v: speed * rnd(.5, 1.2), s: size * rnd(.7, 1.4), spin: rnd(-8, 8),
            col: [palette.cyan, palette.magenta, palette.gold, '#ffffff'][Math.floor(rnd(0, 4))],
        }));
        add(life, (k, t) => {
            for (const p of items) {
                const px = c.x + Math.cos(p.a) * p.v * t, py = c.y + Math.sin(p.a) * p.v * t + grav * t * t;
                const sc = p.s * (1 - inn(clamp((k - .58) / .42)));
                if (sc < .4) continue;
                ctx.save(); ctx.translate(px, py); ctx.rotate(p.spin * t + p.a);
                ctx.globalAlpha = .95 * (1 - k * .45);
                ctx.beginPath();
                ctx.moveTo(-1.35 * sc, .1 * sc); ctx.lineTo(-.5 * sc, -.75 * sc);
                ctx.lineTo(1.25 * sc, -.42 * sc); ctx.lineTo(1.45 * sc, .22 * sc); ctx.lineTo(.32 * sc, .78 * sc);
                ctx.closePath();
                ctx.fillStyle = p.col; ctx.fill();
                ctx.strokeStyle = palette.line; ctx.lineWidth = 1.2; ctx.stroke();
                ctx.restore();
            }
        }, delay);
    }
    function hexShatter(target, {radius = 36, life = .58, delay = 0, force = false} = {}) {
        if (!active() || (isMinimal() && !force)) return;
        const c = point(target); if (!c) return;
        const items = Array.from({length: 12}, (_, i) => {
            const a = i / 12 * TAU + rnd(-.15, .15);
            return {
                a, vx: Math.cos(a) * rnd(95, 220), vy: Math.sin(a) * rnd(95, 220) - rnd(20, 58),
                rot: rnd(-10, 10), sz: rnd(5.5, 10.5), tint: i % 3 === 0 ? palette.cyan : i % 3 === 1 ? palette.magenta : palette.gold,
            };
        });
        add(life, (k, t) => {
            if (k < .22) {
                const p = k / .22;
                ctx.save(); ctx.translate(c.x, c.y); setAdditive();
                ctx.beginPath();
                for (let i = 0; i < 6; i++) {
                    const a = i / 6 * TAU - Math.PI / 6, px = Math.cos(a) * radius * (.92 + .16 * p), py = Math.sin(a) * radius * (.92 + .16 * p);
                    if (!i) ctx.moveTo(px, py); else ctx.lineTo(px, py);
                }
                ctx.closePath();
                ctx.globalAlpha = .52; ctx.fillStyle = palette.cyan; ctx.fill();
                ctx.globalAlpha = 1; ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2.6; ctx.stroke();
                ctx.restore();
                return;
            }
            const pk = (k - .22) / .78, fade = pk < .55 ? 1 : 1 - (pk - .55) / .45;
            const drag = (1 - Math.exp(-t * 3.4)) / 3.4;
            for (const s of items) {
                const sx = c.x + s.vx * drag, sy = c.y + s.vy * drag + 185 * t * t;
                ctx.save(); ctx.translate(sx, sy); ctx.rotate(s.rot * t);
                ctx.globalAlpha = fade * .95; ctx.fillStyle = s.tint;
                ctx.beginPath(); ctx.moveTo(-s.sz, 0); ctx.lineTo(0, -s.sz * .72); ctx.lineTo(s.sz, .15 * s.sz); ctx.lineTo(-.1 * s.sz, s.sz * .68); ctx.closePath();
                ctx.fill(); ctx.strokeStyle = palette.line; ctx.lineWidth = 1.2; ctx.stroke();
                ctx.restore();
            }
        }, delay);
    }
    function sfx(name, x, y, {size = 64, rot = -.12, life = .82, delay = 0, force = false} = {}) {
        if (![x, y, size].every(Number.isFinite) || (!isFull() && !force) || !WORDS[name]) return;
        const sp = new Spring(.22, 540, 16); sp.to = 1;
        const state = {lastT: 0};
        add(life, (k, t) => drawWordSfx(name, x, y, k, t, size, rot, sp, state), delay);
    }
    // Single pending entry (preserves sakuga.test.mjs contract) combining hexShatter + shards + coral shockwave + dissolve particles.
    function dissolve(target) {
        if (!active()) return;
        const c = point(target); if (!c) return;
        const fragments = Array.from({length: isFull() ? 14 : 8}, () => ({
            x: rnd(-Math.min(c.w / 2, 68), Math.min(c.w / 2, 68)), y: rnd(-8, 8), v: rnd(18, 46), r: rnd(2.2, 4.6), spin: rnd(-6, 6),
        }));
        const hexShards = isFull() ? Array.from({length: 10}, (_, i) => {
            const a = i / 10 * TAU + rnd(-.15, .15);
            return {
                vx: Math.cos(a) * rnd(85, 195), vy: Math.sin(a) * rnd(85, 195) - rnd(16, 48),
                rot: rnd(-9, 9), sz: rnd(4.5, 8.5), col: i % 3 === 0 ? palette.coral : i % 3 === 1 ? palette.magenta : palette.cyan,
            };
        }) : [];
        const hexR = 28;
        add(.54, (k, t) => {
            // Core dissolve fragments (fillRect contract)
            ctx.globalAlpha = .82 * (1 - k);
            for (let i = 0; i < fragments.length; i++) {
                const f = fragments[i], r = f.r * (1 - k * .58);
                ctx.fillStyle = i % 3 === 0 ? palette.coral : i % 3 === 1 ? palette.magenta : palette.cyan;
                ctx.fillRect(c.x + f.x * (1 + k * .42), c.y + f.y - f.v * out(k), r, r);
            }
            if (!isFull()) return;
            if (k < .22) {
                const p = k / .22;
                ctx.save(); ctx.translate(c.x, c.y); setAdditive();
                ctx.beginPath();
                for (let i = 0; i < 6; i++) {
                    const a = i / 6 * TAU - Math.PI / 6, px = Math.cos(a) * hexR * (.9 + .18 * p), py = Math.sin(a) * hexR * (.9 + .18 * p);
                    if (!i) ctx.moveTo(px, py); else ctx.lineTo(px, py);
                }
                ctx.closePath();
                ctx.globalAlpha = .45; ctx.fillStyle = palette.coral; ctx.fill();
                ctx.globalAlpha = .95; ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2.2; ctx.stroke();
                ctx.restore();
            } else {
                const pk = (k - .22) / .78, fade = pk < .55 ? 1 : 1 - (pk - .55) / .45;
                const drag = (1 - Math.exp(-t * 3.5)) / 3.5;
                for (const s of hexShards) {
                    const sx = c.x + s.vx * drag, sy = c.y + s.vy * drag + 165 * t * t;
                    ctx.save(); ctx.translate(sx, sy); ctx.rotate(s.rot * t);
                    ctx.globalAlpha = fade * .92; ctx.fillStyle = s.col;
                    ctx.beginPath(); ctx.moveTo(-s.sz, 0); ctx.lineTo(0, -s.sz * .7); ctx.lineTo(s.sz, .15 * s.sz); ctx.lineTo(-.1 * s.sz, s.sz * .65); ctx.closePath();
                    ctx.fill(); ctx.strokeStyle = palette.line; ctx.lineWidth = 1.1; ctx.stroke();
                    ctx.restore();
                }
            }
            if (k < .45) drawRingStroke(c.x, c.y, 10, 52, k / .45, {color: palette.coral, outerColor: palette.magenta, width: 4.5});
        });
    }
    function impact(el, quiet = false) {
        if (!active() || !usable(el)) return;
        const c = point(el); if (!c) return;
        springTo(el, 1, true);
        if (quiet) {
            if (isFull()) {
                kira(c.x + c.w * .36, c.y - c.h * .32, {r: 10, col: palette.cyan});
                ticks(c.x, c.y, {n: 4, r: Math.min(c.w * .34, 18), len: 8, dir: -.6, life: .28});
            }
            return;
        }
        const edge = {x: c.x + c.w / 2 - 5, y: c.y - c.h / 2 + 5};
        burst(edge.x, edge.y, isFull() ? 19 : 12);
        slash(c.x, c.y + c.h / 2 - 2, Math.min(Math.max(c.w * .78, 60), 118), {col: palette.cyan, midCol: palette.magenta});
        if (isFull()) {
            const x1 = c.x - Math.min(c.w * .45, 76), x2 = c.x + Math.min(c.w * .48, 82);
            bolt(x1, c.y + 6, x2, c.y - 8, {life: .28, width: 2.3});
            sparks(edge, 4, {debris: true});
        }
    }

    // =========================================================================
    // WAAPI ENTRANCE & CONTEXTUAL WORKFLOW CELEBRATIONS
    // =========================================================================
    function animate(el, keyframes, options) {
        if (!active() || !visible(el) || typeof el.animate !== 'function') return;
        cancelAnimation(el);
        if (animations.size >= MAX_ANIMATIONS) return;
        let animation;
        try { animation = el.animate(keyframes, {fill: 'none', easing: 'cubic-bezier(.2,.8,.2,1)', ...options}); }
        catch (_) { return; }
        if (!animation?.cancel) return;
        animations.set(el, animation);
        const done = () => { if (animations.get(el) === animation) cancelAnimation(el); };
        animation.onfinish = animation.oncancel = done;
    }
    function cancelWithin(panel) {
        if (!panel) return;
        for (const el of animations.keys()) if (el === panel || panel.contains?.(el)) cancelAnimation(el);
    }
    function reveal(panel, previous, workspace = false) {
        panel = $(panel); previous = $(previous);
        if (panel === previous) return;
        cancelWithin(previous);
        if (!active() || !visible(panel)) return;
        const now = performance.now();
        if (now - (revealed.get(panel) ?? -Infinity) < 60) return;
        revealed.set(panel, now);
        animate(panel, [{opacity: .55, transform: `translateY(${workspace ? 8 : 5}px)`}, {opacity: 1, transform: 'translateY(0)'}], {duration: workspace ? 240 : 180});
        if (workspace) {
            const children = [...(panel.querySelectorAll?.('[data-motion-stagger], .source-card, .queue-card, .staging-header, .editor-preview-column, .editor-options-form, .uploader-asset-column, .uploader-compose') || [])].filter(visible).slice(0, 5);
            children.forEach((el, i) => animate(el, [{opacity: .65, transform: 'translateY(4px)'}, {opacity: 1, transform: 'translateY(0)'}], {duration: 180, delay: 20 + i * 24}));
        }
    }
    function tabChanged(el) {
        if (!el || el.getAttribute?.('role') !== 'tab' || el.getAttribute('aria-selected') !== 'true') return;
        const panel = $(el.getAttribute('aria-controls')), group = el.closest?.('[role="tablist"]') || el.parentElement || 'tabs';
        const previous = tabs.get(group), prevBtn = tabButtons.get(group);
        tabs.set(group, panel); tabButtons.set(group, el);
        reveal(panel, previous, el.id?.startsWith('workspace-'));
        if (prevBtn && prevBtn !== el && !isMinimal()) {
            const from = point(prevBtn), to = point(el);
            if (from && to) {
                const ang = Math.atan2(to.y - from.y, to.x - from.x);
                const dist = clamp(Math.hypot(to.x - from.x, to.y - from.y), 36, 175);
                slash((from.x + to.x) * .5, (from.y + to.y) * .5, dist, {ang, bend: -16, thick: 12, col: palette.cyan, midCol: palette.magenta});
                if (isFull()) {
                    speedLines(from.x, from.y, to.x, to.y, {n: 8, spread: 14, life: .24});
                    kira(to.x + to.w * .34, to.y - to.h * .28, {r: 14, col: palette.gold});
                }
            }
        }
    }
    function remember(map, key, value) {
        map.set(key, value);
        if (map.size > 128) map.delete(map.keys().next().value);
    }
    function flashStep(el, state) {
        if (!active() || !visible(el) || !el.dataset) return;
        el.dataset.vfxStep = state; signals.add(el);
    }
    // Composite celebration: 1 impact/burst + 1 slash/lightning/kira/sfx + 4 rich sparks = exactly 6 pending entries.
    function celebrateAt(c, {r = 18, sparkCount = 4, sfxWord = 'don'} = {}) {
        const bx = c.x + Math.min(c.w / 2, 48), by = c.y;
        const rot = rnd(0, TAU), jitter = Array.from({length: 20}, (_, i) => i % 2 ? rnd(.84, 1.16) : rnd(.80, 1.18));
        const pins = Array.from({length: 10}, (_, i) => ({a: i / 10 * TAU + rnd(.32), l: rnd(1.35, 1.9), w: rnd(.034, .062)}));
        const speedL = Array.from({length: 44}, (_, i) => ({a: i / 44 * TAU, inR: rnd(.28, .58), w: rnd(.014, .038)}));
        const rays = Array.from({length: 24}, (_, i) => ({a: i / 24 * TAU, len: rnd(.62, 1.08), w: rnd(.028, .066), col: [palette.cyan, palette.magenta, palette.gold, palette.accent][i % 4]}));
        const boltPaths = isFull() ? buildFractalBolt(c.x - 58, c.y + 18, bx + 36, by - 26, .28, 4) : null;
        const wordSpring = new Spring(.22, 540, 16), wordState = {lastT: 0};
        // Entry 1: Full-mode 2-frame B&W impact flash & chromatic shockwave + bold 2-tone Sakuga burst
        add(.50, k => {
            if (isFull()) drawImpactFrameOverlay(bx, by, r * 4.4, k, speedL, rays);
            drawBurstCore(bx, by, r, clamp(k * 1.25), rot, pins, jitter, true);
        });
        // Entry 2: Vivid crescent slash + Full-mode branching fractal lightning + kira + bold manga SFX lettering
        add(.68, (k, t) => {
            if (k < .65) drawCrescentRibbon(c.x, c.y + 4, Math.min(Math.max(c.w * .82, 72), 135), -.18, -14, 14, k / .65, palette.cyan, palette.magenta);
            if (boltPaths && k < .58) drawBoltPaths(boltPaths, c.x - 58, c.y + 18, bx + 36, by - 26, k / .58, 2.8, palette.cyan, palette.magenta);
            if (isFull() && k > .12 && k < .78) {
                const kk = (k - .12) / .66, ks = 16 * Math.sin(kk * Math.PI) ** .6;
                ctx.save(); setAdditive(); ctx.globalAlpha = Math.sin(kk * Math.PI);
                ctx.fillStyle = palette.gold; drawStar4(bx - 24, by - 22, ks * 1.2, ks * .22, t * 2); ctx.fill();
                ctx.fillStyle = '#ffffff'; drawStar4(bx - 24, by - 22, ks * .75, ks * .13, t * 2); ctx.fill();
                ctx.restore();
            }
            if (isFull() && sfxWord && WORDS[sfxWord]) drawWordSfx(sfxWord, clamp(bx + 12, 64, window.innerWidth - 64), Math.max(48, by - 34), k, t, 64, -.12, wordSpring, wordState);
        });
        // Entries 3..6: 4 luminous motion-stretched sparks + rotating debris cubes
        sparks(c, sparkCount, {debris: true});
    }
    function pipeline({jobId, step, status, resultReady, translatedSrt} = {}) {
        if (!jobId) {
            for (const el of signals) { delete el.dataset.vfxStep; }
            signals.clear(); return;
        }
        const prior = jobs.get(jobId);
        const next = {step, status, celebrated: prior?.celebrated || false, watched: prior?.watched || status === 'running'};
        remember(jobs, jobId, next);
        if (prior?.step !== step && status === 'running') {
            const el = $(`step-${step}`), c = point(el);
            flashStep(el, 'active');
            if (prior?.status === 'running') flashStep($(`step-${prior.step}`), 'complete');
            if (c) slash(c.x, c.y + c.h / 2 - 2, Math.min(c.w, 75), {col: palette.shade, midCol: palette.cyan});
        }
        if (status !== 'running') {
            for (const el of signals) if (el.dataset.vfxStep === 'active') { delete el.dataset.vfxStep; signals.delete(el); }
        }
        if (next.watched && !next.celebrated && status === 'success' && resultReady && translatedSrt) {
            next.celebrated = true;
            const c = point($('step-done'));
            if (!c || !active()) return;
            celebrateAt(c, {r: 15, sparkCount: 4, sfxWord: 'don'});
        }
    }
    function complete({kind, id, status, target} = {}) {
        const defaults = {render: 'editor-output', tts: 'editor-output', audio: 'editor-output', upload: 'uploader-status', save: 'editor-save-btn', queue: 'queue-count'};
        if (!Object.hasOwn(defaults, kind) || !id || status !== 'success') return;
        const key = `${kind}:${id}`;
        if (completions.has(key)) return;
        remember(completions, key, true);
        if (!active()) return;
        const c = point(target || defaults[kind]); if (!c) return;
        const wordMap = {render: 'don', tts: 'pon', audio: 'pon', upload: 'shu', save: 'kachi', queue: 'kachi'};
        celebrateAt(c, {r: kind === 'save' ? 10 : 15, sparkCount: kind === 'save' ? 2 : 4, sfxWord: wordMap[kind] || 'don'});
    }
    function previewReady(target) {
        if (!active()) return;
        const el = $(target || 'preview-viewport'), c = point(el); if (!c) return;
        if (isMinimal()) { kira(c.x, c.y, {r: 13}); return; }
        shockwave(c.x, c.y, {r0: 18, r1: Math.min(c.w, c.h) * .36, color: palette.cyan, outerColor: palette.magenta, width: 6});
        speedLines(c.x - 85, c.y, c.x + 85, c.y, {n: 10, spread: 34, life: .30});
        kira(c.x + c.w * .24, c.y - c.h * .22, {r: 16, col: palette.gold});
        if (isFull()) {
            impactFrame(c.x, c.y, {rMax: Math.min(115, Math.min(c.w, c.h) * .38), life: .44});
            auraCharge(el, {life: .42});
            sfx('shu', clamp(c.x, 72, window.innerWidth - 72), Math.max(58, c.y - 24), {size: 68});
        }
    }
    function fileDropped(target) {
        if (!active()) return;
        const c = point(target || $('local-drop-zone')); if (!c) return;
        splash(c.x, c.y + 6, {w: 44, h: 30});
        smoke(c, {size: 11, donutRing: true});
        shockwave(c.x, c.y, {r0: 10, r1: 72, color: palette.accent, outerColor: palette.cyan, width: 6});
        shockwave(c.x, c.y, {r0: 16, r1: 96, color: palette.magenta, outerColor: palette.gold, width: 4, delay: .07});
        sparks(c, 6, {debris: true});
        if (isFull()) bolt(c.x - 56, c.y - 18, c.x + 56, c.y + 18, {life: .30});
    }
    function saved(target, word = 'kachi') {
        if (!active()) return;
        const el = $(target), c = point(el) || {x: window.innerWidth * .5, y: window.innerHeight * .45, w: 120, h: 40};
        if (isMinimal()) { kira(c.x, c.y, {r: 11}); return; }
        burst(c.x, c.y, 16);
        sparks(c, 4, {debris: true});
        if (isFull()) {
            impactFrame(c.x, c.y, {rMax: 78, life: .40});
            if (el?.getBoundingClientRect) auraCharge(el, {life: .38});
            sfx(word, clamp(c.x, 68, window.innerWidth - 68), Math.max(52, c.y - 34), {size: 58});
        }
    }
    // Interactive Sakuga Showcase (zero timers: sequenced cleanly via rAF delay parameter)
    function showcase(mode = 'combo', anchor = null) {
        if (!active()) return false;
        const src = point(anchor);
        const cx = clamp(src ? Math.min(src.x, window.innerWidth * .54) : window.innerWidth * .48, 130, Math.max(140, window.innerWidth - 130));
        const cy = clamp(src ? Math.max(120, Math.min(src.y, window.innerHeight * .58)) : window.innerHeight * .46, 120, Math.max(130, window.innerHeight - 120));
        const origin = {x: cx, y: cy, w: 140, h: 52};
        if (mode === 'slash') {
            slash(cx, cy, 175, {ang: -.28, bend: -26, thick: 16, col: palette.cyan, midCol: palette.magenta});
            speedLines(cx - 110, cy + 28, cx + 110, cy - 28, {n: 12, spread: 30, life: .30});
            kira(cx + 82, cy - 26, {r: 18, col: palette.gold});
            return true;
        }
        if (mode === 'bolt') {
            bolt(cx - 130, cy - 42, cx + 130, cy + 36, {life: .42, width: 3.2, jag: .28, force: true});
            bolt(cx - 105, cy + 44, cx + 115, cy - 38, {life: .38, width: 2.4, jag: .26, midCol: palette.gold, outerCol: palette.magenta, delay: .08, force: true});
            sparks(origin, 6, {debris: true});
            return true;
        }
        if (mode === 'impact') {
            impactFrame(cx, cy, {rMax: 125, spikes: 30, life: .52, force: true});
            burst(cx, cy, 26);
            sfx('don', cx, Math.max(66, cy - 46), {size: 76, force: true});
            return true;
        }
        if (mode === 'shatter') {
            hexShatter(origin, {radius: 52, life: .62, force: true});
            shards(origin, {n: 10, speed: 180, size: 6.5});
            shockwave(cx, cy, {r0: 14, r1: 110, color: palette.coral, outerColor: palette.magenta, width: 6});
            return true;
        }
        // Full sequenced combo: Slash -> Bolt -> Impact Frame -> Burst + DON -> Hex Shatter + Splash + KACHI
        if (isMinimal()) {
            kira(cx, cy, {r: 16, col: palette.gold});
            kira(cx + 28, cy - 18, {r: 12, col: palette.cyan, delay: .14});
            return true;
        }
        // Phase 1 (0.00s): Crescent Slash + Speedlines + Kira
        slash(cx, cy, 175, {ang: -.26, bend: -26, thick: 16, col: palette.cyan, midCol: palette.magenta});
        speedLines(cx - 120, cy + 28, cx + 120, cy - 28, {n: 12, spread: 32, life: .30});
        kira(cx + 84, cy - 26, {r: 18, col: palette.gold});
        // Phase 2 (0.24s): Dual Aura Clash Lightning + Shockwave
        if (isFull()) {
            const bx1 = src ? src.x : cx - 135, by1 = src ? src.y : cy - 38;
            bolt(bx1, by1, cx, cy, {life: .38, width: 3.2, delay: .22, force: true});
            bolt(cx - 110, cy + 44, cx + 120, cy - 42, {life: .36, width: 2.5, midCol: palette.gold, outerCol: palette.magenta, delay: .28, force: true});
        }
        shockwave(cx, cy, {r0: 14, r1: 105, color: palette.cyan, outerColor: palette.magenta, width: 6.5, delay: .24});
        // Phase 3 (0.48s): 2-Frame B&W Impact Frame + Giant Burst + Sparks + Manga "DON!"
        if (isFull()) {
            impactFrame(cx, cy, {rMax: 132, spikes: 32, life: .52, delay: .46, force: true});
            sfx('don', cx, Math.max(66, cy - 52), {size: 80, delay: .50, force: true});
        }
        burst(cx, cy, 28, {delay: .48});
        sparks(origin, 8, {debris: true, delay: .48});
        // Phase 4 (0.94s): Hex Shatter + Shards + Splash Crown + Smoke Puff + "KACHI!"
        hexShatter(origin, {radius: 48, life: .58, delay: .94, force: true});
        shards(origin, {n: 8, speed: 175, size: 5.8, delay: .96});
        splash(cx, cy + 16, {w: 52, h: 34, delay: .96});
        smoke(origin, {size: 11, donutRing: true, delay: .98});
        if (isFull()) sfx('kachi', clamp(cx + 58, 72, window.innerWidth - 72), Math.min(window.innerHeight - 66, cy + 44), {size: 62, rot: .08, delay: 1.0, force: true});
        return true;
    }

    function refresh() {
        const value = active() ? 'on' : 'off';
        if (document.documentElement.dataset.motion !== value) document.documentElement.dataset.motion = value;
        if (document.documentElement.dataset.vfxIntensity !== intensity) document.documentElement.dataset.vfxIntensity = intensity;
        if (document.body?.dataset && document.body.dataset.motion !== value) document.body.dataset.motion = value;
        if (!active()) stop();
    }
    function setEnabled(value) { enabled = value === true; refresh(); }
    function setIntensity(level) {
        intensity = INTENSITIES.has(level) ? level : 'full';
        refresh();
    }
    function getIntensity() { return intensity; }
    function release() {
        if (!held) return;
        const el = held; held = null;
        if (usable(el) && active()) springTo(el, 1);
        else if (springs.has(el)) restore(el, springs.get(el));
    }
    function listen(target, type, callback, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, callback, options);
        listeners.push(() => target.removeEventListener?.(type, callback, options));
    }
    function updateAuraPointer(e) {
        if (!active() || isMinimal()) { clearAuraHover(); return; }
        const card = e.target?.closest?.(auraTargets);
        if (!card || !usable(card) || !card.getBoundingClientRect || !card.style?.setProperty) { clearAuraHover(); return; }
        if (auraHover && auraHover !== card && auraHover.dataset) delete auraHover.dataset.auraHot;
        auraHover = card;
        if (card.dataset) card.dataset.auraHot = '1';
        const r = card.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) {
            card.style.setProperty('--aura-mx', `${Math.round(e.clientX - r.left)}px`);
            card.style.setProperty('--aura-my', `${Math.round(e.clientY - r.top)}px`);
        }
    }
    function init() {
        if (initialized) return;
        initialized = true;
        const generation = ++lifecycle;
        media = window.matchMedia?.('(prefers-reduced-motion: reduce)') || null;
        if (media?.addEventListener) listen(media, 'change', refresh);
        else if (media?.addListener) { media.addListener(refresh); listeners.push(() => media.removeListener?.(refresh)); }
        listen(document, 'visibilitychange', refresh);
        listen(window, 'resize', resize);
        listen(window, 'blur', stop);
        listen(window, 'pagehide', stop);
        listen(document, 'pointermove', updateAuraPointer, {passive: true});
        listen(document, 'pointerleave', clearAuraHover);
        listen(document, 'pointerdown', e => {
            for (const panel of animations.keys()) if (panel === e.target || panel.contains?.(e.target)) cancelAnimation(panel);
            if (!active() || e.button !== 0 || e.isPrimary === false) return;
            const el = e.target.closest?.(controls);
            if (!usable(el)) return;
            release(); held = el; springTo(el, isFull() ? .945 : .982);
            if (isFull() && el.matches?.('.btn-primary, .source-load-btn, [data-vfx="impact"], #prepare-btn, #add-queue-btn, #start-queue-btn, #editor-render-btn, #editor-draft-btn, #editor-save-btn, #uploader-queue-submit, #vfx-showcase-btn')) {
                auraCharge(el, {life: .34});
            }
        }, true);
        listen(document, 'pointerup', release);
        listen(document, 'pointercancel', release);
        listen(document, 'click', e => {
            const el = e.target.closest?.(controls);
            if (!el) return;
            if (!e.defaultPrevented && usable(el)) {
                const primary = el.matches?.('.btn-primary, .source-load-btn, [data-vfx="impact"], #prepare-btn, #add-queue-btn, #start-queue-btn, #editor-render-btn, #editor-draft-btn, #editor-save-btn, #uploader-queue-submit, #vfx-showcase-btn');
                impact(el, !primary);
            }
            if (el.getAttribute?.('role') === 'tab') Promise.resolve().then(() => { if (initialized && generation === lifecycle) tabChanged(el); });
        }, true);
        listen(document, 'keydown', e => {
            if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(e.key)) return;
            const group = e.target.closest?.('[role="tablist"]');
            tabChanged(group?.querySelector?.('[role="tab"][aria-selected="true"]'));
        });
        listen(document, 'change', e => {
            if (!active() || !usable(e.target) || !e.target.matches?.('select, input[type="checkbox"], input[type="radio"]')) return;
            const isSwitch = e.target.getAttribute?.('role') === 'switch';
            if (isSwitch && !isMinimal()) {
                const c = point(e.target);
                if (c) splash(c.x, c.y, {w: 24, h: 16});
            } else {
                smoke(e.target);
            }
            if (e.target.matches?.('input[type="checkbox"], input[type="radio"]')) {
                springTo(e.target, 1, true);
                sparks(e.target, 2);
            }
        });
        listen(document, 'toggle', e => {
            if (e.target.tagName !== 'DETAILS' || !e.target.open || !visible(e.target)) return;
            const children = [...(e.target.children || [])].filter(el => el.tagName !== 'SUMMARY').slice(0, 4);
            children.forEach((el, i) => animate(el, [{opacity: .5, transform: 'translateY(4px)'}, {opacity: 1, transform: 'translateY(0)'}], {duration: 180, delay: i * 20}));
        }, true);
        listen(document, 'vietsub:inspector-change', e => reveal(e.detail?.panel, e.detail?.previous));
        listen(document, 'vietsub:workspace-change', e => {
            const panel = name => name === 'vietsub' ? 'workbench' : `workspace-${name}`;
            reveal(e.detail?.panel || panel(e.detail?.workspace || e.detail?.name), panel(e.detail?.previous), true);
        });
        listen(document, 'vietsub:preview-ready', e => previewReady(e.detail?.target));
        listen(document, 'vietsub:drop', e => fileDropped(e.detail?.target));
        listen(document, 'vietsub:saved', e => saved(e.detail?.target, e.detail?.word || 'kachi'));
        listen(document, 'vietsub:queue-added', e => {
            const el = $(e.detail?.target || 'queue-count'), c = point(el);
            if (!c || !active()) return;
            burst(c.x, c.y, isFull() ? 18 : 13);
            sparks(c, 5, {debris: true});
            if (isFull()) {
                impactFrame(c.x, c.y, {rMax: 84, life: .42});
                if (el?.getBoundingClientRect) auraCharge(el, {life: .36});
                sfx('pon', clamp(c.x - 18, 68, window.innerWidth - 68), Math.max(54, c.y + 34), {size: 62});
            } else {
                kira(c.x, c.y - 10, {r: 12});
            }
        });
        listen(document, 'animationend', e => {
            if (!['sakuga-step-beam', 'sakuga-step-settle'].includes(e.animationName) || !signals.has(e.target)) return;
            delete e.target.dataset.vfxStep; signals.delete(e.target);
        });
        listen(document, 'vietsub:complete', e => complete(e.detail));
        listen(document, 'vietsub:dissolve', e => dissolve(e.detail?.point || e.detail?.target));
        for (const el of document.querySelectorAll?.('[role="tab"][aria-selected="true"]') || []) {
            const group = el.closest?.('[role="tablist"]') || el.parentElement || 'tabs';
            tabs.set(group, $(el.getAttribute('aria-controls')));
            tabButtons.set(group, el);
        }
        const css = getComputedStyle(document.documentElement);
        for (const [key, variable] of Object.entries({fill: '--sk-card', shade: '--sk-pri', line: '--sk-ink', accent: '--sk-acc', coral: '--sk-fill', gold: '--status-warn'})) {
            palette[key] = css.getPropertyValue(variable).trim() || palette[key];
        }
        refresh();
    }
    function destroy() {
        enabled = false; refresh();
        for (const unlisten of listeners.splice(0)) unlisten();
        canvas?.remove?.(); canvas = ctx = media = null; canvasFailed = false; initialized = false;
        jobs.clear(); completions.clear(); tabs.clear(); tabButtons.clear(); bakedWords.clear();
        springs = new WeakMap(); revealed = new WeakMap(); smoked = new WeakMap();
    }
    window.VietSubVFX = {
        init, destroy, setEnabled, setIntensity, getIntensity,
        impact, smoke, puff, donut, dissolve, sparks, shards, burst, slash,
        shockwave, ring, speedLines, bolt, impactFrame, auraCharge, splash,
        kira, glint, ticks, wob, hexShatter, sfx, previewReady, fileDropped, saved, showcase,
        reveal, complete, pipeline, point, stop, Spring, rubberRing,
        get active() { return active(); },
        get intensity() { return intensity; },
        get pending() { return effects.length + motions.size + animations.size; },
    };
})();
