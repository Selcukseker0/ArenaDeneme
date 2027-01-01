/**
 * Run a canvas short without a browser and report what it actually does.
 *
 * Usage:
 *   node canvas_shorts/audit.js video11_bilmece_topu --seed 42
 *   node canvas_shorts/audit.js video11_bilmece_topu --seed 42 --json
 *
 * Why this exists
 * ---------------
 * The Canvas channel is the one channel whose pictures are drawn by hand.
 * Every other channel ships a file that somebody or something else made,
 * and the file can be read back and checked. A canvas short is code, and
 * code that looks right in an editor can still draw the wrong thing: a
 * riddle whose answer is painted in the colour of a ball that is not the
 * one being asked about, a machine that says a cell divides but never
 * divides it, a video that is silent because nothing ever happened.
 *
 * Those mistakes cannot be caught by reading the source, and they cannot
 * be caught by watching the finished upload either, because by then it
 * is on the channel. So the drawing is executed here, with a recording
 * canvas in place of the real one, and the facts are written down:
 *
 *   - which text is drawn, in which colour, at which size and place;
 *   - which shapes are filled and where they are;
 *   - which sound effects the video asks for, and when;
 *   - how much of the picture moves from one frame to the next.
 *
 * Nothing here renders pixels. The point is to read the *decisions* the
 * drawing makes, which is exactly where the mistakes were.
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const CANVAS_WIDTH = 720;
const CANVAS_HEIGHT = 1280;

// A bold sans-serif face. The widths are an estimate, close enough to
// catch text that runs past the edge of the frame.
const CHAR_WIDTH = {
  default: 0.58,
  narrow: 0.3,
  wide: 0.92,
};
const NARROW = new Set("iljtIf.,:;'!|[]()·-");
const WIDE = new Set("MWmw@%");

function estimateTextWidth(text, sizePx) {
  let units = 0;
  for (const ch of String(text)) {
    if (ch === " ") units += 0.3;
    else if (NARROW.has(ch)) units += CHAR_WIDTH.narrow;
    else if (WIDE.has(ch)) units += CHAR_WIDTH.wide;
    else units += CHAR_WIDTH.default;
  }
  return units * sizePx;
}

function parseFontSize(font) {
  const m = /(\d+(?:\.\d+)?)px/.exec(String(font || ""));
  return m ? parseFloat(m[1]) : 10;
}

/**
 * A canvas context that writes down what it is told to draw.
 *
 * The real context paints pixels. This one keeps the calls, because the
 * questions that matter here are "which colour was that text", "where
 * was that ball" and "did anything move" - all of which are decided
 * before a single pixel exists.
 */
function makeRecordingContext(canvasWidth, canvasHeight) {
  const ops = [];
  const state = {
    fillStyle: "#000000",
    strokeStyle: "#000000",
    font: "10px sans-serif",
    textAlign: "start",
    textBaseline: "alphabetic",
    globalAlpha: 1,
    lineWidth: 1,
  };
  const stack = [];
  let path = [];

  // The picture is drawn through a transform: a drawing may move the
  // origin, turn it or zoom in before it writes a word. Where the word
  // really lands on the screen is the transform applied to the place it
  // was written, so the transform is kept and used.
  const transform = { a: 1, b: 0, c: 0, d: 1, e: 0, f: 0 };
  const transformStack = [];

  const applyTransform = (x, y) => ({
    x: transform.a * x + transform.c * y + transform.e,
    y: transform.b * x + transform.d * y + transform.f,
  });
  // How much the transform stretches the picture. A word written under
  // a zoom is a bigger word on the screen.
  const scaleFactor = () =>
    Math.sqrt(Math.abs(transform.a * transform.d - transform.b * transform.c)) || 1;

  const currentPathPoints = () => path;

  const ctx = {
    // -- state -----------------------------------------------------------
    save() {
      stack.push({ ...state });
      transformStack.push({ ...transform });
    },
    restore() {
      const prev = stack.pop();
      if (prev) Object.assign(state, prev);
      const t = transformStack.pop();
      if (t) Object.assign(transform, t);
    },
    translate(x, y) {
      transform.e += transform.a * x + transform.c * y;
      transform.f += transform.b * x + transform.d * y;
    },
    rotate(angle) {
      const cos = Math.cos(angle);
      const sin = Math.sin(angle);
      const { a, b, c, d } = transform;
      transform.a = a * cos + c * sin;
      transform.b = b * cos + d * sin;
      transform.c = a * -sin + c * cos;
      transform.d = b * -sin + d * cos;
    },
    scale(sx, sy) {
      transform.a *= sx;
      transform.b *= sx;
      transform.c *= sy;
      transform.d *= sy;
    },
    setLineDash() {},
    get lineDashOffset() {
      return 0;
    },
    set lineDashOffset(_v) {},

    // -- path ------------------------------------------------------------
    beginPath() {
      path = [];
    },
    moveTo(x, y) {
      const p = applyTransform(x, y);
      path.push({ x: p.x, y: p.y, r: 0 });
    },
    lineTo(x, y) {
      const p = applyTransform(x, y);
      path.push({ x: p.x, y: p.y, r: 0 });
    },
    bezierCurveTo(x1, y1, x2, y2, x3, y3) {
      const a = applyTransform(x1, y1);
      const b = applyTransform(x3, y3);
      path.push({ x: a.x, y: a.y, r: 0 });
      path.push({ x: b.x, y: b.y, r: 0 });
    },
    arc(x, y, r) {
      const p = applyTransform(x, y);
      path.push({ x: p.x, y: p.y, r: r * scaleFactor() });
    },
    arcTo(x1, y1, x2, y2) {
      const a = applyTransform(x1, y1);
      const b = applyTransform(x2, y2);
      path.push({ x: a.x, y: a.y, r: 0 });
      path.push({ x: b.x, y: b.y, r: 0 });
    },
    quadraticCurveTo(x1, y1, x2, y2) {
      const a = applyTransform(x1, y1);
      const b = applyTransform(x2, y2);
      path.push({ x: a.x, y: a.y, r: 0 });
      path.push({ x: b.x, y: b.y, r: 0 });
    },
    rect(x, y, w, h) {
      const p = applyTransform(x + w / 2, y + h / 2);
      path.push({ x: p.x, y: p.y, r: (Math.max(w, h) / 2) * scaleFactor() });
    },
    clip() {},
    ellipse(x, y, rx, ry) {
      const p = applyTransform(x, y);
      path.push({ x: p.x, y: p.y, r: Math.max(rx, ry) * scaleFactor() });
    },
    roundRect(x, y, w, h) {
      const p = applyTransform(x + w / 2, y + h / 2);
      path.push({ x: p.x, y: p.y, r: (Math.max(w, h) / 2) * scaleFactor() });
    },
    closePath() {},

    // -- painting --------------------------------------------------------
    fill() {
      const pts = currentPathPoints();
      if (!pts.length) return;
      ops.push({
        kind: "shape",
        style: "fill",
        color: state.fillStyle,
        ...centroidOf(pts),
      });
      path = [];
    },
    stroke() {
      const pts = currentPathPoints();
      if (!pts.length) return;
      ops.push({
        kind: "shape",
        style: "stroke",
        color: state.strokeStyle,
        ...centroidOf(pts),
      });
      path = [];
    },
    fillRect(x, y, w, h) {
      const p = applyTransform(x + w / 2, y + h / 2);
      ops.push({
        kind: "shape",
        style: "fillRect",
        color: state.fillStyle,
        x: p.x,
        y: p.y,
        r: (Math.max(w, h) / 2) * scaleFactor(),
      });
    },
    strokeRect(x, y, w, h) {
      const p = applyTransform(x + w / 2, y + h / 2);
      ops.push({
        kind: "shape",
        style: "strokeRect",
        color: state.strokeStyle,
        x: p.x,
        y: p.y,
        r: (Math.max(w, h) / 2) * scaleFactor(),
      });
    },
    fillText(text, x, y) {
      // The word is measured and placed where it really lands: the
      // transform may have moved or zoomed the origin it was written
      // from, and a word that runs off the screen has to be caught
      // where it is drawn, not where it was written.
      const size = parseFontSize(state.font) * scaleFactor();
      const width = estimateTextWidth(text, size);
      const align = state.textAlign;
      let left = x;
      if (align === "center") left = x - width / 2;
      else if (align === "right" || align === "end") left = x - width;
      const placed = applyTransform(left, y);
      const placedRight = applyTransform(left + width, y);
      const placedTop = applyTransform(left, y - size * 0.8);
      const placedBottom = applyTransform(left, y + size * 0.25);
      ops.push({
        kind: "text",
        text: String(text),
        color: state.fillStyle,
        size,
        x: placed.x,
        y: placed.y,
        left: Math.min(placed.x, placedRight.x),
        right: Math.max(placed.x, placedRight.x),
        top: Math.min(placedTop.y, placedBottom.y),
        bottom: Math.max(placedTop.y, placedBottom.y),
      });
    },
    strokeText(text, x, y) {
      ctx.fillText(text, x, y);
    },
    measureText(text) {
      return { width: estimateTextWidth(text, parseFontSize(state.font)) };
    },
    drawImage(image, x, y, w, h) {
      const dw = w === undefined ? (image && image.width) || 0 : w;
      const dh = h === undefined ? (image && image.height) || 0 : h;
      const p = applyTransform(x + dw / 2, y + dh / 2);
      ops.push({
        kind: "shape",
        style: "image",
        color: state.fillStyle,
        x: p.x,
        y: p.y,
        r: (Math.max(dw, dh) / 2) * scaleFactor(),
      });
    },
    createRadialGradient() {
      return { addColorStop() {} };
    },
    createLinearGradient() {
      return { addColorStop() {} };
    },
    createPattern() {
      return null;
    },
  };

  // fillStyle, strokeStyle and font are plain properties on the real
  // context. They are defined here so the recording keeps them.
  for (const key of ["fillStyle", "strokeStyle", "font", "textAlign", "textBaseline", "globalAlpha", "lineWidth"]) {
    Object.defineProperty(ctx, key, {
      get() {
        return state[key];
      },
      set(v) {
        state[key] = v;
      },
      enumerable: true,
    });
  }

  return { ctx, ops, state };
}

function centroidOf(pts) {
  let sx = 0;
  let sy = 0;
  let maxR = 0;
  for (const p of pts) {
    sx += p.x;
    sy += p.y;
    if (p.r > maxR) maxR = p.r;
  }
  const x = sx / pts.length;
  const y = sy / pts.length;
  let spread = 0;
  for (const p of pts) spread = Math.max(spread, Math.hypot(p.x - x, p.y - y));
  return { x, y, r: Math.max(maxR, spread) };
}

/**
 * Run one canvas short and collect everything it does.
 */
function audit(folder, seed, maxFrames) {
  const root = path.resolve(__dirname, folder);
  const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
  const match = /<script>([\s\S]*?)<\/script>/.exec(html);
  if (!match) throw new Error(`${folder}: no inline script to run`);
  const script = match[1];

  const { ctx, ops } = makeRecordingContext(CANVAS_WIDTH, CANVAS_HEIGHT);
  const canvas = {
    width: CANVAS_WIDTH,
    height: CANVAS_HEIGHT,
    getContext: () => ctx,
  };

  const sandbox = {
    document: {
      getElementById: () => canvas,
      createElement: () => ({ ...canvas, getContext: () => ctx }),
    },
    location: { search: `?seed=${seed}` },
    // The pages read their seed from the query string, so the sandbox
    // has to know how to parse one.
    URLSearchParams,
    console,
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(script, sandbox, { filename: `${folder}/index.html` });

  const fps = sandbox.__FPS || 60;
  const totalFrames = sandbox.__TOTAL_FRAMES || 0;
  const frames = Math.min(totalFrames, maxFrames || totalFrames);

  const framesOut = [];
  const fingerprints = [];
  let prevShapes = [];
  let changedPrimitives = 0;
  let movedPrimitives = 0;
  let movedPixels = 0;

  for (let i = 0; i < frames; i++) {
    ops.length = 0;
    if (i > 0) sandbox.__stepFrame();

    const texts = [];
    const shapes = [];
    for (const op of ops) {
      if (op.kind === "text") texts.push(op);
      else shapes.push(op);
    }

    // How much moved compared with the previous frame. A drawing that
    // only changes its text is a slideshow; a physics toy changes shape
    // and place on every frame, and that is what people stay to watch.
    // The threshold is deliberately tiny: a shape that creeps a
    // hundredth of a pixel per frame is still creeping, and the
    // difference between creeping and moving is the difference between
    // a picture and an animation.
    let frameChanged = 0;
    let frameMoved = 0;
    let framePixels = 0;
    const count = Math.max(shapes.length, prevShapes.length);
    for (let k = 0; k < count; k++) {
      const a = prevShapes[k];
      const b = shapes[k];
      if (!a || !b) {
        frameChanged += 1;
        continue;
      }
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      const colorChanged = a.color !== b.color;
      const sizeChanged = a.r !== b.r;
      if (d > 0.001) {
        frameChanged += 1;
        frameMoved += 1;
        framePixels += d;
      } else if (colorChanged || sizeChanged) {
        frameChanged += 1;
      }
    }
    changedPrimitives += frameChanged;
    movedPrimitives += frameMoved;
    movedPixels += framePixels;
    prevShapes = shapes;

    // The fingerprint of the frame: a short number that says what the
    // picture looked like. Two runs of the same drawing with different
    // seeds have to leave different fingerprints behind, otherwise the
    // second video is the first video again and nobody watches it
    // twice. It is written for every frame, not only for the frames
    // that carry a word, because the picture is what is compared.
    let fingerprint = 0x811c9dc5;
    for (const s of shapes) {
      const px = Math.round(s.x);
      const py = Math.round(s.y);
      for (const part of [px, py]) {
        fingerprint ^= part & 0xffff;
        fingerprint = Math.imul(fingerprint, 0x01000193) >>> 0;
        fingerprint ^= (part >> 16) & 0xffff;
        fingerprint = Math.imul(fingerprint, 0x01000193) >>> 0;
      }
    }
    fingerprints.push(fingerprint);

    // Only the frames that carry a word are kept, and of those only the
    // text and the colours that are on the screen. A video that draws
    // ten thousand balls a frame would otherwise write a hundred
    // megabytes of JSON, and the check only ever needs to know which
    // words were written and in which colours the picture was made.
    if (texts.length) {
      const colors = [];
      for (const s of shapes) {
        if (!colors.includes(s.color)) colors.push(s.color);
      }
      framesOut.push({
        frame: i,
        t: +(i / fps).toFixed(4),
        texts,
        colors,
        shapeCount: shapes.length,
      });
    }
  }

  const audio = (sandbox.__AUDIO_EVENTS || []).map((e) => ({
    t: +Number(e.t).toFixed(4),
    type: e.type,
  }));

  // A quiz says what it means with colours: the word that is the answer
  // is painted in the colour of the shape it belongs to. The drawing
  // writes down what it promised, so the check can compare the promise
  // with the picture.
  const contract = sandbox.__ANSWER_CONTRACT__ || null;
  let answerContract = null;
  if (contract && contract.answer) {
    answerContract = {
      answer: String(contract.answer),
      color: contract.color ? String(contract.color) : "",
      ballColor: contract.ballColor ? String(contract.ballColor) : "",
      shown: contract.shown !== false,
    };
  }

  return {
    folder,
    seed: Number(seed),
    fps,
    totalFrames,
    auditedFrames: frames,
    audio,
    answerContract,
    frames: framesOut,
    fingerprints,
    motion: {
      changedPrimitivesPerSecond:
        frames > 1 ? +(changedPrimitives / (frames / fps)).toFixed(2) : 0,
      movedPrimitivesPerSecond:
        frames > 1 ? +(movedPrimitives / (frames / fps)).toFixed(2) : 0,
      meanSpeedPxPerSecond:
        movedPrimitives > 0 ? +((movedPixels / movedPrimitives) * fps).toFixed(2) : 0,
      totalMovedPxPerSecond: frames > 1 ? +(movedPixels / (frames / fps)).toFixed(2) : 0,
    },
  };
}

function main() {
  const args = process.argv.slice(2);
  const folder = args[0];
  if (!folder) {
    console.error("Usage: node canvas_shorts/audit.js <folder> [--seed N] [--json] [--frames N]");
    process.exit(2);
  }
  const seedIdx = args.indexOf("--seed");
  const seed = seedIdx >= 0 ? args[seedIdx + 1] : "42";
  const framesIdx = args.indexOf("--frames");
  const maxFrames = framesIdx >= 0 ? parseInt(args[framesIdx + 1], 10) : undefined;
  const asJson = args.includes("--json");

  const result = audit(folder, seed, maxFrames);
  if (asJson) {
    process.stdout.write(JSON.stringify(result));
    return;
  }

  console.log(`${folder} (seed ${seed})`);
  console.log(`  frames: ${result.auditedFrames} @ ${result.fps} fps`);
  console.log(
    `  motion: ${result.motion.changedPrimitivesPerSecond} changed/s, ` +
      `${result.motion.movedPrimitivesPerSecond} moved/s, ` +
      `${result.motion.meanSpeedPxPerSecond} px/s`
  );
  const byType = {};
  for (const e of result.audio) byType[e.type] = (byType[e.type] || 0) + 1;
  console.log(`  audio: ${result.audio.length} events ${JSON.stringify(byType)}`);
  const last = result.frames[result.frames.length - 1];
  if (last) {
    console.log("  texts on the last frame:");
    for (const t of last.texts) {
      console.log(`    ${String(t.text).padEnd(34)} ${t.color} ${t.size}px`);
    }
  }
}

if (require.main === module) {
  try {
    main();
  } catch (err) {
    console.error(`audit failed: ${err.message}`);
    process.exit(1);
  }
}

module.exports = { audit, estimateTextWidth, parseFontSize };
