/**
 * Deterministic Puppeteer -> PNG -> FFmpeg renderer for canvas_shorts.
 *
 * Usage:
 *   npm install puppeteer
 *   node canvas_shorts/render.js video1_multiplying_balls --duration 5
 *   node canvas_shorts/render.js video2_golden_ball --seed 108
 */
const fs = require("fs");
const path = require("path");
const { spawnSync } = require("child_process");
const puppeteer = require("puppeteer");

function resolveFfmpeg() {
  const probe = spawnSync("ffmpeg", ["-version"], { stdio: "ignore" });
  if (probe.status === 0) return "ffmpeg";
  const py = spawnSync("python", ["-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], {
    encoding: "utf-8",
  });
  if (py.status === 0 && py.stdout.trim()) return py.stdout.trim();
  throw new Error("Could not find ffmpeg in PATH or via imageio-ffmpeg.");
}

async function main() {
  const name = process.argv[2];
  if (!name) throw new Error("Usage: node canvas_shorts/render.js <folder> [--duration 5] [--seed 42]");
  const args = process.argv.slice(3);
  const durIdx = args.indexOf("--duration");
  const maxSec = durIdx >= 0 ? parseFloat(args[durIdx + 1]) : null;
  const seedIdx = args.indexOf("--seed");
  const seed = seedIdx >= 0 ? args[seedIdx + 1] : "42";

  const root = path.resolve(__dirname, name);
  const framesDir = path.join(root, "_frames");
  fs.rmSync(framesDir, { recursive: true, force: true });
  fs.mkdirSync(framesDir, { recursive: true });

  const browser = await puppeteer.launch({
    headless: "new",
    // A machine that has no Chrome of its own can point at one it does
    // have. The standard variable is honoured so the same command
    // works in CI and on a laptop.
    executablePath: process.env.PUPPETEER_EXECUTABLE_PATH || undefined,
    args: ["--no-sandbox", "--disable-setuid-sandbox"],
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 720, height: 1280, deviceScaleFactor: 1 });
  const url = `file://${path.join(root, "index.html")}?seed=${seed}`;
  await page.goto(url, { waitUntil: "load" });

  // The page says how many frames it has and how fast they are meant to
  // be shown. Asking the page keeps the video the same length as the
  // drawing: a page that counts in 30 fps is not played back at 60.
  const meta = await page.evaluate(() => ({
    frames: window.__TOTAL_FRAMES,
    fps: window.__FPS || 60,
  }));
  const totalFrames = meta.frames;
  const fps = meta.fps;
  const framesToRender = maxSec ? Math.min(totalFrames, Math.round(maxSec * fps)) : totalFrames;
  console.log(
    `Rendering ${name}: ${framesToRender} frames at ${fps} fps ` +
    `(${(framesToRender / fps).toFixed(1)}s) seed=${seed}`
  );

  for (let i = 0; i < framesToRender; i++) {
    const outPng = path.join(framesDir, `f_${String(i).padStart(5, "0")}.png`);
    await page.screenshot({ path: outPng });
    if (i < framesToRender - 1) await page.evaluate(() => window.__stepFrame());
    if (i % fps === 0) console.log(`  frame ${i}/${framesToRender}`);
  }

  const events = await page.evaluate(() => window.__AUDIO_EVENTS || []);
  await browser.close();

  const eventsPath = path.join(root, "events.json");
  const wavPath = path.join(root, "audio.wav");
  const mp4Path = path.join(root, maxSec ? `${name}_preview_${maxSec}s.mp4` : `${name}.mp4`);
  fs.writeFileSync(eventsPath, JSON.stringify(events, null, 2));

  spawnSync("python", [path.join(__dirname, "synth_audio.py"), eventsPath, String(framesToRender / fps), wavPath], { stdio: "inherit" });
  const ffmpegBin = resolveFfmpeg();
  const res = spawnSync(ffmpegBin, [
    "-y",
    "-framerate", String(fps),
    "-i", path.join(framesDir, "f_%05d.png"),
    "-i", wavPath,
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20",
    "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
    mp4Path,
  ], { encoding: "utf-8" });

  if (res.error || res.status !== 0) {
    console.error("ffmpeg error:", res.error || "");
    console.error("ffmpeg stderr:", (res.stderr || "").slice(-1500));
    throw new Error(`ffmpeg failed (status=${res.status})`);
  }
  console.log("Done ->", mp4Path);
}

main().catch((err) => { console.error(err); process.exit(1); });
