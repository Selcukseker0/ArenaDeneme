/**
 * Canvas sayfasini gercek bir canvas'a cizer ve kareleri PNG olarak yazar.
 *
 * Chrome gerekmez: sayfanin cizim kodu 2D API uyumlu oldugu icin
 * @napi-rs/canvas'a baglanir. Boylece bir videonun gercekten ne
 * gorundugu, yayinlamadan once gorulebilir.
 *
 * Kullanim:
 *   node canvas_shorts/render_frames.js video15_satranc_mate --seed 42 \
 *       --out /tmp/frames --at 0,250,500,900
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

function loadCanvas() {
  try {
    return require("@napi-rs/canvas");
  } catch (err) {
    console.error(
      "canvas bulunamadi: cd canvas_shorts && npm install --no-save @napi-rs/canvas"
    );
    process.exit(2);
  }
}

function main() {
  const folder = process.argv[2];
  if (!folder) {
    console.error("Usage: node canvas_shorts/render_frames.js <folder> [--seed 42] [--out DIR] [--at 0,100]");
    process.exit(2);
  }
  const args = process.argv.slice(3);
  const get = (flag, fallback) => {
    const i = args.indexOf(flag);
    return i >= 0 ? args[i + 1] : fallback;
  };
  const seed = get("--seed", "42");
  const outDir = get("--out", path.join(__dirname, folder, "_preview"));
  const at = get("--at", "")
    .split(",")
    .filter((s) => s !== "")
    .map(Number);

  const { createCanvas } = loadCanvas();
  const file = path.resolve(__dirname, folder, "index.html");
  const html = fs.readFileSync(file, "utf-8");
  const match = html.match(/<script>([\s\S]*?)<\/script>/);
  if (!match) throw new Error(`${folder}: <script> bulunamadı`);

  const canvasEl = createCanvas(720, 1280);
  const sandbox = {
    console,
    document: { getElementById: () => canvasEl },
    location: { search: `?seed=${seed}` },
    URLSearchParams,
    Math,
    JSON,
    window: {},
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(match[1], sandbox, { filename: `${folder}/index.html` });

  const win = sandbox.window;
  const total = win.__TOTAL_FRAMES;
  const fps = win.__FPS || 60;

  fs.mkdirSync(outDir, { recursive: true });
  const wanted = new Set(at.length ? at : [0]);
  const written = [];
  const problems = [];

  // Yerlesim kontrolu. Arka plan opak oldugu icin alfa degil renk
  // karsilastirilir. Iki sey bozulursa gorunur:
  //   - yazi cerceveye tasar (kenara yakinlasir)
  //   - yazi ortalanmaz (sola dayanir, saga dogru kacar)
  // Ikincisi daha sinsidir: metin cerceveye sigar ama yarisinda
  // durur ve "kesilmis" gorunur.
  const MARGIN = 8;
  // Metin gibi pikseller aranir. Onceki "her sey farkli" yaklasimi
  // arka plan desenini (radial hale, ahsap gradyani) metin saniyor
  // ve yanlis pozitif uretiyordu; parlaklik esigi onu eler.
  const bands = [
    { name: "baslik", y0: 44, y1: 108 },
    { name: "alt baslik", y0: 112, y1: 148 },
    { name: "soru", y0: 856, y1: 916 },
  ];
  const checkLayout = (frame) => {
    const d = canvasEl.getContext("2d").getImageData(0, 0, 720, 1280).data;
    const differs = (i) => {
      const r = d[i * 4], g = d[i * 4 + 1], b = d[i * 4 + 2];
      return (r + g + b) / 3 > 90;
    };
    for (const band of bands) {
      let min = 720, max = -1;
      for (let y = band.y0; y < band.y1; y++) {
        for (let x = 0; x < 720; x++) {
          if (differs(y * 720 + x)) {
            if (x < min) min = x;
            if (x > max) max = x;
          }
        }
      }
      if (max < 0) continue; // bu bantta yazi yok
      if (min < MARGIN || max > 719 - MARGIN) {
        problems.push(
          `kare ${frame}: ${band.name} cerceveye tasti (${min}..${max})`
        );
      } else if (Math.abs((min + max) / 2 - 360) > 28) {
        problems.push(
          `kare ${frame}: ${band.name} ortalanmadi (${min}..${max}, merkez ` +
            `${Math.round((min + max) / 2)})`
        );
      }
    }
  };

  const lastWanted = at.length ? Math.max(...at) : 0;
  for (let i = 0; i <= lastWanted && i < total; i++) {
    if (wanted.has(i)) {
      const name = `frame_${String(i).padStart(5, "0")}.png`;
      fs.writeFileSync(path.join(outDir, name), canvasEl.toBuffer("image/png"));
      written.push(name);
      checkLayout(i);
    }
    win.__stepFrame();
  }
  console.log(
    `OK ${folder}: ${total} kare (${fps} fps), yazilan: ${written.join(", ") || "(yok)"}`
  );
  if (problems.length) {
    console.error(`YERLESIM HATASI: ${folder} -> ${problems.join("; ")}`);
    process.exitCode = 1;
  }
}

main();
