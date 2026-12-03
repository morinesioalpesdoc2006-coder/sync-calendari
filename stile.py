"""
Aspetto del cruscotto, ispirato a www.alpesdoc.com: crema, marrone e oliva, titoli in Playfair Display,
logo con la croce occitana. Pensato per una lettura comoda: testo grande, pulsanti alti, contrasto forte.
I colori di base sono in .streamlit/config.toml; qui ci sono i ritocchi e i pezzi grafici comuni.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
from pathlib import Path

import streamlit as st

STATIC = Path(__file__).with_name("static")
LOGO = STATIC / "logo.png"
FAVICON = STATIC / "favicon.png"

MARRONE, MARRONE_MEDIO, OLIVA, CREMA, PIETRA, ROSSO = "#3A2516", "#6E4F31", "#8E8C66", "#F6F2EA", "#D2CCC1", "#910004"
COLORE_CONFERMATA, COLORE_ATTESA = "#6E4F31", "#D9B45A"

GIORNI = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
GIORNI_BREVI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
        "ottobre", "novembre", "dicembre"]

CSS = f"""
<style>
/* Pagina più raccolta e leggibile */
.block-container {{ max-width: 1180px; padding-top: 5.2rem; padding-bottom: 4rem; }}
h1, h2, h3 {{ color: {MARRONE}; }}
h1 {{ font-size: 2.3rem !important; }}

/* Menu in alto: voci grandi e ben distanziate */
header[data-testid="stHeader"] {{ background: {CREMA}; border-bottom: 1px solid {PIETRA}; }}
header[data-testid="stHeader"] a, header[data-testid="stHeader"] span {{ font-size: 1.02rem; }}

/* Pulsanti alti e facili da premere */
.stButton button, .stDownloadButton button, .stLinkButton a, .stFormSubmitButton button,
.stPageLink a {{ min-height: 3.2rem; font-weight: 600; font-size: 1.02rem; }}
.stButton button[kind="secondary"], .stDownloadButton button[kind="secondary"], .stLinkButton a[kind="secondary"] {{
  background: #FFFDF8; border: 2px solid {OLIVA}; color: {MARRONE};
}}
.stButton button[kind="secondary"]:hover, .stDownloadButton button:hover, .stLinkButton a:hover {{
  border-color: {MARRONE_MEDIO}; color: {MARRONE_MEDIO};
}}
.stPageLink a {{ background: #FFFDF8; border: 2px solid {OLIVA}; border-radius: 0.6rem; padding: 0.4rem 1rem; }}
.stPageLink a:hover {{ border-color: {MARRONE_MEDIO}; }}

/* Etichette dei campi ben visibili */
[data-testid="stWidgetLabel"] p {{ font-weight: 600; font-size: 1.02rem; }}

/* Schede (riquadri) */
[class*="st-key-card"] {{ background: #FFFDF8; border: 1px solid {PIETRA}; border-radius: 0.9rem;
  padding: 1.1rem 1.3rem; box-shadow: 0 1px 4px rgba(58, 37, 22, 0.07); }}
[class*="st-key-avviso"] {{ background: #FFF7E6; border: 2px solid {COLORE_ATTESA}; border-radius: 0.9rem;
  padding: 1.1rem 1.3rem; }}
[class*="st-key-fatto"] {{ background: #EEF4E8; border: 2px solid #4F7A3A; border-radius: 0.9rem;
  padding: 1.1rem 1.3rem; }}
[class*="st-key-barra"] {{ background: {CREMA}; border: 1px dashed {PIETRA}; border-radius: 0.9rem;
  padding: 0.8rem 1rem; }}

/* Linguette più grandi (Contrassegni) */
.stTabs [data-baseweb="tab"] {{ font-size: 1.08rem; padding: 0.7rem 1rem; }}
.stTabs [data-baseweb="tab"] p {{ font-size: 1.08rem; font-weight: 600; }}

/* Pulsante WhatsApp (HTML) con lo stesso aspetto degli altri */
.pulsante-whatsapp {{ width: 100%; min-height: 3.2rem; border-radius: 0.6rem; border: 2px solid #1DA851;
  background: #25D366; color: #0B3D1E; font: inherit; font-weight: 700; font-size: 1.02rem; cursor: pointer; }}
.pulsante-whatsapp:hover {{ background: #1EBE5A; }}

/* Etichette colorate */
.etichetta {{ display: inline-block; padding: 0.15rem 0.7rem; border-radius: 999px; font-size: 0.85rem;
  font-weight: 700; letter-spacing: 0.3px; margin-right: 0.35rem; border: 1px solid transparent; }}
.e-confermata {{ background: #E9E1D6; color: {MARRONE}; border-color: {MARRONE_MEDIO}; }}
.e-attesa {{ background: #FBEFD0; color: #6B4E0E; border-color: {COLORE_ATTESA}; }}
.e-rifiutata {{ background: #EEE; color: #555; border-color: #BBB; }}
.e-origine {{ background: #F0EDE7; color: {MARRONE_MEDIO}; border-color: {PIETRA}; }}
.riga-info {{ font-size: 1.05rem; line-height: 1.7; margin: 0.15rem 0; }}
.riga-info a {{ color: {MARRONE_MEDIO}; font-weight: 600; }}
.nome-ospite {{ font-family: "Playfair Display", Georgia, serif; font-size: 1.7rem; font-weight: 700;
  color: {MARRONE}; margin: 0.35rem 0 0.2rem 0; line-height: 1.2; }}
.sopratitolo {{ text-transform: uppercase; letter-spacing: 2.5px; font-size: 0.8rem; color: {OLIVA};
  font-weight: 700; }}
.numero-grande {{ font-family: "Playfair Display", Georgia, serif; font-size: 2.6rem; font-weight: 700;
  color: {MARRONE}; line-height: 1.1; }}

/* Scelte a pulsante (pillole e pulsanti affiancati) più grandi */
[data-testid="stButtonGroup"] button {{ min-height: 2.9rem; padding: 0.3rem 1.05rem; }}
[data-testid="stButtonGroup"] button p, [data-testid="stButtonGroup"] button span {{ font-size: 1.02rem;
  font-weight: 600; }}
[data-testid="stButtonGroup"] button[data-selected="true"],
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[aria-pressed="true"] {{
  background: {MARRONE_MEDIO} !important; border-color: {MARRONE_MEDIO} !important; color: #fff !important; }}
[data-testid="stButtonGroup"] button[data-selected="true"] *, [data-testid="stButtonGroup"] button[aria-checked="true"] *,
[data-testid="stButtonGroup"] button[aria-pressed="true"] * {{ color: #fff !important; }}

/* Elenchi brevi (pagina Oggi) */
.mini-elenco {{ margin-top: 0.55rem; font-size: 1rem; line-height: 1.65; }}
.mini-elenco .vuoto {{ color: {OLIVA}; }}
.numero-grande small {{ font-size: 1.15rem; font-weight: 600; color: {OLIVA}; }}
.elenco-giorni {{ background: #FFFDF8; border: 1px solid {PIETRA}; border-radius: 0.9rem; overflow: hidden; }}
.riga-elenco {{ display: flex; gap: 0.4rem 1.2rem; padding: 0.75rem 1.1rem; border-bottom: 1px solid #ECE6DA;
  font-size: 1.05rem; align-items: baseline; flex-wrap: wrap; }}
.riga-elenco:last-child {{ border-bottom: none; }}
.riga-elenco .quando {{ min-width: 7.5rem; font-weight: 700; color: {MARRONE_MEDIO}; }}
.riga-elenco .dettaglio {{ color: {OLIVA}; }}
.nota {{ background: #F8F4EC; border-left: 3px solid {OLIVA}; padding: 0.3rem 0.7rem; border-radius: 0.3rem;
  margin-top: 0.4rem; }}
.titolo-mese {{ font-family: "Playfair Display", Georgia, serif; font-size: 2rem; font-weight: 700;
  text-align: center; color: {MARRONE}; line-height: 1.2; }}
.centrato {{ text-align: center; }}

/* Calendario del mese: una riga per alloggio, le prenotazioni come barre con il nome */
.calendario {{ overflow-x: auto; border: 1px solid {PIETRA}; border-radius: 0.9rem; background: #FFFDF8; }}
.calendario table {{ border-collapse: collapse; table-layout: fixed; width: 100%; min-width: 60rem;
  font-size: 0.9rem; margin: 0; }}
.calendario col.c-nome {{ width: 9.5rem; }}
.calendario th, .calendario td {{ border: 1px solid #E6E0D5; text-align: center; padding: 0; height: 2.6rem; }}
.calendario th {{ background: {CREMA}; color: {MARRONE}; font-weight: 500; line-height: 1.15; padding: 0.3rem 0;
  font-size: 0.8rem; }}
.calendario th b {{ font-size: 0.95rem; }}
.calendario th.nome, .calendario td.nome {{ text-align: left; padding: 0 0.7rem; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; position: sticky; left: 0; background: #FFFDF8; z-index: 1;
  font-weight: 700; }}
.calendario th.nome {{ background: {CREMA}; }}
.calendario .weekend {{ background: #F3EEE4; }}
.calendario th.oggi {{ background: {ROSSO}; color: #fff; }}
.calendario td.oggi {{ box-shadow: inset 2px 0 0 {ROSSO}, inset -2px 0 0 {ROSSO}; }}
.calendario td.conf, .calendario td.att {{ text-align: left; padding: 0 0.45rem; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; font-weight: 700; font-size: 0.88rem; }}
.calendario td.conf {{ background: {COLORE_CONFERMATA}; color: #fff; }}
.calendario td.att {{ background: repeating-linear-gradient(45deg, {COLORE_ATTESA}, {COLORE_ATTESA} 6px,
  #F3DFA6 6px, #F3DFA6 12px); color: {MARRONE}; }}
.legenda {{ margin: 0.6rem 0 0.2rem 0; font-size: 1rem; }}
.legenda span {{ display: inline-block; width: 1.3rem; height: 1.3rem; border-radius: 0.25rem;
  vertical-align: middle; margin: 0 0.4rem 0 1.2rem; border: 1px solid {PIETRA}; }}
.legenda span:first-child {{ margin-left: 0; }}
.legenda .l-conf {{ background: {COLORE_CONFERMATA}; }}
.legenda .l-att {{ background: repeating-linear-gradient(45deg, {COLORE_ATTESA}, {COLORE_ATTESA} 4px,
  #F3DFA6 4px, #F3DFA6 8px); }}
.legenda .l-libero {{ background: #FFFDF8; }}
</style>
"""


def applica() -> None:
    st.html(CSS)


def data_lunga(d: dt.date, anno: bool = True) -> str:
    """Es. "venerdì 12 marzo 2027"."""
    return f"{GIORNI[d.weekday()]} {d.day} {MESI[d.month - 1]}" + (f" {d.year}" if anno else "")


def data_breve(d: dt.date) -> str:
    """Es. "ven 12 mar"."""
    return f"{GIORNI_BREVI[d.weekday()]} {d.day} {MESI[d.month - 1][:3]}"


def notti(n: int) -> str:
    return f"{n} nott{'e' if n == 1 else 'i'}"


def etichetta(testo: str, tipo: str) -> str:
    return f'<span class="etichetta e-{tipo}">{html.escape(testo)}</span>'


def sopratitolo(testo: str) -> None:
    st.markdown(f'<div class="sopratitolo">{html.escape(testo)}</div>', unsafe_allow_html=True)


def saluto(ora: int) -> str:
    return "Buongiorno" if ora < 13 else "Buon pomeriggio" if ora < 18 else "Buonasera"


def logo_html(altezza: int = 96) -> str:
    """Il logo come immagine incorporata (per centrarlo dove serve, es. pagina di accesso)."""
    dati = base64.b64encode(LOGO.read_bytes()).decode()
    return f'<img src="data:image/png;base64,{dati}" alt="Alpes d&#39;OC" style="height:{altezza}px">'
