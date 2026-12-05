#!/usr/bin/env python3
"""Renderiza los SVG del perfil (terminal SRGO) a partir de la actividad real en GitHub.

Sin dependencias externas: solo biblioteca estandar.
Uso:  python scripts/render.py [--login USER] [--out assets] [--offline data.json]
Token: variable de entorno GITHUB_TOKEN (opcional en modo --offline).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.request
from html import escape

QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    repositories(first: 100, affiliations: OWNER, orderBy: {field: PUSHED_AT, direction: DESC}) {
      totalCount
      nodes {
        name isFork isPrivate stargazerCount
        languages(first: 8, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

MONO = "'IBM Plex Mono','JetBrains Mono','Cascadia Code','SF Mono',Menlo,Consolas,'DejaVu Sans Mono',monospace"

THEMES = {
    "dark": dict(
        bg="#000000", frame="#1C1C1C", grid="#161616",
        ink="#FFB000", dim="#8A6100", mute="#5C4100", text="#E8E2D0",
        up="#2BD576", down="#FF4D4D", ema="#6FB7FF", tag="#FFB000", tagtext="#000000",
        clawd="#D97757", clawd_eye="#000000",
    ),
    "light": dict(
        bg="#F3F1EB", frame="#CFC9B9", grid="#E3DFD2",
        ink="#9A5B00", dim="#B08A4A", mute="#A8946A", text="#1E1B16",
        up="#118A4A", down="#C8322B", ema="#2559B8", tag="#9A5B00", tagtext="#FFFFFF",
        clawd="#C15F3C", clawd_eye="#1E1B16",
    ),
}

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def fmt(n: int | float) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def fetch(login: str, token: str) -> dict:
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql", data=body,
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "srgo-terminal-render"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    if "errors" in data:
        raise SystemExit(f"GraphQL: {data['errors']}")
    return data["data"]["user"]


# ----------------------------------------------------------------------------- datos

def build_series(user: dict) -> dict:
    weeks_all = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    days = [d for w in weeks_all for d in w["contributionDays"]]
    counts = [d["contributionCount"] for d in days]
    dates = [dt.date.fromisoformat(d["date"]) for d in days]
    # Indice SRGO: contribuciones de los ultimos 7 dias (ventana movil)
    idx = [sum(counts[max(0, i - 6): i + 1]) for i in range(len(counts))]

    pos = {d["date"]: i for i, d in enumerate(days)}
    candles = []
    for w in weeks_all[-52:]:
        ids = [pos[d["date"]] for d in w["contributionDays"]]
        first, last = ids[0], ids[-1]
        o = idx[first - 1] if first > 0 else idx[first]
        c = idx[last]
        hs = idx[first:last + 1] + [o]
        candles.append(dict(
            start=dates[first], end=dates[last], open=o, close=c,
            high=max(hs), low=min(hs), vol=sum(counts[first:last + 1]),
        ))

    # EMA de 4 semanas sobre cierres
    k = 2 / (4 + 1)
    ema: list[float] = []
    for i, cd in enumerate(candles):
        ema.append(cd["close"] if i == 0 else cd["close"] * k + ema[-1] * (1 - k))

    # rachas
    cur = 0
    for i in range(len(counts) - 1, -1, -1):
        if counts[i] > 0:
            cur += 1
        elif i == len(counts) - 1:
            continue  # hoy todavia puede sumar
        else:
            break
    best = run = 0
    for c in counts:
        run = run + 1 if c > 0 else 0
        best = max(best, run)

    best_week = max(candles, key=lambda c: c["vol"])
    return dict(
        candles=candles, ema=ema, streak=cur, best_streak=best,
        total=user["contributionsCollection"]["contributionCalendar"]["totalContributions"],
        commits=user["contributionsCollection"]["totalCommitContributions"],
        high52=max(c["high"] for c in candles), best_week=best_week,
        active_days=sum(1 for c in counts if c > 0),
        last_date=dates[-1],
    )


def build_languages(user: dict) -> list[tuple[str, int]]:
    agg: dict[str, int] = {}
    for r in user["repositories"]["nodes"]:
        if r["isFork"]:
            continue
        for e in r["languages"]["edges"]:
            agg[e["node"]["name"]] = agg.get(e["node"]["name"], 0) + e["size"]
    return sorted(agg.items(), key=lambda kv: -kv[1])[:7]


# ----------------------------------------------------------------------------- svg

def head(w: int, h: int, t: dict, extra_css: str = "") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
        f'role="img" font-family="{MONO}">\n'
        f"<style>\n"
        f"text{{fill:{t['text']}}}\n"
        f".ink{{fill:{t['ink']}}} .dim{{fill:{t['dim']}}} .mute{{fill:{t['mute']}}} "
        f".up{{fill:{t['up']}}} .down{{fill:{t['down']}}}\n"
        f"{extra_css}\n"
        f"@media (prefers-reduced-motion: reduce){{*{{animation:none !important}}}}\n"
        f"</style>\n"
        f'<rect width="{w}" height="{h}" rx="6" fill="{t["bg"]}"/>\n'
        f'<rect x="0.5" y="0.5" width="{w-1}" height="{h-1}" rx="6" fill="none" stroke="{t["frame"]}"/>\n'
    )


def mono_text(x, y, s, size, cls="", anchor="start", weight=None, extra="") -> str:
    # textLength fija el ancho para que la fuente del visitante no rompa la maqueta
    w = len(s) * size * 0.6
    wt = f' font-weight="{weight}"' if weight else ""
    c = f' class="{cls}"' if cls else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}"{wt}{c} '
            f'textLength="{w:.1f}" lengthAdjust="spacingAndGlyphs" {extra}>{escape(s)}</text>\n')


def render_header(t: dict) -> str:
    W, H = 900, 236
    phrases = [
        "Construyo sistemas de IA con datos reales, trazabilidad y control humano.",
        "Trading algoritmico, triaje AML multiagente y LLM autoalojados.",
        "Prefiero descartar una ventaja falsa a publicar un backtest bonito.",
    ]
    tickers = [
        ("PYTHON", "+3.11"), ("LIGHTGBM", "+1.02"), ("SKLEARN", "+0.87"), ("DJANGO", "+0.42"),
        ("DOTNET", "+0.18"), ("POSTGRES", "+0.63"), ("AZURE", "+0.29"), ("STREAMLIT", "+0.55"),
        ("PANDAS", "+2.40"), ("NETWORKX", "+0.31"), ("OLLAMA", "+0.77"), ("MT5", "+0.12"),
    ]
    size = 15
    cw = size * 0.6
    per = 12.0  # segundos por frase
    total = per * len(phrases)
    css = [
        ".blink{animation:blink 1.1s steps(2) infinite} @keyframes blink{to{opacity:0}}",
        ".tape{animation:tape 42s linear infinite} @keyframes tape{to{transform:translateX(-50%)}}",
    ]
    out = []
    # barra superior
    out.append(f'<rect x="1" y="1" width="{W-2}" height="30" fill="{t["frame"]}" opacity="0.55"/>')
    out.append(mono_text(18, 21, "SRGO", 13, "ink", weight=700))
    out.append(mono_text(66, 21, "Sergio Sebastian Ascurra Perez", 13))
    out.append(mono_text(W - 18, 21, "LIMA, PE  ·  USMP  ·  IA APLICADA", 12, "dim", anchor="end"))
    # cuadricula tenue
    for gx in range(40, W - 20, 40):
        out.append(f'<line x1="{gx}" y1="31" x2="{gx}" y2="{H-44}" stroke="{t["grid"]}"/>')
    # nombre grande
    out.append(mono_text(28, 92, "SERGIO ASCURRA", 44, "ink", weight=700))
    out.append(mono_text(30, 118, "Ingenieria de Computacion y Sistemas  //  IA aplicada y desarrollo de software", 13, "dim"))
    # prompt con frases que se escriben solas
    out.append(mono_text(30, 160, ">", 15, "ink", weight=700))
    out.append(f'<rect class="blink" x="46" y="148" width="9" height="15" fill="{t["ink"]}"/>')
    out.append("<defs>")
    for i, p in enumerate(phrases):
        w = len(p) * cw
        d = i * per
        # 0 -> escribe (3s) -> mantiene -> se borra justo antes de la siguiente
        css.append(
            f".t{i}{{animation:type{i} {total}s steps({len(p)}) infinite;animation-delay:{d}s}}"
            f"@keyframes type{i}{{0%{{width:0}}{3/total*100:.3f}%{{width:{w:.0f}px}}"
            f"{(per-0.4)/total*100:.3f}%{{width:{w:.0f}px}}{(per-0.2)/total*100:.3f}%{{width:0}}100%{{width:0}}}}"
        )
        out.append(f'<clipPath id="c{i}"><rect class="t{i}" x="62" y="144" width="0" height="22"/></clipPath>')
    out.append("</defs>")
    for i, p in enumerate(phrases):
        out.append(f'<g clip-path="url(#c{i})">' + mono_text(62, 160, p, size) + "</g>")
    # franja de indicadores
    chips = [("1.er puesto", "Hack AI Agents Impact 2026"), ("MIT Open Learning", "Universal AI Program"), ("USMP", "8.o ciclo")]
    x = 30.0
    for a, b in chips:
        wa = len(a) * 11 * 0.6 + 14
        out.append(f'<rect x="{x:.0f}" y="176" width="{wa:.0f}" height="20" rx="3" fill="{t["ink"]}"/>')
        out.append(mono_text(x + 7, 190, a, 11, weight=700, extra=f'fill="{t["tagtext"]}"'))
        out.append(mono_text(x + wa + 8, 190, b, 11, "dim"))
        x += wa + 8 + len(b) * 11 * 0.6 + 22
    # cinta de cotizaciones
    out.append(f'<line x1="1" y1="{H-40}" x2="{W-1}" y2="{H-40}" stroke="{t["frame"]}"/>')
    items = []
    tx = 0.0
    for name, chg in tickers:
        items.append(mono_text(tx, H - 15, name, 12, "ink", weight=700))
        tx += len(name) * 7.2 + 8
        items.append(mono_text(tx, H - 15, "▲", 10, "up"))
        tx += 14
        items.append(mono_text(tx, H - 15, chg, 12, "up"))
        tx += len(chg) * 7.2 + 26
    half = tx
    inner = "".join(items)
    out.append(f'<clipPath id="tape"><rect x="1" y="{H-40}" width="{W-2}" height="39"/></clipPath>')
    out.append(f'<g clip-path="url(#tape)"><g class="tape">{inner}<g transform="translate({half:.1f} 0)">{inner}</g></g></g>')
    return head(W, H, t, "\n".join(css)) + "".join(out) + "</svg>\n"


def render_chart(t: dict, s: dict) -> str:
    W, H = 900, 372
    L, R, TOP, BOT = 30, 84, 58, 262   # area de velas
    VT, VB = 274, 316                   # area de volumen
    cs = s["candles"]
    n = len(cs)
    slot = (W - L - R) / n
    bw = max(6, slot * 0.58)
    ymax = max(1, s["high52"]) * 1.08
    vmax = max(1, max(c["vol"] for c in cs))

    def Y(v):
        return BOT - (v / ymax) * (BOT - TOP)

    css = [
        ".c{animation:rise .45s cubic-bezier(.2,.8,.2,1) both}",
        "@keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}",
        ".ema{stroke-dasharray:1;stroke-dashoffset:1;animation:draw 1.6s ease-out 1.3s forwards}",
        "@keyframes draw{to{stroke-dashoffset:0}}",
        ".late{opacity:0;animation:fade .6s ease-out 2.6s forwards} @keyframes fade{to{opacity:1}}",
        ".pulse{animation:pulse 2.4s ease-in-out 3.2s infinite} @keyframes pulse{50%{opacity:.35}}",
    ]
    last, prev = cs[-1], cs[-2]
    chg = last["close"] - prev["close"]
    arrow, cls = ("▲", "up") if chg >= 0 else ("▼", "down")
    # La semana anterior sola engaña tras una caida (19 -> 46 es +142% y aun asi la tendencia baja):
    # se acompaña de la distancia al ritmo (EMA de 4 semanas), que es lo que dibuja la linea azul.
    ema_now = s["ema"][-1]
    gap = (last["close"] - ema_now) / ema_now * 100 if ema_now else 0.0
    if abs(gap) < 0.5:
        ema_txt, ema_cls = "=  en el ritmo", "dim"
    elif gap > 0:
        ema_txt, ema_cls = f"▲ {gap:.0f}% sobre el ritmo", "up"
    else:
        ema_txt, ema_cls = f"▼ {-gap:.0f}% bajo el ritmo", "down"
    out = []
    out.append(f'<rect x="1" y="1" width="{W-2}" height="30" fill="{t["frame"]}" opacity="0.55"/>')
    out.append(mono_text(18, 21, "SRGO/GH", 13, "ink", weight=700))
    out.append(mono_text(90, 21, "Indice de contribucion  ·  velas semanales  ·  52 semanas", 12, "dim"))
    out.append(mono_text(W - 18, 21, f"ult. actualizacion {s['last_date'].isoformat()}", 11, "dim", anchor="end"))
    # precio actual
    out.append(mono_text(L, 48, f"{fmt(last['close'])}", 26, "ink", weight=700))
    px = L + len(fmt(last["close"])) * 26 * 0.6 + 10
    wk_txt = f"{arrow} {chg:+d} vs semana anterior"
    out.append(mono_text(px, 48, wk_txt, 12, cls))
    px += len(wk_txt) * 12 * 0.6
    out.append(mono_text(px + 10, 48, "·", 12, "mute"))
    out.append(mono_text(px + 28, 48, ema_txt, 12, ema_cls))
    out.append(mono_text(W - R - 6, 48, "SRGO = contribuciones en los ultimos 7 dias", 11, "mute", anchor="end"))
    # rejilla y eje Y
    steps = 4
    for i in range(steps + 1):
        v = ymax * i / steps
        y = Y(v)
        out.append(f'<line x1="{L}" y1="{y:.1f}" x2="{W-R}" y2="{y:.1f}" stroke="{t["grid"]}"/>')
        out.append(mono_text(W - R + 10, y + 4, fmt(v), 11, "dim"))
    # eje X: meses
    seen = set()
    for i, c in enumerate(cs):
        m = (c["start"].year, c["start"].month)
        if m not in seen and c["start"].day <= 7:
            seen.add(m)
            x = L + i * slot
            out.append(f'<line x1="{x:.1f}" y1="{BOT}" x2="{x:.1f}" y2="{VB}" stroke="{t["grid"]}"/>')
            out.append(mono_text(x + 3, VB + 14, MESES[c["start"].month - 1], 11, "dim"))
    # volumen
    for i, c in enumerate(cs):
        x = L + i * slot + (slot - bw) / 2
        h = (c["vol"] / vmax) * (VB - VT)
        col = t["up"] if c["close"] >= c["open"] else t["down"]
        out.append(f'<rect class="c" style="animation-delay:{i*22}ms" x="{x:.1f}" y="{VB-h:.1f}" '
                   f'width="{bw:.1f}" height="{h:.1f}" fill="{col}" opacity="0.35"/>')
    out.append(mono_text(L, VT + 10, "vol. semanal", 10, "mute"))
    # velas
    for i, c in enumerate(cs):
        x0 = L + i * slot
        xm = x0 + slot / 2
        col = t["up"] if c["close"] >= c["open"] else t["down"]
        top, bot = Y(max(c["open"], c["close"])), Y(min(c["open"], c["close"]))
        if bot - top < 1.5:
            bot = top + 1.5
        out.append(
            f'<g class="c" style="animation-delay:{i*22}ms">'
            f'<line x1="{xm:.1f}" y1="{Y(c["high"]):.1f}" x2="{xm:.1f}" y2="{Y(c["low"]):.1f}" stroke="{col}" stroke-width="1.2"/>'
            f'<rect x="{x0 + (slot-bw)/2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{bot-top:.1f}" fill="{col}"/></g>'
        )
    # EMA 4
    pts = " ".join(f"{L + i*slot + slot/2:.1f},{Y(v):.1f}" for i, v in enumerate(s["ema"]))
    out.append(f'<polyline class="ema" pathLength="1" points="{pts}" fill="none" stroke="{t["ema"]}" '
               f'stroke-width="1.6" stroke-linejoin="round"/>')
    out.append(mono_text(L, TOP + 2, "— ritmo (media de 4 semanas)", 10, extra=f'style="fill:{t["ema"]}"'))
    # etiqueta de ultimo precio
    yl = Y(last["close"])
    out.append(f'<g class="late"><line x1="{L}" y1="{yl:.1f}" x2="{W-R}" y2="{yl:.1f}" stroke="{t["tag"]}" '
               f'stroke-dasharray="3 4" opacity="0.6"/>'
               f'<rect class="pulse" x="{W-R+4}" y="{yl-9:.1f}" width="{R-10}" height="18" rx="2" fill="{t["tag"]}"/>'
               + mono_text(W - R + 4 + (R - 10) / 2, yl + 4, fmt(last["close"]), 11, anchor="middle", weight=700,
                           extra=f'fill="{t["tagtext"]}"') + "</g>")
    # Clawd recorre el ritmo, analiza la ultima vela y propone; la decision la toma una persona
    cw_css, cw_svg = render_clawd(
        t, [(L + i * slot + slot / 2, Y(v)) for i, v in enumerate(s["ema"])],
        seat=(W - R + 4 + (R - 10) / 2, yl - 9),          # encima de la etiqueta del precio
        col_x=L + (n - 1) * slot, col_w=slot, y_hi=Y(last["high"]), y_lo=Y(last["low"]),
        close=last["close"], ema=ema_now, gap=gap, top=TOP, bot=BOT, width=W,
    )
    css.append(cw_css)
    out.append(cw_svg)
    # fila de estadisticas
    bw_ = s["best_week"]
    stats = [
        ("total 12 meses", fmt(s["total"])),
        ("max. 52 sem.", fmt(s["high52"])),
        ("mejor semana", f"{fmt(bw_['vol'])}  ({bw_['start'].day} {MESES[bw_['start'].month-1]})"),
        ("racha actual", f"{s['streak']} d"),
        ("racha max.", f"{s['best_streak']} d"),
        ("dias activos", f"{s['active_days']}/365"),
    ]
    out.append(f'<line x1="1" y1="{H-36}" x2="{W-1}" y2="{H-36}" stroke="{t["frame"]}"/>')
    x = 18.0
    for k, v in stats:
        out.append(mono_text(x, H - 14, k, 10, "dim"))
        x += len(k) * 6 + 8
        out.append(mono_text(x, H - 14, v, 11, "ink", weight=700))
        x += len(v) * 6.6 + 20
    return head(W, H, t, "\n".join(css)) + "".join(out) + "</svg>\n"


# ----------------------------------------------------------------------------- Clawd
# Clawd es la mascota de Claude (Anthropic). Pixel art sacado del logo de bloques de Claude Code
#   " ▐▛███▜▌" / "▝▜█████▛▘" / "  ▘▘ ▝▝"
# cada caracter son 2x2 cuadrantes, asi que queda en 18 x 5 "pixeles" el doble de altos que de anchos.
CLAWD_BODY = [
    "...############...",
    "...############...",
    ".################.",
    "...############...",
]
CLAWD_EYES = [(5, 1), (12, 1)]                       # (columna, fila)
CLAWD_LEGS = ([4, 6, 11, 13], [5, 7, 10, 12])         # dos poses para caminar
CW_T, CW_DELAY = 16.0, 3.4                            # ciclo y espera hasta que el grafico termina de dibujarse
CW_PW, CW_PH = 2.2, 4.4                               # tamaño de cada pixel


def clawd_sprite(t: dict, pw: float = CW_PW, ph: float = CW_PH) -> str:
    """Sprite con el origen en el centro de los pies."""
    ox, oy = -9 * pw, -5 * ph
    body = []
    for r, row in enumerate(CLAWD_BODY):
        c = 0
        while c < len(row):
            if row[c] != "#":
                c += 1
                continue
            e = c
            while e < len(row) and row[e] == "#":
                e += 1
            body.append(f'<rect x="{ox + c*pw:.1f}" y="{oy + r*ph:.1f}" width="{(e-c)*pw:.1f}" height="{ph:.1f}"/>')
            c = e
    out = [f'<g fill="{t["clawd"]}">' + "".join(body) + "</g>"]
    for c, r in CLAWD_EYES:
        out.append(f'<rect class="cw-eye" x="{ox + c*pw:.1f}" y="{oy + r*ph:.1f}" width="{pw:.1f}" '
                   f'height="{ph:.1f}" fill="{t["clawd_eye"]}"/>')
    for k, cols in enumerate(CLAWD_LEGS):
        legs = "".join(f'<rect x="{ox + c*pw:.1f}" y="{oy + 4*ph:.1f}" width="{pw:.1f}" height="{ph:.1f}"/>'
                       for c in cols)
        hidden = "" if k == 0 else ' opacity="0"'
        out.append(f'<g class="cw-leg{k}" fill="{t["clawd"]}"{hidden}>{legs}</g>')
    return f'<g shape-rendering="crispEdges">{"".join(out)}</g>'


def render_clawd(t, pts, seat, col_x, col_w, y_hi, y_lo, close, ema, gap, top, bot, width) -> tuple[str, str]:
    """Devuelve (css, svg). Ciclo: aparece, camina por el ritmo, salta a la etiqueta del precio, escanea
    la ultima vela, propone y una persona aprueba. Sin animacion (prefers-reduced-motion) queda la
    escena final quieta: Clawd sentado en el precio con la propuesta aprobada."""
    W0, W1, SCAN, BUB, STAMP, HOP, HOLD, GONE = 4, 50, 56, 58, 68, 69, 90, 95
    anim = lambda name, timing="linear": f"animation:{name} {CW_T}s {timing} {CW_DELAY}s infinite both"
    sh = 5 * CW_PH                                     # alto del sprite
    lx, ly = pts[-1]
    ex, ey = seat
    # recorrido: la linea del ritmo y un salto en arco hasta la etiqueta del precio
    route = list(pts) + [((lx + ex) / 2, min(ly, ey) - 22), (ex, ey)]

    # caminar a velocidad constante: cada vertice en proporcion a la distancia recorrida
    acc = [0.0]
    for (x0, y0), (x1, y1) in zip(route, route[1:]):
        acc.append(acc[-1] + ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5)
    walk = [f"0%{{transform:translate({route[0][0]:.1f}px,{route[0][1]:.1f}px)}}"]
    for (x, y), d in zip(route, acc):
        walk.append(f"{W0 + (W1 - W0) * d / (acc[-1] or 1):.2f}%{{transform:translate({x:.1f}px,{y:.1f}px)}}")
    walk.append(f"100%{{transform:translate({ex:.1f}px,{ey:.1f}px)}}")

    # patas: alternan cada 0.28 s mientras camina
    step = 0.28 / CW_T * 100
    legs = {0: [], 1: []}
    k, p = 0, float(W0)
    while p < W1:
        legs[0].append(f"{p:.2f}%{{opacity:{1 - k % 2}}}")
        legs[1].append(f"{p:.2f}%{{opacity:{k % 2}}}")
        k, p = k + 1, p + step
    legs[0].append(f"{W1}%,100%{{opacity:1}}")
    legs[1].append(f"{W1}%,100%{{opacity:0}}")

    # globo: la propuesta sale de los datos del dia; la ultima fila es la decision humana
    if gap <= -10:
        prop = "retomar el ritmo"
    elif gap >= 10:
        prop = "consolidar la subida"
    else:
        prop = "mantener el ritmo"
    lines = [("clawd  ·  analisis", 9, f'style="fill:{t["clawd"]}"', 700),
             (f"semana {fmt(close)}  ·  ritmo {fmt(ema)}  ({gap:+.0f}%)", 11, "", None),
             (f"propuesta: {prop}", 11, 'class="ink"', 700)]
    dec = "decision humana:"
    sw, sht = 128, 22                                   # sello
    bw = max(max(len(x) * size * 0.6 for x, size, _, _ in lines), len(dec) * 6 + 10 + sw) + 24
    bh = 88
    bx = min(width - 10, ex + 24) - bw
    above = ey - sh - 12 - bh >= top + 4
    by = ey - sh - 12 - bh if above else min(ey + 12, bot - bh)
    tail_y0, tail_y1 = (by + bh, by + bh + 8) if above else (by, by - 8)
    tx = min(max(ex, bx + 12), bx + bw - 12)
    bubble = [
        f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh}" rx="4" fill="{t["bg"]}" '
        f'stroke="{t["clawd"]}" stroke-opacity="0.8"/>',
        f'<path d="M{tx-5:.1f},{tail_y0:.1f} L{tx:.1f},{tail_y1:.1f} L{tx+5:.1f},{tail_y0:.1f}" '
        f'fill="{t["bg"]}" stroke="{t["clawd"]}" stroke-opacity="0.8"/>',
        f'<line x1="{tx-4:.1f}" y1="{tail_y0:.1f}" x2="{tx+4:.1f}" y2="{tail_y0:.1f}" stroke="{t["bg"]}" stroke-width="2"/>',
    ]
    for i, (txt, size, attr, weight) in enumerate(lines):
        bubble.append(mono_text(bx + 12, by + 17 + i * 16, txt, size, weight=weight, extra=attr))
    bubble.append(f'<line x1="{bx+12:.1f}" y1="{by+58:.1f}" x2="{bx+bw-12:.1f}" y2="{by+58:.1f}" '
                  f'stroke="{t["clawd"]}" stroke-opacity="0.35" stroke-dasharray="2 4"/>')
    bubble.append(mono_text(bx + 12, by + 76, dec, 10, "dim"))
    sx, sy = bx + 12 + len(dec) * 6 + 10, by + 62
    bubble.append(f'<g class="cw-pend">{mono_text(sx + 8, sy + 15, "pendiente...", 10, "mute")}</g>')

    # sello de aprobacion: cae sobre la fila de la decision
    stamp = (f'<rect x="{sx:.1f}" y="{sy:.1f}" width="{sw}" height="{sht}" rx="3" fill="{t["bg"]}" '
             f'stroke="{t["up"]}" stroke-width="2"/>'
             f'<path d="M{sx+10:.1f},{sy+11:.1f} l4,4 l8,-9" fill="none" stroke="{t["up"]}" stroke-width="2.2" '
             f'stroke-linecap="round" stroke-linejoin="round"/>'
             + mono_text(sx + 28, sy + 15, "APROBADO · SRGO", 10, "up", weight=700))

    css = "\n".join([
        f".cw-fade{{{anim('cw-fade')}}}",
        f"@keyframes cw-fade{{0%{{opacity:0}}{W0}%,{HOLD}%{{opacity:1}}{GONE}%,100%{{opacity:0}}}}",
        f".cw-walk{{{anim('cw-walk')}}}",
        f"@keyframes cw-walk{{{''.join(walk)}}}",
        f".cw-leg0{{{anim('cw-leg0', 'step-end')}}} @keyframes cw-leg0{{{''.join(legs[0])}}}",
        f".cw-leg1{{{anim('cw-leg1', 'step-end')}}} @keyframes cw-leg1{{{''.join(legs[1])}}}",
        f".cw-hop{{{anim('cw-hop', 'ease-out')}}}",
        f"@keyframes cw-hop{{0%,{HOP}%{{transform:none}}{HOP+1.2}%{{transform:translateY(-9px)}}"
        f"{HOP+2.4}%{{transform:none}}{HOP+3.4}%{{transform:translateY(-4px)}}{HOP+4.2}%,100%{{transform:none}}}}",
        f".cw-eye{{transform-box:fill-box;transform-origin:center;{anim('cw-blink')}}}",
        f"@keyframes cw-blink{{0%,51.5%,52.9%,80%,81.4%,100%{{transform:none}}52.2%,80.7%{{transform:scaleY(.15)}}}}",
        f".cw-scan{{{anim('cw-scan', 'ease-in-out')}}}",
        f"@keyframes cw-scan{{0%,{W1}%{{opacity:0;transform:translateY({y_hi - 6:.1f}px)}}"
        f"{W1+0.6}%{{opacity:1;transform:translateY({y_hi - 6:.1f}px)}}"
        f"{SCAN-0.6}%{{opacity:1;transform:translateY({y_lo + 4:.1f}px)}}"
        f"{SCAN}%,100%{{opacity:0;transform:translateY({y_lo + 4:.1f}px)}}}}",
        f".cw-bubble{{{anim('cw-bubble', 'ease-out')}}}",
        f"@keyframes cw-bubble{{0%,{SCAN}%{{opacity:0;transform:translateY(4px)}}{BUB}%,{HOLD}%{{opacity:1;transform:none}}"
        f"{GONE}%,100%{{opacity:0;transform:none}}}}",
        f".cw-pend{{{anim('cw-pend', 'step-end')}}}",
        f"@keyframes cw-pend{{0%{{opacity:1}}61%{{opacity:.3}}63%{{opacity:1}}65%{{opacity:.3}}"
        f"{STAMP - 1}%,100%{{opacity:1}}}}",
        f".cw-stamp{{transform-box:fill-box;transform-origin:center;transform:rotate(-4deg);{anim('cw-stamp', 'ease-in')}}}",
        f"@keyframes cw-stamp{{0%,{STAMP-2}%{{opacity:0;transform:rotate(-4deg) scale(1.8)}}"
        f"{STAMP}%,{HOLD}%{{opacity:1;transform:rotate(-4deg) scale(1)}}{GONE}%,100%{{opacity:0;transform:rotate(-4deg)}}}}",
    ])
    svg = (
        f'<rect class="cw-scan" x="{col_x:.1f}" y="0" width="{col_w:.1f}" height="2" fill="{t["clawd"]}" opacity="0"/>'
        f'<g class="cw-fade"><g class="cw-walk" style="transform:translate({ex:.1f}px,{ey:.1f}px)">'
        f'<g class="cw-hop">{clawd_sprite(t)}</g></g></g>'
        f'<g class="cw-bubble">{"".join(bubble)}<g class="cw-stamp">{stamp}</g></g>'
    )
    return css, svg


def render_langs(t: dict, langs: list[tuple[str, int]], user: dict) -> str:
    rows = len(langs)
    W, H = 900, 74 + rows * 26 + 20
    total = sum(v for _, v in langs) or 1
    css = [
        ".bar{transform-origin:left;animation:grow .9s cubic-bezier(.2,.8,.2,1) both} "
        "@keyframes grow{from{transform:scaleX(0)}}",
    ]
    out = []
    out.append(f'<rect x="1" y="1" width="{W-2}" height="30" fill="{t["frame"]}" opacity="0.55"/>')
    out.append(mono_text(18, 21, "LIBRO DE ORDENES", 13, "ink", weight=700))
    out.append(mono_text(170, 21, "lenguajes por bytes en repositorios propios", 12, "dim"))
    repos = user["repositories"]["totalCount"]
    out.append(mono_text(W - 18, 21, f"{repos} repos  ·  {user['followers']['totalCount']} seguidores", 11, "dim", anchor="end"))
    out.append(mono_text(30, 56, "lenguaje", 10, "mute"))
    out.append(mono_text(160, 56, "profundidad", 10, "mute"))
    out.append(mono_text(W - 150, 56, "bytes", 10, "mute", anchor="end"))
    out.append(mono_text(W - 30, 56, "peso", 10, "mute", anchor="end"))
    barL, barR = 160, W - 260
    for i, (name, size) in enumerate(langs):
        y = 80 + i * 26
        pct = size / total * 100
        w = (barR - barL) * size / langs[0][1]
        out.append(mono_text(30, y, name, 12, "ink" if i == 0 else "", weight=700 if i == 0 else None))
        out.append(f'<rect x="{barL}" y="{y-11}" width="{barR-barL}" height="14" fill="{t["grid"]}"/>')
        out.append(f'<rect class="bar" style="animation-delay:{i*90}ms" x="{barL}" y="{y-11}" width="{w:.1f}" height="14" '
                   f'fill="{t["up"] if i == 0 else t["ink"]}" opacity="{1 if i == 0 else 0.85 - i*0.08:.2f}"/>')
        out.append(mono_text(W - 150, y, fmt(size), 11, "dim", anchor="end"))
        out.append(mono_text(W - 30, y, f"{pct:5.1f}%", 12, anchor="end"))
    return head(W, H, t, "\n".join(css)) + "".join(out) + "</svg>\n"


# ----------------------------------------------------------------------------- formacion y contacto

FORMACION = [  # (modulo, completado)
    ("Introduction to Universal AI", True),
    ("Python Coding, parte 1", True),
    ("Python Coding, parte 2", True),
    ("Foundations of Data Analytics and ML", True),
    ("Supervised and Unsupervised Learning", True),
    ("Foundations of Neural Networks", True),
    ("Hands-On Deep Learning", True),
    ("Deep Learning and Computer Vision", True),
    ("Data-Driven Prescriptive AI", True),
    ("Model-Driven Prescriptive AI, Part 1", False),
]
USMP = dict(carrera="Ingenieria de Computacion y Sistemas", ciclo=8, ciclos=10)


def render_formacion(t: dict) -> str:
    W, H = 900, 348
    n = len(FORMACION)
    done = sum(1 for _, d in FORMACION if d)
    L, R, TOP, BOT = 40, 470, 66, 236   # area de la curva
    step = 1.8 / n                       # segundos por escalon
    css = [
        ".curve{stroke-dasharray:1;stroke-dashoffset:1;animation:draw 1.8s linear .2s forwards}",
        "@keyframes draw{to{stroke-dashoffset:0}}",
        ".m{opacity:0;animation:pop .35s cubic-bezier(.2,.8,.2,1) forwards}",
        "@keyframes pop{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}",
        ".row{opacity:0;animation:pop .4s ease-out forwards}",
        ".live{animation:live 1.6s ease-in-out infinite} @keyframes live{50%{opacity:.25}}",
        ".seg{transform-origin:left;animation:grow .5s cubic-bezier(.2,.8,.2,1) both} @keyframes grow{from{transform:scaleX(0)}}",
    ]
    out = []
    out.append(f'<rect x="1" y="1" width="{W-2}" height="30" fill="{t["frame"]}" opacity="0.55"/>')
    out.append(mono_text(18, 21, "CURVA DE FORMACION", 13, "ink", weight=700))
    out.append(mono_text(190, 21, "Universal AI Program  ·  MIT Open Learning  ·  desde may. 2026", 12, "dim"))
    out.append(mono_text(W - 18, 21, f"{done}/{n} modulos  ·  {done/n*100:.0f}%", 11, "dim", anchor="end"))

    # rejilla
    for i in range(0, n + 1, 2):
        y = BOT - (BOT - TOP) * i / n
        out.append(f'<line x1="{L}" y1="{y:.1f}" x2="{R}" y2="{y:.1f}" stroke="{t["grid"]}"/>')
        out.append(mono_text(L - 6, y + 4, str(i), 10, "mute", anchor="end"))
    out.append(mono_text(L, TOP - 14, "modulos completados", 10, "mute"))
    out.append(mono_text(R, BOT + 16, "secuencia del programa", 10, "mute", anchor="end"))

    # escalera: cada modulo completado sube un peldano
    sw = (R - L) / n
    pts = [(L, BOT)]
    for i, (_, d) in enumerate(FORMACION):
        x0 = L + i * sw
        y_prev = pts[-1][1]
        if d:
            y_new = BOT - (BOT - TOP) * (i + 1) / n
            pts += [(x0 + sw * 0.35, y_prev), (x0 + sw * 0.35, y_new), (x0 + sw, y_new)]
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    out.append(f'<polyline class="curve" pathLength="1" points="{poly}" fill="none" stroke="{t["up"]}" stroke-width="2" stroke-linejoin="round"/>')
    # relleno bajo la curva
    fillpts = poly + f" {pts[-1][0]:.1f},{BOT} {L},{BOT}"
    out.append(f'<polygon points="{fillpts}" fill="{t["up"]}" opacity="0.07"/>')
    # modulo en curso: proyeccion punteada
    nxt = [i for i, (_, d) in enumerate(FORMACION) if not d]
    if nxt:
        i = nxt[0]
        x0 = L + i * sw
        y_cur = pts[-1][1]
        y_new = BOT - (BOT - TOP) * (i + 1) / n
        out.append(f'<polyline class="m" style="animation-delay:{0.2 + step*done + .1:.2f}s" points="{x0:.1f},{y_cur:.1f} {x0 + sw*0.35:.1f},{y_cur:.1f} {x0 + sw*0.35:.1f},{y_new:.1f} {x0 + sw:.1f},{y_new:.1f}" '
                   f'fill="none" stroke="{t["ink"]}" stroke-width="1.6" stroke-dasharray="3 4"/>')
        out.append(f'<circle class="m live" style="animation-delay:{0.2 + step*done + .3:.2f}s,{0.2 + step*done + .6:.2f}s" cx="{x0 + sw*0.35:.1f}" cy="{(y_cur + y_new)/2:.1f}" r="4" fill="{t["ink"]}"/>')
        out.append(mono_text(x0 + sw * 0.35 + 10, y_cur + 16, "en curso", 10,
                             extra=f'class="m ink" style="animation-delay:{0.2 + step*done + .4:.2f}s"'))
    # marcadores numerados en cada peldano completado
    for i, (_, d) in enumerate(FORMACION):
        if not d:
            continue
        x = L + i * sw + sw * 0.35
        y = BOT - (BOT - TOP) * (i + 1) / n
        out.append(f'<g class="m" style="animation-delay:{0.2 + step*(i+1):.2f}s">'
                   f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{t["bg"]}" stroke="{t["up"]}" stroke-width="1.5"/>'
                   + mono_text(x, y + 3.5, str(i + 1), 9, anchor="middle", weight=700, extra=f'fill="{t["up"]}"') + "</g>")

    # libro mayor de modulos
    LX = 500
    out.append(mono_text(LX, TOP - 14, "libro mayor", 10, "mute"))
    out.append(mono_text(W - 30, TOP - 14, "estado", 10, "mute", anchor="end"))
    for i, (name, d) in enumerate(FORMACION):
        y = TOP + 4 + i * 18
        dly = 0.2 + step * (i + 1)
        out.append(f'<g class="row" style="animation-delay:{dly:.2f}s">')
        out.append(mono_text(LX, y, f"{i+1:02d}", 10, "mute"))
        out.append(mono_text(LX + 22, y, name, 11, "" if d else "ink", weight=None if d else 700))
        if d:
            out.append(mono_text(W - 30, y, "✔ ok", 10, "up", anchor="end"))
        else:
            out.append(mono_text(W - 30, y, "▶ en curso", 10, "ink", anchor="end", weight=700))
        out.append("</g>")

    # posicion USMP: bono que vence al terminar la carrera
    y0 = 272
    out.append(f'<line x1="1" y1="{y0 - 12}" x2="{W-1}" y2="{y0 - 12}" stroke="{t["frame"]}"/>')
    out.append(mono_text(18, y0 + 6, "POSICION USMP", 12, "ink", weight=700))
    out.append(mono_text(130, y0 + 6, USMP["carrera"], 11))
    out.append(mono_text(W - 18, y0 + 6, f"ciclo {USMP['ciclo']} de {USMP['ciclos']}  ·  {USMP['ciclo']/USMP['ciclos']*100:.0f}% amortizado", 11, "dim", anchor="end"))
    bx, bw_, by = 18, W - 36, y0 + 18
    gap = 4
    segw = (bw_ - gap * (USMP["ciclos"] - 1)) / USMP["ciclos"]
    for i in range(USMP["ciclos"]):
        x = bx + i * (segw + gap)
        out.append(f'<rect x="{x:.1f}" y="{by}" width="{segw:.1f}" height="14" rx="2" fill="{t["grid"]}"/>')
        if i < USMP["ciclo"]:
            col = t["ink"] if i == USMP["ciclo"] - 1 else t["up"]
            out.append(f'<rect class="seg" style="animation-delay:{0.3 + i*0.08:.2f}s" x="{x:.1f}" y="{by}" width="{segw:.1f}" height="14" rx="2" fill="{col}" opacity="{0.9 if i == USMP["ciclo"]-1 else 0.6}"/>')
        now = i == USMP["ciclo"] - 1
        out.append(mono_text(x + segw / 2, by + 28, "ahora" if now else f"c{i+1}", 9, "ink" if now else "mute",
                             anchor="middle", weight=700 if now else None))
    return head(W, H, t, "\n".join(css)) + "".join(out) + "</svg>\n"


CONTACTO = dict(
    linkedin_label="linkedin.com/in/sergio-ascurra-perez",
    # El correo no vive en el codigo: se toma de CONTACT_EMAIL (variable de repositorio en Actions).
    email=os.environ.get("CONTACT_EMAIL") or "pulsa para escribirme",
)


def render_ticket(t: dict) -> str:
    W, H = 900, 238
    css = [
        ".row{opacity:0;animation:print .3s ease-out forwards}",
        "@keyframes print{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}",
    ]
    left = [
        ("activo", "SRGO  ·  Sergio Sebastian Ascurra Perez", ""),
        ("operacion", "COMPRA  ·  experiencia profesional", ""),
        ("estado", "ejecutada  ·  posicion en cartera", "up"),
        ("mercado", "ML aplicado  ·  agentes  ·  desarrollo de software", ""),
    ]
    right = [
        ("ubicacion", "Lima, PE", ""),
        ("canal", "abierto a conversar", "up"),
        ("temas", "ideas, proyectos y colaboraciones", ""),
        ("condicion", "datos reales, trazabilidad y control humano", ""),
    ]
    out = []
    out.append(f'<rect x="1" y="1" width="{W-2}" height="30" fill="{t["frame"]}" opacity="0.55"/>')
    out.append(mono_text(18, 21, "TICKET DE ORDEN", 13, "ink", weight=700))
    out.append(mono_text(160, 21, "#SRGO-2026-001", 12, "dim"))
    out.append(f'<circle cx="{W-110}" cy="16" r="4" fill="{t["up"]}"/>')
    out.append(mono_text(W - 18, 21, "EJECUTADA", 12, "up", anchor="end", weight=700))
    for col, x in ((left, 30), (right, 480)):
        for i, (k, v, cls) in enumerate(col):
            y = 62 + i * 30
            out.append(f'<g class="row" style="animation-delay:{0.15 + i*0.18 + (0.09 if x > 100 else 0):.2f}s">')
            out.append(mono_text(x, y, k, 10, "mute"))
            out.append(mono_text(x, y + 14, v, 12, cls, weight=700 if cls else None))
            out.append(f'<line x1="{x}" y1="{y+22}" x2="{x+400}" y2="{y+22}" stroke="{t["grid"]}"/>')
            out.append("</g>")
    # perforacion y llamada a la accion
    y = H - 42
    out.append(f'<line x1="14" y1="{y}" x2="{W-14}" y2="{y}" stroke="{t["frame"]}" stroke-dasharray="2 5"/>')
    out.append(f'<g class="row" style="animation-delay:1.1s">'
               + mono_text(30, y + 26, "abrir canal:", 11, "dim")
               + mono_text(126, y + 26, "F1 LinkedIn", 11, "ink", weight=700)
               + mono_text(222, y + 26, "F2 Email", 11, "ink", weight=700)
               + mono_text(W - 30, y + 26, "sin ordenes pendientes  ·  canal abierto", 10, "mute", anchor="end")
               + "</g>")
    return head(W, H, t, "\n".join(css)) + "".join(out) + "</svg>\n"


def render_key(t: dict, fkey: str, title: str, sub: str) -> str:
    W, H = 440, 64
    out = []
    out.append(f'<rect x="12" y="10" width="44" height="44" rx="4" fill="{t["ink"]}"/>')
    out.append(mono_text(34, 38, fkey, 15, anchor="middle", weight=700, extra=f'fill="{t["tagtext"]}"'))
    out.append(mono_text(70, 30, title, 14, "ink", weight=700))
    out.append(mono_text(70, 48, sub, 11, "dim"))
    out.append(mono_text(W - 16, 38, "↵", 16, "dim", anchor="end"))
    return head(W, H, t) + "".join(out) + "</svg>\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--login", default="SergioAscurraPerez")
    ap.add_argument("--out", default="assets")
    ap.add_argument("--offline", help="JSON guardado de la API (para pruebas)")
    ap.add_argument("--dump", help="guarda la respuesta de la API en este archivo")
    a = ap.parse_args()

    if a.offline:
        with open(a.offline, encoding="utf-8") as f:
            raw = json.load(f)
        user = raw["data"]["user"] if "data" in raw else raw
    else:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            sys.exit("Falta GITHUB_TOKEN")
        user = fetch(a.login, token)
        if a.dump:
            with open(a.dump, "w", encoding="utf-8") as f:
                json.dump({"data": {"user": user}}, f)

    series = build_series(user)
    langs = build_languages(user)
    os.makedirs(a.out, exist_ok=True)
    for name, t in THEMES.items():
        files = {
            f"header-{name}.svg": render_header(t),
            f"chart-{name}.svg": render_chart(t, series),
            f"langs-{name}.svg": render_langs(t, langs, user),
            f"formacion-{name}.svg": render_formacion(t),
            f"ticket-{name}.svg": render_ticket(t),
            f"key-linkedin-{name}.svg": render_key(t, "F1", "LinkedIn", CONTACTO["linkedin_label"]),
            f"key-email-{name}.svg": render_key(t, "F2", "Email", CONTACTO["email"]),
        }
        for fn, svg in files.items():
            with open(os.path.join(a.out, fn), "w", encoding="utf-8", newline="\n") as f:
                f.write(svg)
            print("ok", fn, f"{len(svg)//1024} KB")


if __name__ == "__main__":
    main()
