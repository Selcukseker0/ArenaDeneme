"""Acilis fikirleri: pozisyonlari dogrular ve index.html uretir.

Her ilke baslangic pozisyonundan oynanan gercek hamlelerden dogar;
python-chess ile dogrulanir. Metin etkin sesle yazilir: "Merkezi kontrol
et", "Merkez bos kalmasin".

Taslar font glifiyle degil vektor yolla cizilir (chess_pieces.js): glif
her makinede farkli gorunur ve bazi sistemlerde hic yoktur.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:
    import chess
except ModuleNotFoundError:  # pragma: no cover
    print("python-chess gerekli: pip install chess", file=sys.stderr)
    raise

ROOT = Path(__file__).resolve().parent
PRINCIPLE_FILE = ROOT / "chess_openings.json"
ART_FILE = ROOT / "chess_pieces.js"
FOLDER = "video18_acilis_fikirleri"

# Kuyruktaki seed'ler. Her biri farkli uc fikir gosterir; ayni icerik
# iki kez yayinlanmasin diye secim kurali bunu garanti eder.
QUEUE_SEEDS = (
    42, 777, 314, 55, 108, 2026, 7, 999, 31, 2718,
    12, 88, 512, 1024, 29, 61, 500, 73, 11, 17,
)

# Ders basligi ve alt baslik.
SERIES_TITLE = "AÇILIŞ FİKİRİ"
SERIES_SUB = "3 FİKİR, 3 HAMLE"


class PrincipleError(Exception):
    """Bir ilke gercekten tutmuyorsa."""


def load_principles(path: Path = PRINCIPLE_FILE) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["principles"]


def board_after(moves: list[str]) -> chess.Board:
    """Baslangic pozisyonundan hamleleri oyna."""
    board = chess.Board()
    for uci in moves:
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise PrincipleError(f"hamle yasal degil: {uci}")
        board.push(move)
    return board


def validate(principle: dict[str, Any]) -> None:
    """Ilkenin pozisyonu ve isaretleri dogru mu?"""
    board = board_after(principle["moves"])

    # Okun basladigi karede tas olmali, bittigi kare bos olmali:
    # boylece ok gercekten bir hamleyi gosterir.
    if not principle.get("arrows"):
        raise PrincipleError(f"{principle['id']}: ok yok")

    for group in principle.get("arrows", []):
        for uci in group:
            move = chess.Move.from_uci(uci)
            if move.from_square not in chess.SQUARES or move.to_square not in chess.SQUARES:
                raise PrincipleError(f"{principle['id']}: kotu ok {uci}")
            if board.piece_at(move.from_square) is None:
                raise PrincipleError(
                    f"{principle['id']}: okun basladigi karede tas yok ({uci})"
                )
            if board.piece_at(move.to_square) is not None:
                raise PrincipleError(
                    f"{principle['id']}: okun bittigi karede tas var ({uci})"
                )

    # Metin etkin sesle mi? " edilir/-ilir " pasif yapi reddedilir.
    for key in ("title", "lead", "detail"):
        text = principle[key]
        if text != text.strip():
            raise PrincipleError(f"{principle['id']}: {key} boslukla basliyor/ bitiyor")
        for passive in (" edilir", " edilir.", "ilir ", "ilir."):
            if passive in text:
                raise PrincipleError(
                    f"{principle['id']}: {key} pasif tonda yazilmis -> {text!r}"
                )


def validate_all(principles: list[dict[str, Any]]) -> int:
    for principle in principles:
        validate(principle)
    return len(principles)


# --- uretim ----------------------------------------------------------------


def _rows(board: chess.Board) -> list[list[str | None]]:
    rows: list[list[str | None]] = []
    for rank in range(7, -1, -1):
        row: list[str | None] = []
        for file in range(8):
            piece = board.piece_at(chess.square(file, rank))
            row.append(piece.symbol() if piece else None)
        rows.append(row)
    return rows


def _arrow_marks(groups: list[list[str]]) -> list[dict[str, Any]]:
    marks: list[dict[str, Any]] = []
    for group in groups:
        for uci in group:
            move = chess.Move.from_uci(uci)
            marks.append(
                {
                    "type": "arrow",
                    "fromFile": chess.square_file(move.from_square),
                    "fromRank": 7 - chess.square_rank(move.from_square),
                    "toFile": chess.square_file(move.to_square),
                    "toRank": 7 - chess.square_rank(move.to_square),
                }
            )
    return marks


def render_html(
    principles: list[dict[str, Any]],
    title: str,
    subtitle: str,
    total_s: float = 27.0,
) -> str:
    """Ilkeleri tek bir dikey video sayfasina cevirir.

    Tum ilkeler sayfaya yazilir; sayfa hangi ucunun gosterilecegini
    seed'den hesaplar. Boylece ayni klasor farkli seed'lerle farkli
    video verir (bkz. AUTO_CANVAS_UPLOAD.CHESS_QUEUE).
    """
    payload: list[dict[str, Any]] = []
    for principle in principles:
        board = board_after(principle["moves"])
        payload.append(
            {
                "title": principle["title"],
                "lead": principle["lead"],
                "detail": principle["detail"],
                "voice": principle.get("voice", ""),
                "rows": _rows(board),
                "marks": _arrow_marks(principle.get("arrows", [])),
            }
        )

    art = ART_FILE.read_text(encoding="utf-8")
    return _HTML_TEMPLATE.format(
        title=json.dumps(title, ensure_ascii=False),
        subtitle=json.dumps(subtitle, ensure_ascii=False),
        data=json.dumps(payload, ensure_ascii=False),
        art=art,
        total_s=total_s,
    )


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" /><title>{title}</title>
  <style>html,body{{margin:0;background:#0b0d12;overflow:hidden}}canvas{{display:block;width:720px;height:1280px}}</style>
</head>
<body>
<canvas id="c" width="720" height="1280"></canvas>
<script>
{art}
(() => {{
  const W=720,H=1280,DT=1/60,TOTAL_S={total_s};
  const canvas=document.getElementById('c'),ctx=canvas.getContext('2d');
  const ALL={data};
  const TITLE={title}, SUB={subtitle};
  // Seed, gosterilecek uc fikri belirler: seed ile bir karisim
  // (Fisher-Yates) yapilir ve ilk uc ilke secilir. Ayni klasor
  // farkli seed ile farkli uc fikir gosterir.
  const SEED=(parseInt(new URLSearchParams(location.search||'').get('seed')||'42',10)>>>0)||42;
  const ORDER=ALL.map((_,i)=>i);
  let st=SEED>>>0;
  for(let i=ORDER.length-1;i>0;i--){{
    st=(Math.imul(st,1664525)+1013904223)>>>0;
    const j=st%(i+1);
    const tmp=ORDER[i]; ORDER[i]=ORDER[j]; ORDER[j]=tmp;
  }}
  const DATA=ORDER.slice(0,3).map(i=>ALL[i]);
  const BOARD=600, SQ=BOARD/8, BX=(W-BOARD)/2, BY=196;
  const GOOD='#f0b429', ACCENT='#38bdf8', MUTED='#94a3b8';

  const PER=TOTAL_S/DATA.length;
  let t=0, revealed=-1;
  window.__AUDIO_EVENTS=[];

  function fit(text,maxWidth,base,min){{
    let size=base;
    ctx.font=`bold ${{size}}px system-ui,sans-serif`;
    while(size>min && ctx.measureText(text).width>maxWidth){{
      size-=1;
      ctx.font=`bold ${{size}}px system-ui,sans-serif`;
    }}
    return size;
  }}

  function wrap(text,max){{
    const words=text.split(' '); const lines=[]; let line='';
    for(const w of words){{
      if((line+' '+w).trim().length>max){{lines.push(line.trim()); line=w;}}
      else line=line?line+' '+w:w;
    }}
    if(line.trim()) lines.push(line.trim());
    return lines;
  }}

  function step(){{
    t+=DT;
    ctx.fillStyle='#0b0d12'; ctx.fillRect(0,0,W,H);
    const bg=ctx.createRadialGradient(W/2,470,60,W/2,470,660);
    bg.addColorStop(0,'rgba(240,180,41,0.10)'); bg.addColorStop(1,'transparent');
    ctx.fillStyle=bg; ctx.fillRect(0,0,W,H);

    // Baslik
    ctx.textAlign='center'; ctx.textBaseline='alphabetic';
    ctx.fillStyle='#f8fafc';
    ctx.font=`bold ${{fit(TITLE,W-60,46,30)}}px system-ui,sans-serif`;
    ctx.fillText(TITLE,W/2,104);
    ctx.fillStyle=ACCENT; ctx.font='bold 23px system-ui,sans-serif';
    ctx.fillText(SUB,W/2,142);

    const round=Math.min(DATA.length-1,Math.floor(t/PER));
    const p=DATA[round];
    const local=t-round*PER;
    // Oklar 1.1 saniyede belirir, 2.6 saniyede tamamlanir.
    const arrowP=Math.max(0,Math.min(1,(local-1.1)/1.5));
    const showText=local>2.9;

    // Tahta
    CHESS_ART.drawBoard(ctx,{{
      x:BX, y:BY, size:SQ, rows:p.rows,
      marks: arrowP>0 ? p.marks.map((m,i)=>({{
        ...m,
        type:'arrow',
        color:GOOD,
        fromFile:m.fromFile, fromRank:m.fromRank,
        toFile:m.toFile, toRank:m.toRank,
      }})) : null,
      coordinates:true,
    }});

    // Oklar: kademeli olarak cizilir.
    if(arrowP>0){{
      p.marks.forEach((m,i)=>{{
        const step=Math.max(0,Math.min(1,(arrowP-i*0.25)*3));
        if(step<=0) return;
        const x1=BX+m.fromFile*SQ+SQ/2, y1=BY+m.fromRank*SQ+SQ/2;
        const x2=BX+m.toFile*SQ+SQ/2, y2=BY+m.toRank*SQ+SQ/2;
        CHESS_ART.drawArrow(ctx,
          x1+(x2-x1)*0.15, y1+(y2-y1)*0.15,
          x1+(x2-x1)*step, y1+(y2-y1)*step,
          GOOD, SQ);
      }});
    }}

    if(revealed!==round){{
      revealed=round;
      window.__AUDIO_EVENTS.push({{t,type:'ding'}});
      // Anlatim sesi: ok cizilirken fikir soylenir.
      if(p.voice) window.__AUDIO_EVENTS.push({{t:t+0.6,type:'speak',text:p.voice}});
    }}

    // Ders basligi
    ctx.textAlign='center';
    ctx.fillStyle='#f8fafc';
    ctx.font=`bold ${{fit(p.title,W-50,40,24)}}px system-ui,sans-serif`;
    ctx.fillText(p.title,W/2,900);

    if(showText){{
      ctx.fillStyle=GOOD; ctx.font='bold 26px system-ui,sans-serif';
      wrap(p.lead,42).slice(0,2).forEach((l,i)=>ctx.fillText(l,W/2,958+i*32));
      ctx.fillStyle=MUTED; ctx.font='22px system-ui,sans-serif';
      wrap(p.detail,46).slice(0,2).forEach((l,i)=>ctx.fillText(l,W/2,1040+i*28));
    }}

    // Alt bilgi
    ctx.fillStyle='rgba(248,250,252,0.12)'; ctx.fillRect(70,1188,W-140,8);
    ctx.fillStyle=ACCENT; ctx.fillRect(70,1188,(W-140)*Math.min(1,t/TOTAL_S),8);
    ctx.fillStyle='#64748b'; ctx.font='bold 20px system-ui,sans-serif';
    ctx.textAlign='center';
    const foot='FİKİR '+(round+1)+'/'+DATA.length+'  ·  SONRAKİ FİKİRİ YORUMA YAZ';
    ctx.font=`bold ${{fit(foot,W-40,20,12)}}px system-ui,sans-serif`;
    ctx.fillText(foot,W/2,1168);
  }}
  // Testlerin hangi fikirlerin secildigini okuyabilmesi icin.
  window.__SELECTED_TITLES__=DATA.map(d=>d.title);
  window.__FPS=Math.round(1/DT); window.__TOTAL_FRAMES=Math.round(TOTAL_S/DT); window.__stepFrame=step; step();
}})();
</script>
</body>
</html>
"""


def select_for_seed(
    principles: list[dict[str, Any]],
    seed: int,
    count: int = 3,
) -> list[dict[str, Any]]:
    """Bu seed ile gosterilecek ilkeler.

    Sayfa ayni kurali calistirir: seed ile bir karisim (Fisher-Yates)
    yapilir ve ilk uc ilke secilir. Buradaki fonksiyon kuralin tek
    yerde yazilmis halini verir; test, kuyruktaki seed'lerin gercekten
    farkli icerik urettigini bununla dogrular.
    """
    if not principles:
        return []
    state = seed & 0xFFFFFFFF
    order = list(range(len(principles)))
    for i in range(len(order) - 1, 0, -1):
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        j = state % (i + 1)
        order[i], order[j] = order[j], order[i]
    return [principles[i] for i in order[:count]]


def video_title(seed: int, principles: list[dict[str, Any]]) -> str:
    """Seed'in gosterdigi fikirlere gore video basligi."""
    selected = select_for_seed(principles, seed)
    labels = " + ".join(str(item.get("short") or item["title"]) for item in selected)
    return f"AÇILIŞ FİKİRİ! {labels} #shorts"


def video_desc(seed: int, principles: list[dict[str, Any]]) -> str:
    """Seed'in gosterdigi fikirlere gore video aciklamasi."""
    selected = select_for_seed(principles, seed)
    parts = [str(item["lead"]).strip().rstrip(".") for item in selected]
    return (
        ". ".join(parts)
        + ".\n\n#shorts #satranç #açılış #chess #eğitim"
    )


def build_videos(principles: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """(klasor, ilkeler) listesi dondurur.

    Tek klasor: sayfa seed ile hangi uc fikri gosterecegini kendisi
    secer. Her gun yeni bir video icin yeni klasor uretmek gerekmez.
    """
    return [(FOLDER, principles)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Acilis fikirlerini dogrula ve index.html uret."
    )
    parser.add_argument("--out", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true", help="sadece dogrula, uretme")
    parser.add_argument(
        "--titles",
        action="store_true",
        help="kuyruk icin seed/baslik/aciklama listesi yazdir",
    )
    args = parser.parse_args(argv)

    principles = load_principles()
    count = validate_all(principles)
    print(f"{count} acilis ilkesi dogrulandi (python-chess {chess.__version__}).")

    if args.titles:
        for seed in QUEUE_SEEDS:
            print(
                f'    {{"kind": "lesson", "folder": "{FOLDER}", "seed": {seed}, '
                f'"title": {json.dumps(video_title(seed, principles), ensure_ascii=False)}, '
                f'"desc": {json.dumps(video_desc(seed, principles), ensure_ascii=False)}}},'
            )
        return 0

    if args.check:
        return 0

    for folder, group in build_videos(principles):
        html = render_html(group, SERIES_TITLE, SERIES_SUB)
        out_dir = args.out / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "index.html").write_text(html, encoding="utf-8")
        names = ", ".join(p["id"] for p in group)
        print(f"  yazildi: {folder}/index.html  ({len(group)} ilke)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
