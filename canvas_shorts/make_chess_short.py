"""Satranc bulmacalari: pozisyonlari dogrular ve index.html uretir.

Her bulmaca `python-chess` ile denetlenir:
- dogru cevap gercekten mat mi (bulmaca "mat" turu),
- yanlis secenekler mat degil,
- cevap, FEN'de beyazin oynadigi bir hamle mi,
- FEN'de siyah zaten matta degil.

Bu arac kanal bagimsizdir: uretilen index.html herhangi bir kanalda
yayinlanabilir. Format TR Quiz kanalinin calisan "3 soru, kac/3" bicimiyle
ayni: her video uc bulmaca, her biri icin sure, sonra cevap.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:
    import chess
except ModuleNotFoundError:  # pragma: no cover - bilinmeyen ortam
    print("python-chess gerekli: pip install chess", file=sys.stderr)
    raise

ROOT = Path(__file__).resolve().parent
PUZZLE_FILE = ROOT / "chess_puzzles.json"

# Turkce tas adlari (videoda gosterilir).
PIECE_NAMES = {
    "K": "Kral", "Q": "Vezir", "R": "Kale", "B": "Fil", "N": "At", "P": "Piyon",
}
# Dosyadaki sembol -> ekranda gosterilen Turkce kisa ad.
LABEL = {
    "k": "ŞK", "q": "SV", "r": "SK", "b": "SF", "n": "SA", "p": "SP",
    "K": "KB", "Q": "BV", "R": "BK", "B": "BF", "N": "BA", "P": "BP",
}

VIDEO_TITLES = {
    "mate_in_1": ("ŞAH MAT BUL", "3 MAT, 3 HAMLE"),
    "find_the_square": ("SALDIRI KARESİNİ BUL", "3 TAŞ, 3 SORU"),
    "guess_the_piece": ("TAŞI TANI", "3 TAŞ, 3 SORU"),
}


class PuzzleError(Exception):
    """Bir bulmaca gercekten tutmuyorsa."""


def load_puzzles(path: Path = PUZZLE_FILE) -> dict[str, list[dict[str, Any]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


# --- dogrulama -------------------------------------------------------------


def validate_mate(puzzle: dict[str, Any]) -> None:
    board = chess.Board(puzzle["fen"])
    if board.turn != chess.WHITE:
        raise PuzzleError(f"{puzzle['id']}: beyaz oynamıyor")
    if board.is_checkmate():
        raise PuzzleError(f"{puzzle['id']}: pozisyon zaten matta")

    uci = chess.Move.from_uci(puzzle["mate"])
    if uci not in board.legal_moves:
        raise PuzzleError(f"{puzzle['id']}: {puzzle['mate']} yasal bir hamle değil")
    board.push(uci)
    if not board.is_checkmate():
        raise PuzzleError(f"{puzzle['id']}: {puzzle['mate']} mat değil")
    board.pop()

    for wrong in puzzle.get("wrong", []):
        wuci = chess.Move.from_uci(wrong)
        if wuci not in board.legal_moves:
            raise PuzzleError(f"{puzzle['id']}: yanlış seçenek {wrong} yasal değil")
        board.push(wuci)
        if board.is_checkmate():
            raise PuzzleError(f"{puzzle['id']}: yanlış seçenek {wrong} de mat")
        board.pop()


def validate_attacks(puzzle: dict[str, Any]) -> None:
    board = chess.Board(puzzle["fen"])
    # Kral haricindeki tek tas sorulur: kralin saldiri karesi
    # sorunun konusu degil.
    pieces = [
        s for s in chess.SQUARES
        if board.piece_at(s) is not None
        and board.piece_at(s).piece_type != chess.KING
    ]
    if len(pieces) != 1:
        raise PuzzleError(
            f"{puzzle['id']}: kral dışında {len(pieces)} taş var, tek olmalı"
        )
    from_square = pieces[0]
    attacks = {chess.square_name(s) for s in board.attacks(from_square)}
    expected = set(puzzle["attacks"])
    if attacks != expected:
        raise PuzzleError(
            f"{puzzle['id']}: saldırı kareleri yanlış, "
            f"beklenen {sorted(expected)}, bulunan {sorted(attacks)}"
        )


def validate_piece(puzzle: dict[str, Any]) -> None:
    board = chess.Board(puzzle["fen"])
    piece = puzzle["piece"]
    if piece not in puzzle["answers"]:
        raise PuzzleError(f"{puzzle['id']}: cevap seçeneklerde yok")
    if puzzle["answers"][puzzle["answer_index"]] != piece:
        raise PuzzleError(f"{puzzle['id']}: cevap indeksi yanlış taşı gösteriyor")
    found = any(
        board.piece_at(s) is not None and board.piece_at(s).symbol() == piece
        for s in chess.SQUARES
    )
    if not found:
        raise PuzzleError(f"{puzzle['id']}: tahtada {piece} yok")


VALIDATORS = {
    "mate_in_1": validate_mate,
    "find_the_square": validate_attacks,
    "guess_the_piece": validate_piece,
}


def validate_all(puzzles: dict[str, list[dict[str, Any]]]) -> int:
    count = 0
    for kind, items in puzzles.items():
        validator = VALIDATORS.get(kind)
        if validator is None:
            raise PuzzleError(f"bilinmeyen bulmaca türü: {kind}")
        for puzzle in items:
            validator(puzzle)
            count += 1
    return count


# --- uretim ----------------------------------------------------------------


def _board_rows(board: chess.Board) -> list[list[str | None]]:
    """Tahtayi yukaridan asagiya satirlar olarak dondurur."""
    rows: list[list[str | None]] = []
    for rank in range(7, -1, -1):
        row: list[str | None] = []
        for file in range(8):
            piece = board.piece_at(chess.square(file, rank))
            row.append(piece.symbol() if piece else None)
        rows.append(row)
    return rows


def _move_label(board: chess.Board, uci: str) -> str:
    """'Kale a8' gibi okunur bir hamle etiketi."""
    move = chess.Move.from_uci(uci)
    piece = board.piece_at(move.from_square)
    if piece is None:
        raise PuzzleError(f"{uci}: karede taş yok")
    return f"{PIECE_NAMES[piece.symbol().upper()]} {chess.square_name(move.to_square)}"


def _shuffled(items: list[Any], rand) -> list[Any]:
    out = list(items)
    for i in range(len(out) - 1, 0, -1):
        j = int(rand() * (i + 1))
        out[i], out[j] = out[j], out[i]
    return out


def render_html(
    kind: str,
    puzzles: list[dict[str, Any]],
    title: str,
    subtitle: str,
    total_s: float = 24.0,
) -> str:
    """Bulmacalari tek bir dikey video sayfasina cevirir.

    Karistirma sayfanin icinde, seed ile olur: ayni klasorde farkli
    seed farkli video demektir (kanaldaki mevcut "ayni klasor, farkli
    seed" duzeni). Burada veri karistirilmadan gömülür, dogru cevabin
    yeri "correctIndex" olarak yazilir; sayfa kendisi karistirirken
    bu indeksi de gunceller.
    """
    payload: list[dict[str, Any]] = []
    for puzzle in puzzles:
        board = chess.Board(puzzle["fen"])
        item: dict[str, Any] = {
            "prompt": puzzle["prompt"],
            "explanation": puzzle["explanation"],
            "rows": _board_rows(board),
            "turn": "Beyaz" if board.turn == chess.WHITE else "Siyah",
        }
        if kind == "mate_in_1":
            options = [
                {"move": puzzle["mate"], "label": _move_label(board, puzzle["mate"])},
            ] + [
                {
                    "move": wrong,
                    "label": _move_label(board, wrong),
                }
                for wrong in puzzle.get("wrong", [])
            ]
            item["options"] = options
            item["correctIndex"] = 0
        elif kind == "find_the_square":
            item["attacks"] = list(puzzle["attacks"])
        elif kind == "guess_the_piece":
            item["answers"] = list(puzzle["answers"])
            item["answerIndex"] = puzzle["answer_index"]
            item["piece"] = puzzle["piece"]
            item["piece_name"] = PIECE_NAMES.get(puzzle["piece"], puzzle["piece"])
        payload.append(item)

    data_json = json.dumps(payload, ensure_ascii=False)
    return _HTML_TEMPLATE.format(
        title=json.dumps(title, ensure_ascii=False),
        subtitle=json.dumps(subtitle, ensure_ascii=False),
        data=data_json,
        total_s=total_s,
    )


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" /><title>{title}</title>
  <style>html,body{{margin:0;background:#070b14;overflow:hidden}}canvas{{display:block;width:720px;height:1280px}}</style>
</head>
<body>
<canvas id="c" width="720" height="1280"></canvas>
<script>
(() => {{
  const W=720,H=1280,DT=1/60,TOTAL_S={total_s};
  const params=new URLSearchParams(location.search);
  let seed=(parseInt(params.get('seed')||'42',10)>>>0)||42;
  const rand=()=>{{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296;}};
  const canvas=document.getElementById('c'),ctx=canvas.getContext('2d');
  const DATA={data};
  const TITLE={title}, SUB={subtitle};
  const BOARD=640, SQ=BOARD/8, BX=(W-BOARD)/2, BY=170;
  const LIGHT='#e8dcc4', DARK='#8a6b4a', LINE='#0b1220';
  const GOOD='#22c55e', BAD='#64748b', HOT='#f43f5e';
  const GLYPH={{k:'♚',q:'♛',r:'♜',b:'♝',n:'♞',p:'♟',
                K:'♔',Q:'♕',R:'♖',B:'♗',N:'♘',P:'♙'}};
  const LABEL={{k:'ŞK',q:'SV',r:'SK',b:'SF',n:'SA',p:'SP',
                K:'KB',Q:'BV',R:'BK',B:'BF',N:'BA',P:'BP'}};
  const FILES='abcdefgh';

  const PER=7.2;
  let t=0, revealed=-1;
  window.__AUDIO_EVENTS=[];

  // Karistirma seed ile olur: ayni klasor, farkli seed, farkli video.
  function shuffle(items){{
    const arr=items.slice();
    for(let i=arr.length-1;i>0;i--){{
      const j=Math.floor(rand()*(i+1));
      [arr[i],arr[j]]=[arr[j],arr[i]];
    }}
    return arr;
  }}
  // Dogru cevabin yeni yerini de birlikte tasir.
  function shuffleWithAnswer(items, answerIndex){{
    const pairs=items.map((v,i)=>({{v,i}}));
    for(let i=pairs.length-1;i>0;i--){{
      const j=Math.floor(rand()*(i+1));
      [pairs[i],pairs[j]]=[pairs[j],pairs[i]];
    }}
    return {{
      items: pairs.map(x=>x.v),
      index: pairs.findIndex(x=>x.i===answerIndex),
    }};
  }}

  const ROUNDS=shuffle(DATA).map(p=>{{
    const q=Object.assign({{}},p);
    if(q.options){{
      const r=shuffleWithAnswer(q.options,q.correctIndex);
      q.options=r.items; q.correctIndex=r.index;
    }} else if(q.answers){{
      const r=shuffleWithAnswer(q.answers,q.answerIndex);
      q.answers=r.items; q.answerIndex=r.index;
    }}
    return q;
  }});
  const rounds=ROUNDS.length;

  function sqToXY(sq){{
    const f=sq.charCodeAt(0)-97, r=parseInt(sq[1],10);
    return [BX+f*SQ, BY+(8-r)*SQ];
  }}

  function drawGlyph(sym,x,y,size,light){{
    ctx.save();
    ctx.font=`bold ${{Math.round(size*0.78)}}px "DejaVu Sans","Segoe UI Symbol",serif`;
    ctx.textAlign='center'; ctx.textBaseline='middle';
    ctx.lineWidth=Math.max(3,size*0.07);
    ctx.strokeStyle=LINE;
    ctx.strokeText(GLYPH[sym]||sym,x,y);
    ctx.fillStyle=light?'#f8fafc':'#111827';
    ctx.fillText(GLYPH[sym]||sym,x,y);
    ctx.restore();
  }}

  function drawPiece(sym,x,y){{
    ctx.save();
    ctx.font=`bold ${{Math.round(SQ*0.74)}}px "DejaVu Sans","Segoe UI Symbol",serif`;
    ctx.textAlign='center'; ctx.textBaseline='middle';
    ctx.lineWidth=Math.max(3,SQ*0.07);
    ctx.strokeStyle=LINE;
    ctx.strokeText(GLYPH[sym]||sym,x,y);
    ctx.fillStyle=sym===sym.toUpperCase()?'#f8fafc':'#111827';
    ctx.fillText(GLYPH[sym]||sym,x,y);
    ctx.restore();
  }}

  function drawBoard(rows, marks){{
    for(let r=0;r<8;r++){{
      for(let f=0;f<8;f++){{
        const x=BX+f*SQ, y=BY+r*SQ;
        ctx.fillStyle=(r+f)%2===0?LIGHT:DARK;
        ctx.fillRect(x,y,SQ,SQ);
        const sym=rows[r][f];
        if(sym) drawPiece(sym,x+SQ/2,y+SQ/2);
      }}
    }}
    if(marks){{
      for(const m of marks){{
        if(m.type==='square'){{
          const [x,y]=sqToXY(m.sq);
          ctx.fillStyle=m.color; ctx.globalAlpha=0.5;
          ctx.fillRect(x,y,SQ,SQ); ctx.globalAlpha=1;
          ctx.strokeStyle=m.color; ctx.lineWidth=5;
          ctx.strokeRect(x+3,y+3,SQ-6,SQ-6);
        }} else if(m.type==='arrow'){{
          const [x1,y1]=sqToXY(m.from), [x2,y2]=sqToXY(m.to);
          ctx.strokeStyle=m.color; ctx.lineWidth=11; ctx.lineCap='round';
          ctx.beginPath();
          ctx.moveTo(x1+SQ/2,y1+SQ/2); ctx.lineTo(x2+SQ/2,y2+SQ/2); ctx.stroke();
          const ang=Math.atan2(y2-y1,x2-x1);
          ctx.beginPath();
          ctx.moveTo(x2+SQ/2,y2+SQ/2);
          ctx.lineTo(x2+SQ/2-Math.cos(ang-0.42)*28,y2+SQ/2-Math.sin(ang-0.42)*28);
          ctx.lineTo(x2+SQ/2-Math.cos(ang+0.42)*28,y2+SQ/2-Math.sin(ang+0.42)*28);
          ctx.closePath(); ctx.fillStyle=m.color; ctx.fill();
        }}
      }}
    }}
    ctx.strokeStyle=LINE; ctx.lineWidth=5;
    ctx.strokeRect(BX,BY,BOARD,BOARD);
    ctx.fillStyle='#64748b'; ctx.font='bold 18px system-ui,sans-serif';
    ctx.textAlign='center';
    for(let f=0;f<8;f++) ctx.fillText(FILES[f],BX+f*SQ+SQ/2,BY+BOARD+24);
    ctx.textAlign='left';
    for(let r=0;r<8;r++) ctx.fillText(String(8-r),BX-10,BY+r*SQ+SQ/2+7);
  }}

  function wrap(text, max){{
    const words=text.split(' '); const lines=[]; let line='';
    for(const w of words){{
      if((line+' '+w).trim().length>max){{lines.push(line.trim()); line=w;}}
      else line=line?line+' '+w:w;
    }}
    if(line.trim()) lines.push(line.trim());
    return lines;
  }}

  // Yazi tasmasin: sigacak kadar buyut, sigmazsa kucult (taban var).
  // Kesilmis baslik, hicbir sekilde okunmaz.
  function fitFont(text, maxWidth, baseSize, minSize, weight){{
    let size=baseSize;
    ctx.font=`${{weight}} ${{size}}px system-ui,sans-serif`;
    while(size>minSize && ctx.measureText(text).width>maxWidth){{
      size-=1;
      ctx.font=`${{weight}} ${{size}}px system-ui,sans-serif`;
    }}
    return size;
  }}

  function step(){{
    t+=DT;
    ctx.fillStyle='#070b14'; ctx.fillRect(0,0,W,H);
    const bg=ctx.createRadialGradient(W/2,420,40,W/2,420,620);
    bg.addColorStop(0,'rgba(56,189,248,0.18)'); bg.addColorStop(1,'transparent');
    ctx.fillStyle=bg; ctx.fillRect(0,0,W,H);

    ctx.textAlign='center';
    ctx.fillStyle='#f8fafc';
    ctx.font=`bold ${{fitFont(TITLE,W-40,44,26,'bold')}}px system-ui,sans-serif`;
    ctx.fillText(TITLE,W/2,90);
    ctx.fillStyle='#38bdf8';
    ctx.font=`bold ${{fitFont(SUB,W-40,24,16,'bold')}}px system-ui,sans-serif`;
    ctx.fillText(SUB,W/2,132);

    const round=Math.min(rounds-1,Math.floor(t/PER));
    const p=ROUNDS[round];
    const local=t-round*PER;
    const showAnswer=local>3.4;
    if(revealed!==round){{revealed=round; window.__AUDIO_EVENTS.push({{t,type:'ding'}});}}

    if(p.rows && p.piece){{
      // Tas tanima: buyuk glif, tahta yerine.
      ctx.fillStyle='rgba(15,23,42,0.75)';
      ctx.beginPath(); ctx.arc(W/2,BY+BOARD/2,250,0,Math.PI*2); ctx.fill();
      ctx.strokeStyle='rgba(56,189,248,0.5)'; ctx.lineWidth=6;
      ctx.stroke();
      drawGlyph(p.piece,W/2,BY+BOARD/2,330,p.piece===p.piece.toUpperCase());
    }} else {{
      let marks=null;
      if(p.options && showAnswer){{
        const good=p.options[p.correctIndex];
        marks=[{{type:'arrow',from:good.move.slice(0,2),to:good.move.slice(2,4),color:GOOD}}];
      }} else if(p.attacks){{
        marks=p.attacks.map(s=>({{type:'square',sq:s,color:showAnswer?GOOD:HOT}}));
      }}
      drawBoard(p.rows, marks);
    }}

    ctx.fillStyle='#f8fafc'; ctx.textAlign='center';
    ctx.font=`bold ${{fitFont(p.prompt,W-40,34,22,'bold')}}px system-ui,sans-serif`;
    ctx.fillText(p.prompt,W/2,900);

    if(p.options){{
      const letters=['A','B','C'];
      p.options.forEach((o,i)=>{{
        const y=980+i*54;
        const col=showAnswer?(i===p.correctIndex?GOOD:BAD):'#cbd5e1';
        ctx.fillStyle=col; ctx.textAlign='left';
        ctx.font=`bold ${{fitFont(letters[i]+')  '+o.label,W-140,30,20,'bold')}}px system-ui,sans-serif`;
        ctx.fillText(letters[i]+')  '+o.label,120,y);
      }});
    }} else if(p.answers){{
      const letters=['A','B','C','D'];
      p.answers.forEach((a,i)=>{{
        // Dort secenek var: aciklamaya yer birakmali.
        const y=940+i*44;
        const col=showAnswer?(i===p.answerIndex?GOOD:BAD):'#cbd5e1';
        ctx.fillStyle=col; ctx.textAlign='left';
        ctx.font=`bold ${{fitFont(letters[i]+')  '+LABEL[a]+'  '+a,W-170,30,20,'bold')}}px system-ui,sans-serif`;
        ctx.fillText(letters[i]+')  '+LABEL[a]+'  '+a,150,y);
      }});
    }} else if(p.attacks){{
      ctx.fillStyle=showAnswer?GOOD:'#cbd5e1'; ctx.textAlign='center';
      const atkText=showAnswer?'SALDIRAN KARELER İŞARETLİ':'TÜM SALDIRI KARELERİNİ BUL';
      ctx.font=`bold ${{fitFont(atkText,W-40,26,16,'bold')}}px system-ui,sans-serif`;
      ctx.fillText(atkText,W/2,980);
    }}

    if(showAnswer){{
      ctx.fillStyle='#cbd5e1'; ctx.textAlign='center';
      ctx.font='21px system-ui,sans-serif';
      wrap(p.explanation,44).slice(0,2).forEach((l,i)=>ctx.fillText(l,W/2,1130+i*26));
    }}

    ctx.fillStyle='rgba(248,250,252,0.14)'; ctx.fillRect(70,1230,W-140,10);
    ctx.fillStyle='#38bdf8'; ctx.fillRect(70,1230,(W-140)*Math.min(1,t/TOTAL_S),10);
    ctx.fillStyle='#64748b'; ctx.textAlign='center';
    const foot='BULMACA '+(round+1)+'/'+rounds+'  ·  KAÇ/3 YAPARSIN?';
    ctx.font=`bold ${{fitFont(foot,W-40,20,13,'bold')}}px system-ui,sans-serif`;
    ctx.fillText(foot,W/2,1206);
  }}
  window.__FPS=Math.round(1/DT); window.__TOTAL_FRAMES=Math.round(TOTAL_S/DT); window.__stepFrame=step; step();
}})();
</script>
</body>
</html>
"""


def build_videos(puzzles: dict[str, list[dict[str, Any]]]) -> list[tuple[str, str, str]]:
    """(klasor, baslik, alt baslik) listesi dondurur."""
    out = []
    for index, kind in enumerate(("mate_in_1", "find_the_square", "guess_the_piece")):
        title, subtitle = VIDEO_TITLES[kind]
        folder = f"video{15 + index}_satranc_{kind.replace('_in_1', '').replace('_', '')}"
        out.append((folder, title, subtitle))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Satranc bulmacalarini dogrula ve index.html uret."
    )
    parser.add_argument("--out", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true", help="sadece dogrula, uretme")
    args = parser.parse_args(argv)

    puzzles = load_puzzles()
    count = validate_all(puzzles)
    print(f"{count} bulmaca dogrulandi (python-chess {chess.__version__}).")

    if args.check:
        return 0

    for folder, title, subtitle in build_videos(puzzles):
        kind = next(
            k for k in ("mate_in_1", "find_the_square", "guess_the_piece")
            if k.replace("_in_1", "").replace("_", "") in folder
        )
        html = render_html(kind, puzzles[kind], title, subtitle)
        out_dir = args.out / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "index.html").write_text(html, encoding="utf-8")
        print(f"  yazildi: {folder}/index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
