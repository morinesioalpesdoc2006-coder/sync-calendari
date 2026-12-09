"""
Esportazione delle tabelle del cruscotto: Excel, PDF e WhatsApp.

Ogni esportazione riceve una lista di tabelle `[(titolo, DataFrame), ...]`:
  • excel()  → un foglio per tabella;
  • pdf()    → A4 orizzontale con logo, colori del sito e numero di pagina;
  • testo_whatsapp() → messaggio sintetico con grassetto, emoji ed elenchi puntati;
  • pdf_calendario() → il mese da stampare, una riga per alloggio;
  • barra()  → i tre pulsanti nel cruscotto. "Invia su WhatsApp" sul telefono allega direttamente il PDF
               (menu Condividi del telefono); dove non si può, apre WhatsApp con il riassunto in testo.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import io
import json
import re
from pathlib import Path
from urllib.parse import quote

import pandas as pd

import tema

LOGO = Path(__file__).with_name("static") / "logo.png"
T = tema.COLORI     # colori: solo quelli del tema (tema.py)
SIGLE_GIORNI = ["lu", "ma", "me", "gi", "ve", "sa", "do"]
Tabelle = list[tuple[str, pd.DataFrame]]


def _cella(x) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    return str(x)


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
def excel(tabelle: Tabelle) -> bytes:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    buffer = io.BytesIO()
    usati: set[str] = set()
    with pd.ExcelWriter(buffer, engine="openpyxl") as scrittore:
        for titolo, df in tabelle:
            base = re.sub(r"[\[\]:*?/\\]", "", titolo)[:28] or "Foglio"
            nome, n = base, 2
            while nome in usati:
                nome, n = f"{base[:25]} {n}", n + 1
            usati.add(nome)
            df.to_excel(scrittore, sheet_name=nome, index=False)
            foglio = scrittore.sheets[nome]
            for cella in foglio[1]:
                cella.font = Font(bold=True, color="FFFFFF")
                cella.fill = PatternFill("solid", fgColor=T["prenotazioni"][1:])
                cella.alignment = Alignment(vertical="center", wrap_text=True)
            for i, colonna in enumerate(df.columns, start=1):
                larghezza = max([len(str(colonna))] + [len(_cella(v)) for v in df[colonna].head(300)])
                foglio.column_dimensions[get_column_letter(i)].width = min(max(larghezza + 2, 8), 60)
            foglio.freeze_panes = "A2"
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
# I caratteri standard del PDF conoscono solo l'alfabeto occidentale: frecce e simboli vanno tradotti.
SOSTITUZIONI = {"→": "->", "✅": "OK", "❌": "NO", "✓": "si", "✗": "no", "■": "X", "◐": "/", "●": "X",
                "≤": "<=", "≥": ">=", "·": "-"}


def _testo_pdf(x) -> str:
    testo = _cella(x)
    for da, a in SOSTITUZIONI.items():
        testo = testo.replace(da, a)
    return testo.encode("cp1252", "ignore").decode("cp1252").strip()


def _stili() -> dict:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.styles import ParagraphStyle

    s = {nome: colors.HexColor(valore) for nome, valore in T.items()}
    s["titolo"] = ParagraphStyle("t", fontName="Times-Bold", fontSize=20, leading=24, textColor=s["marrone"])
    s["sotto"] = ParagraphStyle("s", fontName="Helvetica", fontSize=10, leading=13, textColor=s["prenotazioni"])
    s["sezione"] = ParagraphStyle("z", fontName="Times-Bold", fontSize=14, leading=18, textColor=s["marrone"],
                                  spaceBefore=10, spaceAfter=4)
    s["cella"] = ParagraphStyle("c", fontName="Helvetica", fontSize=8.5, leading=10.5, textColor=s["marrone"],
                                alignment=TA_LEFT)
    s["testa"] = ParagraphStyle("h", parent=s["cella"], fontName="Helvetica-Bold", textColor=colors.white)
    return s


def _pagina() -> tuple[tuple[float, float], float]:
    """Formato (A4 orizzontale) e larghezza utile."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import cm

    pagina = landscape(A4)
    return pagina, pagina[0] - 2.4 * cm


def _blocco_tabella(nome: str, df: pd.DataFrame, s: dict) -> list:
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    blocco = [Paragraph(html.escape(_testo_pdf(nome)), s["sezione"])]
    if df.empty:
        return blocco + [Paragraph("Nessun dato.", s["cella"])]
    _, utile = _pagina()
    colonne = [_testo_pdf(c) for c in df.columns]
    righe = [[_testo_pdf(v) for v in riga] for riga in df.itertuples(index=False)]
    # larghezze proporzionali al contenuto, con un minimo e un massimo
    pesi = [min(max([len(c)] + [len(r[i]) for r in righe[:200]]), 40) + 3 for i, c in enumerate(colonne)]
    larghezze = [utile * p / sum(pesi) for p in pesi]
    dati = ([[Paragraph(html.escape(c), s["testa"]) for c in colonne]]
            + [[Paragraph(html.escape(v).replace("\n", "<br/>"), s["cella"]) for v in r] for r in righe])
    tabella = Table(dati, colWidths=larghezze, repeatRows=1)
    comandi = [("BACKGROUND", (0, 0), (-1, 0), s["prenotazioni"]),
               ("GRID", (0, 0), (-1, -1), 0.4, s["pietra"]),
               ("VALIGN", (0, 0), (-1, -1), "TOP"),
               ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    comandi += [("BACKGROUND", (0, i), (-1, i), s["crema"] if i % 2 else colors.white) for i in range(1, len(dati))]
    tabella.setStyle(TableStyle(comandi))
    return blocco + [tabella]


def _documento(titolo: str, sottotitolo: str, contenuto: list, s: dict) -> bytes:
    """Impagina: intestazione con logo e titolo, contenuto, piè di pagina con il numero."""
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    pagina, utile = _pagina()
    buffer = io.BytesIO()
    documento = SimpleDocTemplate(buffer, pagesize=pagina, leftMargin=1.2 * cm, rightMargin=1.2 * cm,
                                  topMargin=1.1 * cm, bottomMargin=1.3 * cm, title=_testo_pdf(titolo),
                                  author="Alpes d'OC")
    intestazione = [Paragraph(html.escape(_testo_pdf(titolo)), s["titolo"])]
    generato = f"Creato il {dt.datetime.now():%d/%m/%Y alle %H:%M}"
    intestazione.append(Paragraph(html.escape(_testo_pdf(f"{sottotitolo} - {generato}" if sottotitolo
                                                          else generato)), s["sotto"]))
    if LOGO.exists():
        testa = Table([[Image(str(LOGO), 1.6 * cm, 1.6 * cm), intestazione]], colWidths=[2 * cm, utile - 2 * cm])
        testa.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        storia = [testa]
    else:
        storia = intestazione
    storia.append(Spacer(1, 0.3 * cm))

    def piede(tela, doc):
        tela.saveState()
        tela.setFont("Helvetica", 8)
        tela.setFillColor(s["prenotazioni"])
        tela.drawString(1.2 * cm, 0.7 * cm, "Alpes d'OC - Morinesio")
        tela.drawRightString(pagina[0] - 1.2 * cm, 0.7 * cm, f"Pagina {doc.page}")
        tela.setStrokeColor(s["pietra"])
        tela.line(1.2 * cm, 1.0 * cm, pagina[0] - 1.2 * cm, 1.0 * cm)
        tela.restoreState()

    documento.build(storia + contenuto, onFirstPage=piede, onLaterPages=piede)
    return buffer.getvalue()


def pdf(titolo: str, tabelle: Tabelle, sottotitolo: str = "") -> bytes:
    s = _stili()
    return _documento(titolo, sottotitolo, [x for nome, df in tabelle for x in _blocco_tabella(nome, df, s)], s)


# Una riga del calendario: (alloggio, [(primo giorno, quanti giorni, testo, confermata?), ...]); i giorni contano da 0.
RigaCalendario = tuple[str, list[tuple[int, int, str, bool]]]


def pdf_calendario(titolo: str, giorni: list[dt.date], righe: list[RigaCalendario],
                   elenco: pd.DataFrame | None = None, sottotitolo: str = "") -> bytes:
    """Il mese da stampare: una riga per alloggio, ogni prenotazione è una barra col nome dell'ospite."""
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    s = _stili()
    _, utile = _pagina()
    larghezza_nome = 3.4 * cm
    larghezza_giorno = (utile - larghezza_nome) / len(giorni)
    corpo = 7.5
    dati = [["Alloggio"] + [f"{SIGLE_GIORNI[g.weekday()]}\n{g.day}" for g in giorni]]
    comandi = [("FONT", (0, 0), (-1, -1), "Helvetica", corpo), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", corpo),
               ("FONT", (0, 1), (0, -1), "Helvetica-Bold", 9), ("TEXTCOLOR", (0, 0), (-1, -1), s["marrone"]),
               ("BACKGROUND", (0, 0), (-1, 0), s["pietra"]), ("ALIGN", (1, 0), (-1, 0), "CENTER"),
               ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("GRID", (0, 0), (-1, -1), 0.4, s["pietra"]),
               ("LEFTPADDING", (1, 1), (-1, -1), 2), ("RIGHTPADDING", (1, 1), (-1, -1), 1)]
    comandi += [("BACKGROUND", (j, 1), (j, -1), s["crema"]) for j, g in enumerate(giorni, 1) if g.weekday() >= 5]
    for i, (nome, segmenti) in enumerate(righe, start=1):
        riga = [_testo_pdf(nome)] + [""] * len(giorni)
        for inizio, n, testo, confermata in segmenti:
            c0, c1 = inizio + 1, inizio + n
            massimo = max(int(n * larghezza_giorno / (corpo * 0.52)), 1)     # caratteri che ci stanno
            testo = _testo_pdf(testo)
            riga[c0] = testo if len(testo) <= massimo else testo[:max(massimo - 1, 1)] + "\u2026"
            if n > 1:
                comandi.append(("SPAN", (c0, i), (c1, i)))
            comandi += [("BACKGROUND", (c0, i), (c1, i), s["verde"] if confermata else s["ambra"]),
                        ("TEXTCOLOR", (c0, i), (c1, i), s["bianco"] if confermata else s["marrone"])]
        dati.append(riga)
    griglia = Table(dati, colWidths=[larghezza_nome] + [larghezza_giorno] * len(giorni),
                    rowHeights=[0.9 * cm] + [0.85 * cm] * len(righe), repeatRows=1)
    griglia.setStyle(TableStyle(comandi))
    legenda = Paragraph(f'<font backColor="{T["verde"]}" color="white">&nbsp;Confermata&nbsp;</font>'
                        f'&nbsp;&nbsp;&nbsp;<font backColor="{T["ambra"]}">&nbsp;Da confermare&nbsp;</font>'
                        f'&nbsp;&nbsp;&nbsp;Le caselle vuote sono notti libere.', s["sotto"])
    contenuto = [griglia, Spacer(1, 0.25 * cm), legenda]
    if elenco is not None:
        contenuto += _blocco_tabella("Elenco delle prenotazioni", elenco, s)
    return _documento(titolo, sottotitolo, contenuto, s)


# --------------------------------------------------------------------------- #
# WhatsApp
# --------------------------------------------------------------------------- #
# Richiesta di Ed (9/12/2026): messaggio sintetico ma chiaro, informazioni principali in risalto con
# grassetto (*…*), corsivo (_…_), emoji ed elenchi puntati. Le emoji sono solo nel messaggio WhatsApp,
# non nel cruscotto (lì solo icone a tinta unica).
EMOJI_TITOLO = (("calendario", "📅"), ("registri", "📒"), ("movimenti", "🧾"), ("alcol", "🧪"),
                ("contatti", "👥"), ("prenotazion", "🏡"))
EMOJI_STATO = (("conferm", "✅"), ("attesa", "⏳"), ("da confermare", "⏳"), ("annull", "❌"), ("rifiut", "❌"),
               ("assegn", "📥"))


def _emoji(testo: str, tabella: tuple, predefinita: str = "") -> str:
    basso = testo.lower()
    if basso.startswith("da confermare"):
        return "⏳"
    return next((e for parola, e in tabella if parola in basso), predefinita)


def _blocco_prenotazione(r: dict) -> str:
    """Una prenotazione: stato e nome in grassetto, poi alloggio, date, persone e telefono."""
    stato = r.get("Stato", "")
    righe = [f"{_emoji(stato, EMOJI_STATO, '•')} *{r.get('Ospite') or 'Senza nome'}*" + (f" _({stato.lower()})_"
                                                                                       if stato else "")]
    if r.get("Alloggio"):
        righe.append(f"🏠 {r['Alloggio']}")
    date = " → ".join(x[:5] for x in (r.get("Arrivo", ""), r.get("Partenza", "")) if x)
    notti = r.get("Notti", "")
    persone = r.get("Ospiti", "")
    dettagli = [f"📅 *{date}*" if date else "", f"{notti} nott{'e' if str(notti) == '1' else 'i'}" if notti else "",
                f"👥 {persone}" if persone else ""]
    if any(dettagli):
        righe.append(" · ".join(x for x in dettagli if x))
    if r.get("Telefono"):
        righe.append(f"📞 {r['Telefono']}")
    return "\n".join(righe)


def _riepilogo_stati(df: pd.DataFrame) -> str:
    if "Stato" not in df.columns or df.empty:
        return ""
    conteggi: dict[str, int] = {}
    for s in df["Stato"]:
        conteggi[_cella(s)] = conteggi.get(_cella(s), 0) + 1
    return " · ".join(f"{_emoji(s, EMOJI_STATO, '•')} {n} {s.lower()}" for s, n in conteggi.items())


def _blocco_generico(r: dict) -> str:
    """Una riga qualsiasi: il primo valore in grassetto, gli altri dopo, con l'etichetta solo se serve."""
    valori = [(k, v) for k, v in r.items() if v]
    if not valori:
        return ""
    (_, primo), *resto = valori
    altri = [v if k in ("Tipo", "Descrizione") else f"{k}: {v}" for k, v in resto]
    return f"• *{primo}*" + (" — " + " · ".join(altri) if altri else "")


def testo_whatsapp(titolo: str, tabelle: Tabelle, sottotitolo: str = "", massimo: int = 1800) -> str:
    """Messaggio WhatsApp: titolo con emoji, sottotitolo in corsivo, poi per ogni tabella un elenco puntato
    (le prenotazioni a blocchi: stato, nome, alloggio, date). Se è troppo lungo si ferma a un elemento intero
    e rimanda al PDF."""
    testa = [f"{_emoji(titolo, EMOJI_TITOLO, '📋')} *{titolo}*"] + ([f"_{sottotitolo}_"] if sottotitolo else [])
    blocchi: list[str] = []
    for nome, df in tabelle:
        n = len(df)
        if len(tabelle) > 1 or nome.lower() not in titolo.lower():
            blocchi.append(f"*{nome}* ({n})")
        if df.empty:
            blocchi.append("_Nessun dato._")
            continue
        prenotazioni = "Ospite" in df.columns
        if prenotazioni:
            blocchi.append(f"*{n} prenotazion{'e' if n == 1 else 'i'}*"
                           + (f": {riepilogo}" if (riepilogo := _riepilogo_stati(df)) else ""))
        for r in df.to_dict("records"):
            r = {k: _cella(v) for k, v in r.items()}
            blocchi.append(_blocco_prenotazione(r) if prenotazioni else _blocco_generico(r))
    separatore = "\n\n" if any("Ospite" in df.columns for _, df in tabelle) else "\n"
    testo = "\n".join(testa) + "\n\n" + separatore.join(b for b in blocchi if b)
    if len(testo) > massimo:
        corto = "\n".join(testa) + "\n"
        messi = 0
        for b in (b for b in blocchi if b):
            if len(corto) + len(b) + 80 > massimo:
                break
            corto += separatore + b
            messi += 1
        altri = len([b for b in blocchi if b]) - messi
        testo = corto + f"\n\n… _e altri {altri}: l'elenco completo è nel PDF_ 📄"
    return testo


def link_whatsapp(testo: str, numero: str = "") -> str:
    return f"https://wa.me/{numero}?text={quote(testo)}"


# --------------------------------------------------------------------------- #
# Pulsanti nel cruscotto
# --------------------------------------------------------------------------- #
def _nome_file(testo: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", testo.lower()).strip("-") or "esportazione"


def barra(titolo: str, tabelle: Tabelle, sottotitolo: str = "", chiave: str = "esporta",
          excel_pronto: bytes | None = None, pdf_pronto: bytes | None = None,
          tabelle_whatsapp: Tabelle | None = None, whatsapp_pronto: str | None = None) -> None:
    """Tre pulsanti: Excel, PDF, WhatsApp.

    `excel_pronto` / `pdf_pronto` sostituiscono i file generici (es. registri, calendario del mese);
    `tabelle_whatsapp` è la versione corta per il messaggio di testo (di solito poche colonne);
    `whatsapp_pronto` sostituisce del tutto il messaggio (es. le rimanenze dei registri).
    """
    import streamlit as st

    nome = f"{_nome_file(titolo)}-{dt.date.today():%Y%m%d}"
    documento = pdf_pronto or pdf(titolo, tabelle, sottotitolo)
    with st.container(key=f"barra-{chiave}"):
        st.markdown("**Scarica o invia questo elenco**")
        c1, c2, c3 = st.columns(3)
        c1.download_button("Excel", excel_pronto or excel(tabelle), file_name=f"{nome}.xlsx", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           key=f"xls-{chiave}", on_click="ignore", icon=":material/table_view:")
        c2.download_button("PDF", documento, icon=":material/picture_as_pdf:", file_name=f"{nome}.pdf", mime="application/pdf",
                           width="stretch", key=f"pdf-{chiave}", on_click="ignore")
        with c3:
            pulsante_whatsapp(documento, f"{nome}.pdf", titolo,
                              whatsapp_pronto or testo_whatsapp(titolo, tabelle_whatsapp or tabelle, sottotitolo),
                              chiave)


def pulsante_whatsapp(documento: bytes, nome_file: str, titolo: str, testo: str, chiave: str) -> None:
    """Sul telefono: menu Condividi con il PDF allegato (si sceglie WhatsApp). Altrove: WhatsApp con il testo."""
    import streamlit as st

    identificativo = "wa-" + re.sub(r"[^a-zA-Z0-9_-]", "", chiave)
    st.html(f"""
<button class="pulsante-whatsapp" id="{identificativo}" type="button">
  <span class="ico" aria-hidden="true">chat</span>Invia su WhatsApp
</button>
<script>
(function () {{
  const b = document.getElementById({json.dumps(identificativo)});
  if (!b || b.dataset.pronto) return;
  b.dataset.pronto = "1";
  const pdf = {json.dumps(base64.b64encode(documento).decode())};
  const nome = {json.dumps(nome_file)};
  const titolo = {json.dumps(titolo)};
  const wa = {json.dumps(link_whatsapp(testo))};
  b.addEventListener("click", async function () {{
    try {{
      const dati = Uint8Array.from(atob(pdf), c => c.charCodeAt(0));
      const file = new File([dati], nome, {{ type: "application/pdf" }});
      const mobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
      if (mobile && navigator.canShare && navigator.canShare({{ files: [file] }})) {{
        await navigator.share({{ files: [file], title: titolo, text: titolo }});
        return;
      }}
    }} catch (e) {{
      if (e && e.name === "AbortError") return;
    }}
    window.open(wa, "_blank", "noopener");
  }});
}})();
</script>""", unsafe_allow_javascript=True)
