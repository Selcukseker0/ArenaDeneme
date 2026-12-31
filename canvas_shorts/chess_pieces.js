/**
 * Satranc tahtasi ve taslar.
 *
 * Taslar font glifiyle degil, vektor yolla cizilir: glif her makinede
 * farkli gorunur, bazi sistemlerde hic yoktur. Vektor her yerde ayni
 * gorunur ve kutuphaneden bagimsizdir.
 *
 * Cizim birim kutu (0..1) uzerinde yapilir; cagri icin boyut verilir.
 */
const CHESS_ART = (() => {
  const LIGHT = "#e7d9bd";
  const LIGHT_2 = "#d6c19c";
  const DARK = "#a97c4e";
  const DARK_2 = "#8a5f36";
  const FRAME = "#5d3a1c";
  const FRAME_2 = "#7a4f28";
  const WHITE_FILL = "#f6f1e6";
  const WHITE_LINE = "#241c12";
  const BLACK_FILL = "#2f2a24";
  const BLACK_LINE = "#0d0b08";

  // Bir parcayi dolgu + cizgi ile cizer.
  function paint(ctx, path, fill, line, lw) {
    ctx.save();
    ctx.beginPath();
    path(ctx);
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.lineWidth = lw;
    ctx.strokeStyle = line;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.stroke();
    ctx.restore();
  }

  function circle(ctx, cx, cy, r) {
    ctx.moveTo(cx + r, cy);
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
  }

  function base(ctx, x0, x1, y, h) {
    // Ortak taban: her tas bununla biter.
    ctx.moveTo(x0, y);
    ctx.lineTo(x1, y);
    ctx.lineTo(x1 + 0.03, y + h);
    ctx.lineTo(x0 - 0.03, y + h);
    ctx.closePath();
  }

  // --- taslar (birim kutu) ------------------------------------------------

  const PAWN = (ctx) => {
    circle(ctx, 0.5, 0.26, 0.115);
  };
  const PAWN_BODY = (ctx) => {
    ctx.moveTo(0.395, 0.36);
    ctx.bezierCurveTo(0.395, 0.5, 0.31, 0.62, 0.29, 0.74);
    ctx.lineTo(0.71, 0.74);
    ctx.bezierCurveTo(0.69, 0.62, 0.605, 0.5, 0.605, 0.36);
    ctx.closePath();
  };

  const ROOK_TOP = (ctx) => {
    // Mazgallar.
    ctx.moveTo(0.27, 0.11);
    ctx.lineTo(0.27, 0.25);
    ctx.lineTo(0.73, 0.25);
    ctx.lineTo(0.73, 0.11);
    ctx.lineTo(0.645, 0.11);
    ctx.lineTo(0.645, 0.17);
    ctx.lineTo(0.57, 0.17);
    ctx.lineTo(0.57, 0.11);
    ctx.lineTo(0.43, 0.11);
    ctx.lineTo(0.43, 0.17);
    ctx.lineTo(0.355, 0.17);
    ctx.lineTo(0.355, 0.11);
    ctx.closePath();
  };
  const ROOK_BODY = (ctx) => {
    ctx.moveTo(0.325, 0.25);
    ctx.lineTo(0.675, 0.25);
    ctx.bezierCurveTo(0.66, 0.45, 0.63, 0.62, 0.66, 0.74);
    ctx.lineTo(0.34, 0.74);
    ctx.bezierCurveTo(0.37, 0.62, 0.34, 0.45, 0.325, 0.25);
    ctx.closePath();
  };

  const KNIGHT = (ctx) => {
    // At basi: sola bakan, yele sekilli.
    ctx.moveTo(0.30, 0.75);
    ctx.bezierCurveTo(0.34, 0.63, 0.30, 0.55, 0.20, 0.47);
    ctx.bezierCurveTo(0.13, 0.41, 0.16, 0.31, 0.27, 0.27);
    ctx.lineTo(0.235, 0.135);
    ctx.lineTo(0.375, 0.195);
    ctx.lineTo(0.455, 0.105);
    ctx.lineTo(0.525, 0.215);
    ctx.bezierCurveTo(0.63, 0.30, 0.685, 0.45, 0.655, 0.62);
    ctx.lineTo(0.64, 0.75);
    ctx.closePath();
  };
  const KNIGHT_EYE = (ctx) => {
    circle(ctx, 0.315, 0.335, 0.035);
  };

  const BISHOP_HEAD = (ctx) => {
    ctx.moveTo(0.5, 0.085);
    ctx.bezierCurveTo(0.63, 0.26, 0.66, 0.42, 0.5, 0.55);
    ctx.bezierCurveTo(0.34, 0.42, 0.37, 0.26, 0.5, 0.085);
    ctx.closePath();
  };
  const BISHOP_SLIT = (ctx) => {
    ctx.moveTo(0.545, 0.235);
    ctx.lineTo(0.435, 0.42);
  };
  const BISHOP_BODY = (ctx) => {
    ctx.moveTo(0.345, 0.55);
    ctx.lineTo(0.655, 0.55);
    ctx.bezierCurveTo(0.64, 0.64, 0.62, 0.70, 0.645, 0.75);
    ctx.lineTo(0.355, 0.75);
    ctx.bezierCurveTo(0.38, 0.70, 0.36, 0.64, 0.345, 0.55);
    ctx.closePath();
  };

  const QUEEN_CROWN = (ctx) => {
    // Alti uclu taç.
    const pts = [
      [0.245, 0.42], [0.285, 0.17], [0.375, 0.34], [0.5, 0.10],
      [0.625, 0.34], [0.715, 0.17], [0.755, 0.42],
    ];
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.lineTo(0.755, 0.50);
    ctx.lineTo(0.245, 0.50);
    ctx.closePath();
  };
  const QUEEN_BODY = (ctx) => {
    ctx.moveTo(0.285, 0.50);
    ctx.lineTo(0.715, 0.50);
    ctx.bezierCurveTo(0.68, 0.62, 0.655, 0.70, 0.675, 0.76);
    ctx.lineTo(0.325, 0.76);
    ctx.bezierCurveTo(0.345, 0.70, 0.32, 0.62, 0.285, 0.50);
    ctx.closePath();
  };

  const KING_CROSS = (ctx) => {
    ctx.moveTo(0.465, 0.045);
    ctx.lineTo(0.535, 0.045);
    ctx.lineTo(0.535, 0.115);
    ctx.lineTo(0.605, 0.115);
    ctx.lineTo(0.605, 0.185);
    ctx.lineTo(0.535, 0.185);
    ctx.lineTo(0.535, 0.255);
    ctx.lineTo(0.465, 0.255);
    ctx.lineTo(0.465, 0.185);
    ctx.lineTo(0.395, 0.185);
    ctx.lineTo(0.395, 0.115);
    ctx.lineTo(0.465, 0.115);
    ctx.closePath();
  };
  const KING_CROWN = (ctx) => {
    ctx.moveTo(0.29, 0.255);
    ctx.bezierCurveTo(0.29, 0.40, 0.36, 0.47, 0.5, 0.47);
    ctx.bezierCurveTo(0.64, 0.47, 0.71, 0.40, 0.71, 0.255);
    ctx.closePath();
  };
  const KING_BODY = (ctx) => {
    ctx.moveTo(0.30, 0.47);
    ctx.lineTo(0.70, 0.47);
    ctx.bezierCurveTo(0.67, 0.60, 0.65, 0.70, 0.67, 0.76);
    ctx.lineTo(0.33, 0.76);
    ctx.bezierCurveTo(0.35, 0.70, 0.33, 0.60, 0.30, 0.47);
    ctx.closePath();
  };

  /** Bir tas cizer. sym: 'KQRBNP' kucuk harf siyah. */
  function drawPiece(ctx, sym, x, y, size) {
    const white = sym === sym.toUpperCase();
    const fill = white ? WHITE_FILL : BLACK_FILL;
    const line = white ? WHITE_LINE : BLACK_LINE;
    // Cizgi kalinligi birim uzayinda verilir: ctx.scale(size,size)
    // yapildigi icin piksel degeri 100 katina cikardi.
    const lw = 0.036;
    const u = (px, py) => [x + px * size, y + py * size];

    ctx.save();
    // Golge: taslar tabladan kalkar.
    // Gölge de ctx.scale ile ölçeklenir: degerler birim uzayinda
    // verilmeli, yoksa piksel degeri size katina cikar.
    ctx.shadowColor = "rgba(0,0,0,0.30)";
    ctx.shadowBlur = 0.06;
    ctx.shadowOffsetY = 0.03;
    // (0,0) -> (x,y), birim kutu -> size piksel.
    ctx.translate(x, y);
    ctx.scale(size, size);

    const kind = sym.toUpperCase();
    if (kind === "P") {
      paint(ctx, PAWN, fill, line, lw);
      paint(ctx, PAWN_BODY, fill, line, lw);
      paint(ctx, (c) => base(c, 0.245, 0.755, 0.74, 0.085), fill, line, lw);
    } else if (kind === "R") {
      paint(ctx, ROOK_TOP, fill, line, lw);
      paint(ctx, ROOK_BODY, fill, line, lw);
      paint(ctx, (c) => base(c, 0.225, 0.775, 0.74, 0.085), fill, line, lw);
    } else if (kind === "N") {
      paint(ctx, KNIGHT, fill, line, lw);
      paint(ctx, KNIGHT_EYE, white ? WHITE_LINE : WHITE_FILL, line, lw * 0.6);
      paint(ctx, (c) => base(c, 0.245, 0.755, 0.74, 0.085), fill, line, lw);
    } else if (kind === "B") {
      paint(ctx, BISHOP_HEAD, fill, line, lw);
      paint(ctx, BISHOP_BODY, fill, line, lw);
      paint(ctx, (c) => base(c, 0.245, 0.755, 0.74, 0.085), fill, line, lw);
      // Mitredeki yarik.
      ctx.save();
      ctx.beginPath();
      BISHOP_SLIT(ctx);
      ctx.strokeStyle = line;
      ctx.lineWidth = lw * 1.1;
      ctx.lineCap = "round";
      ctx.stroke();
      ctx.restore();
    } else if (kind === "Q") {
      paint(ctx, QUEEN_CROWN, fill, line, lw);
      paint(ctx, QUEEN_BODY, fill, line, lw);
      paint(ctx, (c) => base(c, 0.225, 0.775, 0.74, 0.085), fill, line, lw);
      // Tac tepelerindeki topuzlar.
      ctx.save();
      ctx.fillStyle = fill;
      ctx.strokeStyle = line;
      ctx.lineWidth = lw * 0.8;
      for (const p of [[0.285, 0.155], [0.5, 0.085], [0.715, 0.155]]) {
        ctx.beginPath();
        circle(ctx, p[0], p[1], 0.045);
        ctx.fill();
        ctx.stroke();
      }
      ctx.restore();
    } else if (kind === "K") {
      paint(ctx, KING_CROSS, fill, line, lw);
      paint(ctx, KING_CROWN, fill, line, lw);
      paint(ctx, KING_BODY, fill, line, lw);
      paint(ctx, (c) => base(c, 0.225, 0.775, 0.74, 0.085), fill, line, lw);
    }
    ctx.restore();
  }

  /**
   * Tahtayi cizer.
   * rows: ust satir rank 8, her satir 8 kare (null veya tas simgesi).
   * marks: {type:'square'|'arrow', ...}
   */
  function drawBoard(ctx, opts) {
    const { x: bx, y: by, size: sq, rows, marks, coordinates } = opts;
    const board = sq * 8;

    // Cerceve: ahsap bir kenar.
    const pad = sq * 0.16;
    ctx.save();
    const frame = ctx.createLinearGradient(bx - pad, by - pad, bx + board + pad, by + board + pad);
    frame.addColorStop(0, FRAME_2);
    frame.addColorStop(1, FRAME);
    ctx.fillStyle = frame;
    ctx.beginPath();
    const r = pad * 0.55;
    ctx.moveTo(bx - pad + r, by - pad);
    ctx.arcTo(bx + board + pad, by - pad, bx + board + pad, by + board + pad, r);
    ctx.arcTo(bx + board + pad, by + board + pad, bx - pad, by + board + pad, r);
    ctx.arcTo(bx - pad, by + board + pad, bx - pad, by - pad, r);
    ctx.arcTo(bx - pad, by - pad, bx + board + pad, by - pad, r);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(0,0,0,0.35)";
    ctx.lineWidth = Math.max(1, sq * 0.02);
    ctx.stroke();
    ctx.restore();

    // Kareler: duz renk yerine hafif ahsap gradyan.
    for (let r = 0; r < 8; r++) {
      for (let f = 0; f < 8; f++) {
        const x = bx + f * sq;
        const y = by + r * sq;
        const light = (r + f) % 2 === 0;
        const g = ctx.createLinearGradient(x, y, x + sq, y + sq);
        g.addColorStop(0, light ? LIGHT : DARK);
        g.addColorStop(1, light ? LIGHT_2 : DARK_2);
        ctx.fillStyle = g;
        ctx.fillRect(x, y, sq, sq);
        const sym = rows[r][f];
        if (sym) drawPiece(ctx, sym, x, y, sq);
      }
    }

    // Isaretler: once kare, sonra ok (ok tasin uzerine cizilir).
    if (marks) {
      for (const m of marks) {
        if (m.type === "square") {
          const x = bx + m.file * sq;
          const y = by + m.rank * sq;
          ctx.save();
          ctx.fillStyle = m.color;
          ctx.globalAlpha = 0.42;
          ctx.fillRect(x, y, sq, sq);
          ctx.globalAlpha = 1;
          ctx.strokeStyle = m.color;
          ctx.lineWidth = Math.max(2, sq * 0.045);
          ctx.strokeRect(x + 2, y + 2, sq - 4, sq - 4);
          ctx.restore();
        }
      }
      // Oklar burada cizilmez: gorsel katman oklari kademeli
      // animasyonla cizer, ayni ok iki kez basilmamali.
    }

    // Koordinatlar.
    if (coordinates !== false) {
      ctx.save();
      // Koyu ton: cerceve ahsap rengi acik oldugu icin acik yazi
      // bazi karelerde kayboluyordu.
      ctx.fillStyle = "rgba(30,20,10,0.78)";
      ctx.font = `bold ${Math.round(sq * 0.26)}px system-ui,sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      for (let f = 0; f < 8; f++) {
        ctx.fillText("abcdefgh"[f], bx + f * sq + sq / 2, by + board + pad * 0.55);
      }
      ctx.textAlign = "left";
      for (let r = 0; r < 8; r++) {
        ctx.fillText(String(8 - r), bx - pad * 0.55, by + r * sq + sq / 2);
      }
      ctx.restore();
    }
  }

  /** Ok: kalin govde, yuvarlak kuyruk, dolu ok ucu. */
  function drawArrow(ctx, x1, y1, x2, y2, color, sq) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const head = sq * 0.34;
    const bodyEnd = len - head * 0.85;
    const w = sq * 0.13;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = w;
    ctx.lineCap = "round";
    ctx.shadowColor = "rgba(0,0,0,0.35)";
    ctx.shadowBlur = sq * 0.08;
    ctx.shadowOffsetY = sq * 0.02;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x1 + ux * bodyEnd, y1 + uy * bodyEnd);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - ux * head + uy * head * 0.62, y2 - uy * head - ux * head * 0.62);
    ctx.lineTo(x2 - ux * head - uy * head * 0.62, y2 - uy * head + ux * head * 0.62);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  return { drawPiece, drawBoard, drawArrow };
})();
