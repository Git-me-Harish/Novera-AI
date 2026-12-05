import { useEffect, useRef, useState } from 'react';
import { useAppearance } from '../../contexts/AppearanceContext';
import { cn } from '../../ui';

/**
 * A small sphere with two capsule eyes that follow the pointer and glance
 * around when it rests. It takes its colours from the active theme: the body
 * is the ink colour and the eyes the canvas colour, so it is near-black on a
 * light theme, near-white on a dark one, and follows an organization's own
 * palette. Purely decorative (aria-hidden).
 *
 * Frames are drawn only while the orb is on screen and the tab is visible.
 * Under reduced motion it holds one still frame. It recovers from a lost
 * WebGL context and falls back to a CSS face when WebGL is unavailable.
 */

type Rgb = [number, number, number];

interface OrbOptions {
  body: Rgb;
  eye: Rgb;
  interactive: boolean;
  blink: boolean;
  onHasGl?: (ok: boolean) => void;
}

interface OrbInstance {
  setOptions: (options: Partial<OrbOptions>) => void;
  destroy: () => void;
}

const VERT = `
attribute vec2 a_position;
void main() { gl_Position = vec4(a_position, 0.0, 1.0); }
`;

const FRAG = `
precision highp float;
uniform vec2 u_resolution;
uniform vec2 u_look;
uniform float u_blink;
uniform vec3 u_body;
uniform vec3 u_eye;

vec3 orient(vec3 p, vec2 look) {
  float yaw = look.x * 0.92;
  float pitch = -look.y * 0.78;
  float cy = cos(yaw); float sy = sin(yaw);
  float cp = cos(pitch); float sp = sin(pitch);
  vec3 q = vec3(p.x, p.y * cp - p.z * sp, p.y * sp + p.z * cp);
  return vec3(q.x * cy + q.z * sy, q.y, -q.x * sy + q.z * cy);
}

float eyeMask(vec3 n, vec3 e, vec3 right, vec3 up, float halfH, float rad) {
  float facing = dot(n, e);
  float x = dot(n, right) - dot(e, right);
  float y = dot(n, up) - dot(e, up);
  y -= clamp(y, -halfH, halfH);
  float d = length(vec2(x, y)) - rad;
  float fill = 1.0 - smoothstep(-0.01, 0.01, d);
  return fill * smoothstep(0.12, 0.32, facing);
}

void main() {
  vec2 uv = (gl_FragCoord.xy / u_resolution.xy) * 2.0 - 1.0;
  uv.x *= u_resolution.x / max(u_resolution.y, 1.0);
  vec2 p = uv / 0.94;
  float r2 = dot(p, p);
  float edge = 1.0 - smoothstep(0.985, 1.012, sqrt(max(r2, 0.0)));
  if (edge <= 0.001) { gl_FragColor = vec4(0.0); return; }

  vec3 n = normalize(vec3(p, sqrt(max(1.0 - r2, 0.0))));
  vec2 look = u_look;
  float lm = length(look);
  if (lm > 1.0) look /= lm;

  vec3 right = orient(vec3(1.0, 0.0, 0.0), look);
  vec3 up = orient(vec3(0.0, 1.0, 0.0), look);
  vec3 eL = orient(normalize(vec3(-0.32, 0.08, 1.0)), look);
  vec3 eR = orient(normalize(vec3(0.32, 0.08, 1.0)), look);
  float halfH = mix(0.128, 0.012, u_blink);
  float rad = mix(0.054, 0.062, u_blink);
  float eyes = max(eyeMask(n, eL, right, up, halfH, rad), eyeMask(n, eR, right, up, halfH, rad));

  gl_FragColor = vec4(clamp(mix(u_body, u_eye, clamp(eyes, 0.0, 1.0)), 0.0, 1.0), edge);
}
`;

/** Reads a `--c-*` theme variable ("r g b" channels) as 0..1 floats. */
function themeColor(name: string, fallback: Rgb): Rgb {
  if (typeof document === 'undefined') return fallback;
  const raw = getComputedStyle(document.documentElement).getPropertyValue(`--c-${name}`).trim();
  const parts = raw.split(/[\s,]+/).map(Number);
  if (parts.length < 3 || parts.some((v) => Number.isNaN(v))) return fallback;
  return [parts[0] / 255, parts[1] / 255, parts[2] / 255];
}

const css = ([r, g, b]: Rgb) => `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)})`;

function compile(gl: WebGLRenderingContext, type: number, source: string) {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    if (import.meta.env.DEV) console.warn('LiveOrb: shader failed to compile\n', gl.getShaderInfoLog(shader));
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

/** How long the pointer rests before the eyes start looking around. */
const IDLE_MS = 3000;
const REST_LOOK = { x: 0, y: 0.08 };

function createLiveOrb(canvas: HTMLCanvasElement, initial: OrbOptions): OrbInstance | null {
  let options = { ...initial };
  const look = { ...REST_LOOK };
  const targetLook = { ...REST_LOOK };
  const glance = { ...REST_LOOK };

  const context = canvas.getContext('webgl', {
    alpha: true, antialias: false, depth: false, stencil: false, premultipliedAlpha: false,
  });
  if (!context) return null;
  const gl: WebGLRenderingContext = context;

  let vs: WebGLShader | null = null;
  let fs: WebGLShader | null = null;
  let program: WebGLProgram | null = null;
  let buf: WebGLBuffer | null = null;
  let uResolution: WebGLUniformLocation | null = null;
  let uLook: WebGLUniformLocation | null = null;
  let uBlink: WebGLUniformLocation | null = null;
  let uBody: WebGLUniformLocation | null = null;
  let uEye: WebGLUniformLocation | null = null;

  // Builds every GL resource; runs at start and again after a context restore.
  const initGl = () => {
    vs = compile(gl, gl.VERTEX_SHADER, VERT);
    fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
    if (!vs || !fs) return false;
    const prog = gl.createProgram();
    if (!prog) return false;
    program = prog;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return false;
    gl.useProgram(prog);
    buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, 'a_position');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    uResolution = gl.getUniformLocation(prog, 'u_resolution');
    uLook = gl.getUniformLocation(prog, 'u_look');
    uBlink = gl.getUniformLocation(prog, 'u_blink');
    uBody = gl.getUniformLocation(prog, 'u_body');
    uEye = gl.getUniformLocation(prog, 'u_eye');
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.viewport(0, 0, canvas.width, canvas.height);
    return true;
  };

  if (!initGl()) return null;
  options.onHasGl?.(true);

  let raf = 0;
  let destroyed = false;
  let lost = false;
  let onScreen = true;
  let last = 0;
  let clock = 0; // ms of motion so far; advances only while moving
  let nextBlink = 1800 + Math.random() * 2400;
  let blinkAt = -10_000;
  let nextGlance = 600 + Math.random() * 900;
  let pointerAt = -Infinity;

  const resize = () => {
    const parent = canvas.parentElement;
    if (!parent) return false;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = parent.clientWidth;
    const h = parent.clientHeight;
    if (w <= 0 || h <= 0) return false;
    const width = Math.max(1, Math.floor(w * dpr));
    const height = Math.max(1, Math.floor(h * dpr));
    if (width === canvas.width && height === canvas.height) return false;
    canvas.width = width;
    canvas.height = height;
    gl.viewport(0, 0, width, height);
    return true;
  };

  const mqReduce = window.matchMedia('(prefers-reduced-motion: reduce)');
  const moving = () => onScreen && !mqReduce.matches && document.visibilityState !== 'hidden';

  function wake() {
    if (raf || destroyed || lost) return;
    last = performance.now();
    raf = requestAnimationFrame(tick);
  }

  // Draws now (a resize clears the canvas) with zero dt so time does not jump.
  function redraw() {
    if (destroyed || lost) return;
    cancelAnimationFrame(raf);
    raf = 0;
    last = performance.now();
    tick(last);
  }

  const onMove = (e: PointerEvent) => {
    if (!options.interactive) return;
    const rect = canvas.parentElement?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return;
    // Scaled by a wider radius than the orb so the gaze turns gently across the page.
    const reach = Math.max(rect.width, 240) * 2;
    targetLook.x = Math.min(1, Math.max(-1, (e.clientX - (rect.left + rect.width / 2)) / reach));
    targetLook.y = Math.min(1, Math.max(-1, (rect.top + rect.height / 2 - e.clientY) / reach));
    pointerAt = performance.now();
    if (onScreen) wake();
  };
  window.addEventListener('pointermove', onMove, { passive: true });

  function tick(now: number) {
    raf = 0;
    if (lost) return;
    const dt = Math.min(50, Math.max(0, now - last));
    last = now;
    const live = moving();
    if (live) clock += dt;
    const reduce = mqReduce.matches;

    const steering = options.interactive && now - pointerAt < IDLE_MS;
    if (!steering && live && clock >= nextGlance) {
      const back = Math.random() < 0.3;
      glance.x = back ? 0 : (Math.random() * 2 - 1) * 0.8;
      glance.y = back ? REST_LOOK.y : (Math.random() * 2 - 1) * 0.5;
      nextGlance = clock + 900 + Math.random() * 2100;
    }
    const goal = steering ? targetLook : reduce ? REST_LOOK : glance;
    const ease = live ? (steering ? 0.16 : 0.1) : 1;
    look.x += (goal.x - look.x) * ease;
    look.y += (goal.y - look.y) * ease;

    if (!reduce && options.blink && clock >= nextBlink) {
      blinkAt = clock;
      nextBlink = clock + 2200 + Math.random() * 3800;
    }
    const bt = (clock - blinkAt) / 1000;
    let b = 0;
    if (!reduce && options.blink) {
      if (bt < 0.055) b = bt / 0.055;
      else if (bt < 0.1) b = 1;
      else if (bt < 0.18) b = 1 - (bt - 0.1) / 0.08;
    }

    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(uResolution, canvas.width, canvas.height);
    gl.uniform2f(uLook, look.x, look.y);
    gl.uniform1f(uBlink, b);
    gl.uniform3f(uBody, ...options.body);
    gl.uniform3f(uEye, ...options.eye);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    if (live && !destroyed) raf = requestAnimationFrame(tick);
  }

  const ro = new ResizeObserver(() => {
    if (resize()) redraw();
  });
  if (canvas.parentElement) ro.observe(canvas.parentElement);
  const io = new IntersectionObserver(([entry]) => {
    onScreen = entry?.isIntersecting ?? true;
    wake();
  });
  io.observe(canvas);
  const onVisibility = () => wake();
  document.addEventListener('visibilitychange', onVisibility);
  mqReduce.addEventListener('change', onVisibility);

  // Without preventDefault the browser never hands the context back.
  const onLost = (e: Event) => {
    e.preventDefault();
    lost = true;
    cancelAnimationFrame(raf);
    raf = 0;
    canvas.style.visibility = 'hidden';
    options.onHasGl?.(false);
  };
  const onRestored = () => {
    if (destroyed || !initGl()) return;
    lost = false;
    canvas.style.visibility = '';
    options.onHasGl?.(true);
    wake();
  };
  canvas.addEventListener('webglcontextlost', onLost);
  canvas.addEventListener('webglcontextrestored', onRestored);

  resize();
  wake();

  return {
    setOptions(next) {
      options = { ...options, ...next };
      // A still (reduced-motion or off-screen) orb needs one frame for new colours.
      if (!raf) redraw();
    },
    destroy() {
      destroyed = true;
      cancelAnimationFrame(raf);
      raf = 0;
      ro.disconnect();
      io.disconnect();
      document.removeEventListener('visibilitychange', onVisibility);
      mqReduce.removeEventListener('change', onVisibility);
      window.removeEventListener('pointermove', onMove);
      canvas.removeEventListener('webglcontextlost', onLost);
      canvas.removeEventListener('webglcontextrestored', onRestored);
      if (lost) canvas.style.visibility = '';
      options.onHasGl?.(false);
      gl.deleteProgram(program);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
      gl.deleteBuffer(buf);
      // Free the GPU context once the canvas has left the page (browsers cap
      // live contexts). A canvas still in the page (Strict Mode replay) keeps it.
      const lose = gl.getExtension('WEBGL_lose_context');
      queueMicrotask(() => {
        if (!canvas.isConnected && !gl.isContextLost()) lose?.loseContext();
      });
    },
  };
}

const INK_FALLBACK: Rgb = [0.09, 0.09, 0.11];
const CANVAS_FALLBACK: Rgb = [1, 1, 1];

export interface LiveOrbProps {
  className?: string;
  /** Edge length in CSS pixels. */
  size?: number;
  /** Eyes follow the pointer. */
  interactive?: boolean;
  blink?: boolean;
}

export function LiveOrb({ className, size = 96, interactive = true, blink = true }: LiveOrbProps) {
  const { theme, mode } = useAppearance();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const instance = useRef<OrbInstance | null>(null);
  const [hasGl, setHasGl] = useState(false);
  const [colors, setColors] = useState<{ body: Rgb; eye: Rgb }>({ body: INK_FALLBACK, eye: CANVAS_FALLBACK });

  // The theme engine writes the variables in an effect; read them after it.
  useEffect(() => {
    const frame = requestAnimationFrame(() =>
      setColors({ body: themeColor('ink', INK_FALLBACK), eye: themeColor('canvas', CANVAS_FALLBACK) }),
    );
    return () => cancelAnimationFrame(frame);
  }, [theme, mode]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    instance.current = createLiveOrb(canvas, { ...colors, interactive, blink, onHasGl: setHasGl });
    return () => {
      instance.current?.destroy();
      instance.current = null;
    };
    // Mount once; later changes go through setOptions.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    instance.current?.setOptions({ ...colors, interactive, blink });
  }, [colors, interactive, blink]);

  return (
    <div aria-hidden data-testid="live-orb" className={cn('relative shrink-0', className)} style={{ width: size, height: size }}>
      {!hasGl && (
        <div className="absolute inset-[3%] overflow-hidden rounded-full" style={{ backgroundColor: css(colors.body) }}>
          <span className="absolute left-[31%] top-[34%] h-[28%] w-[13%] rounded-full" style={{ backgroundColor: css(colors.eye) }} />
          <span className="absolute left-[56%] top-[34%] h-[28%] w-[13%] rounded-full" style={{ backgroundColor: css(colors.eye) }} />
        </div>
      )}
      <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
    </div>
  );
}
