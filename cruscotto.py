"""
Cruscotto di gestione – Alpes d'OC
==================================

Unico punto di comando per le prenotazioni dell'agriturismo, pensato per essere semplice e chiaro
(testo grande, pochi passaggi, conferma prima di ogni azione che libera delle date).
Menu in alto:

  Oggi               – chi arriva, chi parte, richieste da decidere, stato della sincronizzazione;
  Richieste          – conferma o rifiuta le richieste dal sito, da agriturismo.it e da YesAlps;
  Calendario         – il mese di tutti gli alloggi, da sfogliare e stampare;
  Nuova prenotazione – inserimento guidato in quattro passi;
  Prenotazioni       – elenco con ricerca e annullamento;
  Contrassegni       – registri alcol, bottiglie e contrassegni (vista_contrassegni.py).

Ogni elenco si scarica in Excel o PDF o si invia su WhatsApp (esporta.py). L'aspetto (stile.py e
.streamlit/config.toml) riprende colori, logo e caratteri del sito www.alpesdoc.com.

Avvio in locale:      streamlit run cruscotto.py
Prova senza Google:   CRUSCOTTO_DEMO=1 streamlit run cruscotto.py
"""
from __future__ import annotations

import calendar
import dataclasses
import datetime as dt
import hmac
import html
import importlib
import os
import sys
import re
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st

# Streamlit Cloud, dopo un aggiornamento da GitHub, rilancia questo file ma può tenere in memoria la versione
# vecchia degli altri file del progetto (4/12/2026: "module 'stile' has no attribute 'periodo'" e CSS vecchio).
# Per questo, prima di usarli, ricarico ogni modulo del progetto il cui file è cambiato da quando l'ho visto
# l'ultima volta (la prima volta lo ricarico comunque: non so se quello in memoria è aggiornato).
MODULI_PROGETTO = ("tema", "stile", "esporta", "sync_calendari", "prenotazioni", "contrassegni", "vista_contrassegni",
                   "notifiche", "accesso")


def ricarica_moduli_cambiati() -> None:
    for nome in MODULI_PROGETTO:            # in quest'ordine: ognuno dopo i moduli che importa
        modulo = sys.modules.get(nome)
        if modulo is None or not getattr(modulo, "__file__", None):
            continue
        try:
            firma = os.path.getmtime(modulo.__file__)
        except OSError:
            continue
        if getattr(modulo, "_firma_file", None) != firma:
            modulo = importlib.reload(modulo)
            modulo._firma_file = firma


ricarica_moduli_cambiati()

import accesso
import esporta
import prenotazioni as pr
import stile
from sync_calendari import (STATO_CONFERMATA, STATO_IN_ATTESA, STATO_RIFIUTATA, ORIGINE_AGRI, ORIGINE_GOOGLE,
                            ORIGINE_YESALPS, CalendarioGoogle, carica_config)

st.set_page_config(page_title="Alpes d'OC – Gestione", page_icon=str(stile.FAVICON), layout="wide")
stile.applica()

DEMO = os.environ.get("CRUSCOTTO_DEMO") == "1"
UN_GIORNO = dt.timedelta(days=1)

# Su Streamlit Community Cloud i segreti stanno in st.secrets: li rendo disponibili come variabili d'ambiente.
try:
    for chiave in ("SYNC_CONFIG", "GOOGLE_SERVICE_ACCOUNT_JSON", "CRUSCOTTO_PASSWORD", "GITHUB_TOKEN_SYNC"):
        if chiave in st.secrets and not os.environ.get(chiave):
            os.environ[chiave] = str(st.secrets[chiave])
except Exception:  # noqa: BLE001  (nessun file di segreti: va bene in locale)
    pass


# --------------------------------------------------------------------------- #
# Accesso
# --------------------------------------------------------------------------- #
def questo_dispositivo() -> str:
    """Come chiamare il dispositivo dell'app: "questo computer" se l'app l'ha detto (?pc=1), se no "questo telefono"."""
    return "questo computer" if st.session_state.get("da_computer") else "questo telefono"


def senza_password() -> bool:
    """Prova (salvo CRUSCOTTO_DEMO_PASSWORD=1, per provare l'accesso) o avvio dall'icona sul desktop."""
    return ((DEMO and os.environ.get("CRUSCOTTO_DEMO_PASSWORD") != "1")
            or os.environ.get("CRUSCOTTO_SOLO_QUESTO_PC") == "1")


def controlla_password() -> None:
    # Aperto dall'app installabile (docs/app): lo ricordo per tutta la sessione, i parametri poi spariscono.
    if st.query_params.get("app") == "1":
        st.session_state["da_app"] = True
        del st.query_params["app"]
    if st.query_params.get("pc") == "1":           # l'app è aperta sul computer, non sul telefono
        st.session_state["da_computer"] = True
        del st.query_params["pc"]
    gettone = st.query_params.get("ricordami")
    if gettone:
        del st.query_params["ricordami"]
    # Senza password: prova, oppure avvio dall'icona sul desktop (raggiungibile solo da questo computer).
    if senza_password() or st.session_state.get("entrato"):
        return
    attesa = os.environ.get("CRUSCOTTO_PASSWORD", "")
    if st.session_state.pop("dimentica", False):
        with st.container(key="gettone"):
            st.html(accesso.script_dimentica(), unsafe_allow_javascript=True)
    if gettone and st.session_state.get("da_app") and accesso.gettone_valido(gettone, attesa):
        st.session_state["entrato"] = True
        st.session_state["ricordami"] = True          # rinnovo il gettone (scadenza spostata in avanti)
        return
    _, centro, _ = st.columns([1, 1.3, 1])
    with centro:
        st.markdown(f'<div class="centrato">{stile.logo_html(120)}</div>', unsafe_allow_html=True)
        st.markdown('<h1 class="centrato">Alpes d\'OC</h1>'
                    '<p class="centrato">Cruscotto di gestione</p>', unsafe_allow_html=True)
        if not attesa:
            st.error("Password del cruscotto non impostata (CRUSCOTTO_PASSWORD).")
            st.stop()
        with st.form("accesso"):
            scritta = st.text_input("Scrivi la password", type="password")
            ricorda = (st.checkbox(f"Ricordami su {questo_dispositivo()}", value=True)
                       if st.session_state.get("da_app") else False)
            if st.form_submit_button("Entra", type="primary", width="stretch"):
                if hmac.compare_digest(scritta.encode(), attesa.encode()):
                    st.session_state["entrato"] = True
                    st.session_state["ricordami"] = ricorda
                    st.rerun()
                st.error("Password sbagliata. Riprova.")
    st.stop()


# --------------------------------------------------------------------------- #
# Collegamento a Google (o ai dati di prova)
# --------------------------------------------------------------------------- #
CONFIG_DEMO = {
    "generale": {"fuso_orario": "Europe/Rome", "blocca_richieste": True, "calendario_archivio": "demo-archivio"},
    "yesalps": {"calendario_richieste": "demo-richieste"},
    "alloggi": [{"nome": n, "google_calendar_id": f"demo-{i}", "yesalps": True}
                for i, n in enumerate(["Appartamento Regina delle Alpi", "Appartamento Annalisa",
                                       "Appartamento Isotta", "Appartamento Isabella", "Appartamento Panorama",
                                       "Camera Anemone", "Camera Rododendro", "Camera Bucaneve"])],
}


class GoogleDemo:
    """Calendario finto in memoria, per provare il cruscotto senza toccare Google."""

    def __init__(self):
        oggi = dt.date.today()
        d = lambda n: (oggi + dt.timedelta(days=n)).isoformat()  # noqa: E731
        self.eventi: dict[str, dict] = {}
        self.n = 0
        self._ev("demo-3", d(29), d(33), "[RICHIESTA] Appartamento Isabella - Mario Rossi", "tentative",
                 "Richiesta di Prenotazione\nOSPITE\nNome: Mario Rossi\nEmail: mario.rossi@example.com\n"
                 "Telefono: +39 333 1234567\nDETTAGLI\nOspiti: 3\nPrezzo: €560.00\n\nNote: Cagnolino",
                 creatore="booking-calendar-bot@alpesdoc-sito.iam.gserviceaccount.com")
        self._ev("demo-5", d(5), d(8), "[DA CONFERMARE] agriturismo.it – Prenotazione Bianchi", "tentative",
                 "Importata automaticamente da agriturismo.it.", privato={"sync_source": ORIGINE_AGRI,
                                                                          "sync_stato": STATO_IN_ATTESA, "sync_uid": "a1"})
        self._ev("demo-2", d(12), d(16), "[DA CONFERMARE] YesAlps – Appartamento Isotta - Lisa Müller", "tentative",
                 "Richiesta di prenotazione da YesAlps\nOSPITE\nNome: Lisa Müller\nEmail: lisa@example.com\n"
                 "DETTAGLI\nOspiti: 4", privato={"sync_source": ORIGINE_YESALPS, "sync_stato": STATO_IN_ATTESA,
                                                  "sync_uid": "Y1", "sync_res": "Y1"})
        self._ev("demo-2", d(14), d(18), "Famiglia Ferrero", "confirmed", "Nome: Famiglia Ferrero\nOspiti: 4")
        self._ev("demo-0", d(1), d(6), "[CONFERMATA] Appartamento Regina delle Alpi - Giulia Conti", "confirmed",
                 "Nome: Giulia Conti\nEmail: giulia@example.com\nTelefono: 347 555 1234\nOspiti: 2")
        self._ev("demo-4", d(0), d(3), "[CONFERMATA] Appartamento Panorama - Luca Neri", "confirmed",
                 "Nome: Luca Neri\nTelefono: 340 111 2222\nOspiti: 4\nPrezzo: 390 €")
        self._ev("demo-1", d(-3), d(0), "Anna Colombo", "confirmed", "Nome: Anna Colombo\nOspiti: 2")
        self._ev("demo-1", d(-40), d(-35), "Marco Villa", "confirmed", "Nome: Marco Villa\nOspiti: 3")
        self._ev("demo-6", d(3), d(5), "Paolo Gallo", "confirmed", "Nome: Paolo Gallo")
        self._ev("demo-7", d(20), d(27), "[CONFERMATA] Camera Bucaneve - Sara Ricci", "confirmed",
                 "Nome: Sara Ricci\nOspiti: 2")
        self._ev("demo-richieste", d(21), d(24), "[DA ASSEGNARE] YesAlps - Famiglia Weber", "tentative",
                 "Richiesta di disponibilità da YesAlps (alloggio non indicato)\nRiferimento YesAlps: 6518772\n"
                 "OSPITE\nNome: Famiglia Weber\nEmail: weber@example.com\nDETTAGLI\nOspiti: 16\n\n"
                 "Note: Due famiglie con un cane", privato={"sync_source": ORIGINE_YESALPS, "sync_stato": STATO_IN_ATTESA,
                                                            "sync_uid": "6518772", "sync_res": "6518772"})

    def _ev(self, cal, inizio, fine, titolo, stato, descrizione="", privato=None, creatore="morinesio@example.com"):
        self.n += 1
        e = {"id": f"e{self.n}", "cal": cal, "summary": titolo, "status": stato, "description": descrizione,
             "start": {"date": inizio}, "end": {"date": fine}, "creator": {"email": creatore}}
        if privato:
            e["extendedProperties"] = {"private": privato}
        self.eventi[e["id"]] = e

    def elenca(self, cal, da, a):
        return [e for e in self.eventi.values() if e["cal"] == cal
                and e["start"]["date"] < a.isoformat() and e["end"]["date"] > da.isoformat()]

    def crea(self, cal, corpo):
        self.n += 1
        e = dict(corpo, id=f"e{self.n}", cal=cal)
        self.eventi[e["id"]] = e
        return e

    def aggiorna(self, cal, eid, corpo):
        self.eventi[eid].update(corpo)
        return self.eventi[eid]

    def elimina(self, cal, eid):
        self.eventi.pop(eid, None)

    def cerca(self, cal, chiave, valore):
        return [e for e in self.eventi.values() if e.get("extendedProperties", {}).get("private", {}).get(chiave) == valore]


@st.cache_resource
def collegamento():
    if DEMO:
        return CONFIG_DEMO, GoogleDemo()
    config = carica_config(Path(os.environ.get("CRUSCOTTO_CONFIG", "config.toml")))
    return config, CalendarioGoogle(config.get("generale", {}).get("credenziali_google"))


def avvia_sincronizzazione(config: dict) -> str:
    """Lancia subito la sincronizzazione su GitHub Actions (facoltativo: serve un token)."""
    repo = config.get("cruscotto", {}).get("github_repo", "")
    token = os.environ.get("GITHUB_TOKEN_SYNC", "")
    if DEMO:
        return "Modalità prova: nessuna sincronizzazione reale."
    if not (repo and token):
        return "Il sito e i portali si aggiornano da soli entro pochi minuti."
    try:
        r = requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/sync.yml/dispatches",
                          headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                          json={"ref": config.get("cruscotto", {}).get("branch", "main")}, timeout=15)
        r.raise_for_status()
        return "Il sito e i portali si stanno aggiornando: ci vuole qualche minuto."
    except requests.RequestException:
        return "Il sito e i portali si aggiorneranno da soli al prossimo giro automatico."


@st.cache_data(ttl=300, show_spinner=False)
def ultima_sincronizzazione(repo: str) -> dict | None:
    """Ultima esecuzione del workflow su GitHub (repository pubblico: basta l'API senza token)."""
    if DEMO or not repo:
        return None
    token = os.environ.get("GITHUB_TOKEN_SYNC", "")
    try:
        r = requests.get(f"https://api.github.com/repos/{repo}/actions/workflows/sync.yml/runs",
                         params={"per_page": 5}, timeout=10,
                         headers={"Accept": "application/vnd.github+json",
                                  **({"Authorization": f"Bearer {token}"} if token else {})})
        r.raise_for_status()
        finite = [x for x in r.json().get("workflow_runs", []) if x.get("status") == "completed"]
    except (requests.RequestException, ValueError):
        return None
    if not finite:
        return None
    x = finite[0]
    return {"esito": x.get("conclusion"), "url": x.get("html_url", ""),
            "quando": dt.datetime.fromisoformat(x["updated_at"].replace("Z", "+00:00"))}


# --------------------------------------------------------------------------- #
# Dati della pagina
# --------------------------------------------------------------------------- #
@st.cache_data(ttl=120, show_spinner="Leggo i calendari…")
def leggi_calendari(_google, _config: dict, oggi: dt.date, fuso: str) -> tuple[list, list, list]:
    """(prenotazioni, richieste YesAlps da assegnare, problemi). Prenotazioni da un anno fa in avanti."""
    tz = ZoneInfo(fuso)
    mesi = int(_config.get("generale", {}).get("mesi_avanti", 18))
    da, a = oggi - dt.timedelta(days=366), oggi + dt.timedelta(days=31 * mesi)
    voci, errori = pr.elenca(_google, _config, da, a, tz)
    problemi = [("errore", e) for e in errori]
    try:   # rifiutate e annullate: stanno nel calendario d'archivio, servono solo all'elenco
        voci += pr.archiviate(_google, _config, da, a, tz)
    except Exception as errore:  # noqa: BLE001
        problemi.append(("avviso", f"Archivio delle prenotazioni rifiutate non leggibile ({errore})"))
    try:
        richieste = [r for r in pr.richieste_da_assegnare(_google, _config, oggi - UN_GIORNO, a, tz) if r.fine > oggi]
    except Exception as errore:  # noqa: BLE001
        richieste = []
        problemi.append(("errore", f"Richieste YesAlps non leggibili ({errore})"))
    voci.sort(key=lambda v: (v.inizio, v.alloggio))
    return voci, richieste, problemi


@dataclass
class Contesto:
    config: dict = field(default_factory=dict)
    google: object = None
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("Europe/Rome"))
    oggi: dt.date = field(default_factory=dt.date.today)
    voci: list = field(default_factory=list)
    richieste: list = field(default_factory=list)
    problemi: list = field(default_factory=list)
    errore: str = ""

    @property
    def alloggi(self) -> list[dict]:
        return self.config.get("alloggi", [])

    @property
    def attive(self) -> list[pr.Voce]:
        """Confermate e in attesa (quelle che occupano le date)."""
        return [v for v in self.voci if v.stato != STATO_RIFIUTATA]

    @property
    def in_attesa(self) -> list[pr.Voce]:
        return [v for v in self.voci if v.stato == STATO_IN_ATTESA and v.fine > self.oggi]

    @property
    def da_decidere(self) -> int:
        return len(self.in_attesa) + len(self.richieste)


CTX = Contesto()
PAGINE: dict[str, st.Page] = {}


def prepara() -> Contesto:
    try:
        config, google = collegamento()
    except Exception as errore:  # noqa: BLE001
        return Contesto(errore=f"Non riesco a collegarmi a Google Calendar ({errore}).")
    fuso = config.get("generale", {}).get("fuso_orario", "Europe/Rome")
    tz = ZoneInfo(fuso)
    oggi = dt.datetime.now(tz).date()
    try:
        voci, richieste, problemi = leggi_calendari(google, config, oggi, fuso)
    except Exception as errore:  # noqa: BLE001
        return Contesto(config, google, tz, oggi, errore=f"Non riesco a leggere i calendari ({errore}).")
    return Contesto(config, google, tz, oggi, voci, richieste, problemi)


def dati_pronti() -> bool:
    """Mostra gli eventuali problemi di lettura; False se non ci sono dati da mostrare."""
    if CTX.errore:
        st.error(CTX.errore + " Riprova tra qualche minuto.")
        return False
    for livello, testo in CTX.problemi:
        (st.error if livello == "errore" else st.warning)(testo)
    return True


# --------------------------------------------------------------------------- #
# Testi e pezzi comuni
# --------------------------------------------------------------------------- #
PROVENIENZA = {"sito": "Sito web", ORIGINE_AGRI: "agriturismo.it", ORIGINE_YESALPS: "YesAlps",
               pr.ORIGINE_CRUSCOTTO: "Inserita da te", ORIGINE_GOOGLE: "Google Calendar"}
TIPO_STATO = {STATO_CONFERMATA: "confermata", STATO_IN_ATTESA: "attesa", STATO_RIFIUTATA: "rifiutata"}
COLONNE = ["Alloggio", "Ospite", "Arrivo", "Partenza", "Notti", "Ospiti", "Stato", "Provenienza", "Telefono",
           "Email", "Prezzo", "Note"]


def e(testo) -> str:
    return html.escape(str(testo or ""))


def nome_breve(alloggio: str) -> str:
    for prefisso in ("Appartamento ", "Camera "):
        if alloggio.startswith(prefisso):
            return alloggio[len(prefisso):]
    return alloggio


def stato_leggibile(v: pr.Voce) -> str:
    if v.stato == STATO_RIFIUTATA:
        return "Annullata" if v.evento.get("summary", "").upper().startswith("[ANNULLATA]") else "Rifiutata"
    return "Confermata" if v.stato == STATO_CONFERMATA else "Da confermare"


def provenienza(v: pr.Voce) -> str:
    return PROVENIENZA.get(v.origine, v.origine_leggibile)


def riassunto(v: pr.Voce) -> str:
    """Es. "Mario Rossi – Isabella, ven 5 dic → lun 8 dic (3 notti)"."""
    return (f"{v.ospite or v.titolo} – {nome_breve(v.alloggio)}, {stile.data_breve(v.inizio)} → "
            f"{stile.data_breve(v.fine)} ({stile.notti(v.notti)})")


def ospiti_testo(v: pr.Voce) -> str:
    n = v.ospiti.strip()
    return f"{n} ospit{'e' if n == '1' else 'i'}" if n.isdigit() else n


DA_DOVE = {"sito": "dal sito alpesdoc.com", ORIGINE_AGRI: "da agriturismo.it", ORIGINE_YESALPS: "da YesAlps",
           pr.ORIGINE_CRUSCOTTO: "inserita da te", ORIGINE_GOOGLE: "da Google Calendar"}


def scheda_html(v: pr.Voce, etichette: str = "", con_alloggio: bool = True) -> str:
    """Scheda di una prenotazione: chi e dove (stato a destra), quando, poi ospiti, contatti e note."""
    etichette = etichette or stile.etichetta(stato_leggibile(v), TIPO_STATO.get(v.stato, "origine"))
    dove = e(v.alloggio) if con_alloggio else "Alloggio da scegliere"
    anno = v.inizio.year != CTX.oggi.year or v.fine.year != CTX.oggi.year
    dettagli = [e(ospiti_testo(v)) if v.ospiti else "", e(DA_DOVE.get(v.origine, f"da {provenienza(v)}")),
                e(v.prezzo) if v.prezzo else ""]
    contatti = []
    if v.telefono:
        contatti.append(f'<a href="tel:{e(re.sub(r"[^0-9+]", "", v.telefono))}">{stile.icona("call")}'
                        f'{e(v.telefono)}</a>')
    if v.email:
        contatti.append(f'<a href="mailto:{e(v.email)}">{stile.icona("mail")}{e(v.email)}</a>')
    righe = [f'<div class="sc-testa"><div><div class="nome-ospite">{e(v.ospite or v.titolo)}</div>'
             f'<div class="sc-alloggio">{dove}</div></div><div class="sc-stato">{etichette}</div></div>',
             f'<div class="sc-quando">{stile.periodo(v.inizio, v.fine, anno)} · {stile.notti(v.notti)}</div>',
             f'<div class="sc-dettaglio">{" · ".join(x for x in dettagli if x)}</div>']
    if contatti:
        righe.append(f'<div class="sc-contatti">{"".join(contatti)}</div>')
    if v.note:
        righe.append(f'<div class="nota">{e(v.note).replace(chr(10), "<br>")}</div>')
    return "".join(righe)


def tabella_prenotazioni(voci: list[pr.Voce], colonne: list[str] | None = None) -> pd.DataFrame:
    righe = [{"Alloggio": v.alloggio, "Ospite": v.ospite or v.titolo, "Arrivo": f"{v.inizio:%d/%m/%Y}",
              "Partenza": f"{v.fine:%d/%m/%Y}", "Notti": v.notti, "Ospiti": v.ospiti, "Stato": stato_leggibile(v),
              "Provenienza": provenienza(v), "Telefono": v.telefono, "Email": v.email, "Prezzo": v.prezzo,
              "Note": v.note} for v in voci]
    return pd.DataFrame(righe, columns=COLONNE)[colonne or COLONNE]


def occupato(alloggio: str, inizio: dt.date, fine: dt.date) -> list[pr.Voce]:
    return [v for v in CTX.attive if v.alloggio == alloggio and v.inizio < fine and inizio < v.fine]


# --------------------------------------------------------------------------- #
# Dopo ogni azione: riquadro verde con "avvisa l'ospite" e promemoria del portale
# --------------------------------------------------------------------------- #
def fatto(testo: str, voce: pr.Voce | None = None, confermata: bool | None = None) -> None:
    st.session_state["avviso"] = {"testo": testo, "sync": avvia_sincronizzazione(CTX.config),
                                  "voce": voce, "confermata": confermata}
    leggi_calendari.clear()
    st.rerun()


def prova(azione, *argomenti, **opzioni):
    """Esegue un'azione su Google; se non riesce lo dice con parole semplici. None = non riuscita."""
    try:
        return azione(*argomenti, **opzioni) or True
    except Exception as errore:  # noqa: BLE001
        st.error(f"Non sono riuscito a salvare la modifica ({errore}). Controlla la connessione e riprova.")
        return None


def mostra_avviso() -> None:
    avviso = st.session_state.pop("avviso", None)
    if not avviso:
        return
    voce, confermata = avviso.get("voce"), avviso.get("confermata")
    with st.container(key="fatto"):
        st.markdown(f"#### :material/check_circle: {avviso['testo']}")
        st.markdown(avviso["sync"])
        if voce is not None and confermata is not None:
            whatsapp, email = pr.link_whatsapp(voce, confermata), pr.link_email(voce, confermata)
            if whatsapp or email:
                st.markdown("**Vuoi avvisare l'ospite?** Il messaggio è già scritto: controllalo e invialo.")
                colonne = iter(st.columns(3))
                if whatsapp:
                    next(colonne).link_button("Scrivi su WhatsApp", whatsapp, icon=":material/chat:", width="stretch")
                if email:
                    next(colonne).link_button("Scrivi un'email", email, icon=":material/mail:", width="stretch")
        link = CTX.config.get("cruscotto", {})
        origine = voce.origine if voce is not None else ""
        if origine == ORIGINE_AGRI:
            st.info("Rispondi all'ospite anche su **agriturismo.it**: il portale non accetta conferme da "
                    "programmi esterni." + (f" [Apri agriturismo.it]({link['link_agriturismo_it']})"
                                           if link.get("link_agriturismo_it") else ""))
        elif origine == ORIGINE_YESALPS:
            st.info("Rispondi all'ospite anche su **YesAlps**." +
                    (f" [Apri YesAlps]({link['link_yesalps']})" if link.get("link_yesalps") else ""))


def notifiche_iniziali() -> None:
    """All'apertura: un avviso a comparsa per le novità da gestire (una volta sola)."""
    if st.session_state.get("notifiche_mostrate") or CTX.errore:
        return
    st.session_state["notifiche_mostrate"] = True
    if n := len(CTX.richieste):
        st.toast(f"{n} richiest{'a' if n == 1 else 'e'} YesAlps da assegnare a un alloggio", icon=":material/inbox:")
    if n := len(CTX.in_attesa):
        st.toast(f"{n} prenotazion{'e' if n == 1 else 'i'} da confermare", icon=":material/notifications:")


def stato_sincronizzazione() -> None:
    if DEMO:
        st.caption("Modalità prova: dati di esempio, Google Calendar non viene toccato.")
        return
    sync = ultima_sincronizzazione(CTX.config.get("cruscotto", {}).get("github_repo", ""))
    if not sync:
        return
    ora = sync["quando"].astimezone(CTX.tz)
    quando = f"{'oggi' if ora.date() == CTX.oggi else f'il {ora:%d/%m}'} alle {ora:%H:%M}"
    if sync["esito"] != "success":
        st.error(f"L'ultimo aggiornamento del sito e dei portali ({quando}) non è riuscito. "
                 f"[Vedi i dettagli]({sync['url']})")
    elif dt.datetime.now(dt.timezone.utc) - sync["quando"] > dt.timedelta(hours=3):
        st.warning(f"Il sito e i portali non si aggiornano da {quando}: da più di 3 ore.")
    else:
        st.caption(f":material/check: Sito e portali aggiornati {quando}.")


# --------------------------------------------------------------------------- #
# Schede delle prenotazioni e finestre di conferma
# --------------------------------------------------------------------------- #
def scheda(v: pr.Voce, azioni: str, sezione: str) -> None:
    """Una prenotazione in un riquadro. azioni: "decidi" (conferma/rifiuta), "annulla" o ""."""
    chiave = f"{sezione}-{v.evento['id']}"
    with st.container(key=f"card-{chiave}"):
        st.markdown(scheda_html(v), unsafe_allow_html=True)
        if v.conflitto and v.stato != STATO_RIFIUTATA:
            st.warning("Attenzione: queste date si sovrappongono a un'altra prenotazione dello stesso alloggio.")
        if azioni == "decidi":
            with st.container(horizontal=True, wrap=False, key=f"azioni-{chiave}"):
                if st.button("Conferma", key=f"conferma-{chiave}", icon=":material/check:", type="primary",
                             width="stretch"):
                    if prova(pr.conferma, CTX.google, v):
                        fatto(f"Prenotazione confermata: {riassunto(v)}.", v, True)
                if st.button("Rifiuta", key=f"cancella-{chiave}", icon=":material/close:", width="stretch"):
                    dialogo_rifiuta(v)
        elif azioni == "annulla":
            if st.button("Annulla la prenotazione", key=f"cancella-an-{chiave}", icon=":material/event_busy:",
                         width="stretch"):
                dialogo_annulla(v)


def riepilogo_dialogo(v: pr.Voce, dove: str = "") -> None:
    st.markdown(f'<div class="nome-ospite">{e(v.ospite or v.titolo)}</div>'
                f'<div class="sc-alloggio">{e(dove or v.alloggio)}</div>'
                f'<div class="sc-quando">{stile.periodo(v.inizio, v.fine, v.inizio.year != CTX.oggi.year)}'
                f' · {stile.notti(v.notti)}</div>', unsafe_allow_html=True)


def pulsanti_dialogo(si: str, no: str) -> bool:
    """Pulsante rosso per l'azione definitiva e uno neutro per tornare indietro. True = confermato."""
    with st.container(horizontal=True, wrap=False, key="scelta-dialogo"):
        conferma = st.button(si, key="definitivo", width="stretch")
        if st.button(no, key="indietro", width="stretch"):
            st.rerun()
    return conferma


@st.dialog("Rifiutare la richiesta?")
def dialogo_rifiuta(v: pr.Voce) -> None:
    riepilogo_dialogo(v)
    st.markdown("Le date torneranno **libere** sul sito e sui portali.")
    if pulsanti_dialogo("Sì, rifiuta", "No, indietro"):
        if prova(pr.rifiuta, CTX.google, v, archivio=pr.calendario_archivio(CTX.config)):
            fatto(f"Richiesta rifiutata: {riassunto(v)}. Le date sono di nuovo libere.", v, False)


@st.dialog("Annullare la prenotazione?")
def dialogo_annulla(v: pr.Voce) -> None:
    riepilogo_dialogo(v)
    st.markdown("La prenotazione verrà annullata e le date torneranno **libere** sul sito e sui portali.")
    if pulsanti_dialogo("Sì, annulla", "No, tienila"):
        if prova(pr.rifiuta, CTX.google, v, annullata=True, archivio=pr.calendario_archivio(CTX.config)):
            fatto(f"Prenotazione annullata: {riassunto(v)}. Le date sono di nuovo libere.", v)


@st.dialog("Scartare la richiesta?")
def dialogo_scarta(r: pr.Voce) -> None:
    riepilogo_dialogo(r, "Richiesta YesAlps senza alloggio")
    st.markdown("La richiesta esce dall'elenco e non blocca nessuna data.")
    if pulsanti_dialogo("Sì, scarta", "No, indietro"):
        if prova(pr.scarta, CTX.google, r):
            per_messaggio = dataclasses.replace(r, alloggio="Alpes d'OC", origine=ORIGINE_YESALPS)
            fatto(f"Richiesta scartata: {r.ospite}, {stile.data_breve(r.inizio)} → {stile.data_breve(r.fine)}.",
                  per_messaggio, False)


def scheda_da_assegnare(r: pr.Voce) -> None:
    """Richiesta YesAlps senza alloggio: si sceglie in una finestra quali alloggi bloccare."""
    k = r.evento["id"]
    with st.container(key=f"card-yes-{k}"):
        st.markdown(scheda_html(r, stile.etichetta("Da assegnare", "attesa"), con_alloggio=False),
                    unsafe_allow_html=True)
        with st.container(horizontal=True, wrap=False, key=f"azioni-yes-{k}"):
            if st.button("Scegli l'alloggio", key=f"scegli-{k}", icon=":material/bed:", type="primary",
                         width="stretch"):
                dialogo_assegna(r)
            if st.button("Scarta", key=f"cancella-scarta-{k}", icon=":material/delete:", width="stretch"):
                dialogo_scarta(r)


@st.dialog("Quali alloggi blocchi?")
def dialogo_assegna(r: pr.Voce) -> None:
    k = r.evento["id"]
    riepilogo_dialogo(r, "Richiesta YesAlps senza alloggio")
    nomi = [a["nome"] for a in CTX.alloggi]
    occupati = {n: occupato(n, r.inizio, r.fine) for n in nomi}
    scelti = st.pills("Alloggi", nomi, selection_mode="multi", key=f"all-{k}", label_visibility="collapsed",
                      format_func=lambda n: (OCCUPATO if occupati[n] else LIBERO) + nome_breve(n))
    st.caption(LEGENDA_LIBERO)
    presi = [n for n in scelti if occupati[n]]
    forza = False
    if presi:
        st.warning("Già occupati in queste date: " + "; ".join(
            f"{nome_breve(n)} ({', '.join(o.ospite for o in occupati[n])})" for n in presi))
        forza = st.checkbox("Blocca lo stesso", key=f"forza-{k}")
    stato = st.segmented_control("Come la segno?", ["Da confermare", "Confermata"], default="Da confermare",
                                 key=f"stato-{k}")
    if st.button("Blocca le date", key=f"blocca-{k}", icon=":material/lock:", type="primary", width="stretch",
                 disabled=not scelti or (bool(presi) and not forza)):
        confermata = stato == "Confermata"
        alloggi = [a for a in CTX.alloggi if a["nome"] in scelti]
        if prova(pr.assegna, CTX.google, r, alloggi, confermata):
            per_messaggio = dataclasses.replace(r, alloggio=", ".join(scelti), origine=ORIGINE_YESALPS)
            fatto(f"Date bloccate per {r.ospite}: {', '.join(nome_breve(n) for n in scelti)}, "
                  f"{stile.data_breve(r.inizio)} → {stile.data_breve(r.fine)} "
                  f"({'confermata' if confermata else 'da confermare'}).",
                  per_messaggio, True if confermata else None)


# --------------------------------------------------------------------------- #
# Pagina: Oggi
# --------------------------------------------------------------------------- #
def riquadro(colonna, titolo: str, valore, chiave: str, sotto: str = "") -> None:
    with colonna.container(key=f"card-{chiave}"):
        st.markdown(f'<div class="sopratitolo">{titolo}</div><div class="numero-grande">{valore}</div>{sotto}',
                    unsafe_allow_html=True)


def mini_elenco(righe: list[str], vuoto: str) -> str:
    if not righe:
        return f'<div class="mini-elenco"><span class="vuoto">{vuoto}</span></div>'
    return '<div class="mini-elenco">' + "".join(f"<div>{r}</div>" for r in righe) + "</div>"


def riga_arrivo(v: pr.Voce) -> str:
    quando = "Domani" if v.inizio == CTX.oggi + UN_GIORNO else stile.data_breve(v.inizio).capitalize()
    attesa = stile.etichetta("Da confermare", "attesa") if v.stato == STATO_IN_ATTESA else ""
    persone = f" · {e(ospiti_testo(v))}" if v.ospiti else ""
    return (f'<div class="riga-elenco"><div class="quando">{quando}</div>'
            f'<div><b>{e(nome_breve(v.alloggio))}</b> · {e(v.ospite or v.titolo)} '
            f'<span class="dettaglio">· {stile.notti(v.notti)}{persone}</span> {attesa}</div></div>')


def riepilogo_oggi() -> None:
    """Arrivi, partenze e alloggi occupati di oggi, poi i prossimi arrivi."""
    oggi, attive = CTX.oggi, CTX.attive
    arrivi = [v for v in attive if v.inizio == oggi]
    partenze = [v for v in attive if v.fine == oggi]
    occupati = {v.alloggio for v in attive if v.inizio <= oggi < v.fine}
    liberi = [nome_breve(a["nome"]) for a in CTX.alloggi if a["nome"] not in occupati]
    st.subheader("Oggi")
    c1, c2, c3 = st.columns(3)
    riquadro(c1, "Arrivano oggi", len(arrivi), "arrivi",
             mini_elenco([f"<b>{e(nome_breve(v.alloggio))}</b> · {e(v.ospite)}" for v in arrivi], "Nessuno"))
    riquadro(c2, "Partono oggi", len(partenze), "partenze",
             mini_elenco([f"<b>{e(nome_breve(v.alloggio))}</b> · {e(v.ospite)}" for v in partenze], "Nessuno"))
    riquadro(c3, "Occupati stanotte", f"{len(occupati)} <small>su {len(CTX.alloggi)}</small>", "occupati",
             mini_elenco([f"Liberi: {e(', '.join(liberi))}"] if liberi else [], "Tutto pieno!"))

    st.subheader("Prossimi arrivi")
    prossimi = [v for v in attive if oggi < v.inizio <= oggi + dt.timedelta(days=14)]
    if prossimi:
        st.html('<div class="elenco-giorni">' + "".join(riga_arrivo(v) for v in prossimi) + "</div>")
    else:
        st.markdown("Nessun arrivo nelle prossime due settimane.")


# --------------------------------------------------------------------------- #
# Pagina: Richieste
# --------------------------------------------------------------------------- #
def vista_da_gestire() -> None:
    attesa, richieste = CTX.in_attesa, CTX.richieste
    if not attesa and not richieste:
        with st.container(key="card-vuoto"):
            st.markdown("### :material/task_alt: Tutto in ordine\nNessuna richiesta da decidere. Quando ne arriva "
                        "una dal sito, da agriturismo.it o da YesAlps la trovi qui.")
    if attesa:
        blocca = CTX.config.get("generale", {}).get("blocca_richieste", True)
        st.html(stile.info("Finché non decidi, le date restano <b>bloccate</b> sul sito e sui portali." if blocca
                           else "Le date si bloccano sui portali appena confermi.", "lock"))
        for v in attesa:
            scheda(v, "decidi", "attesa")
    if richieste:
        st.subheader("Da assegnare a un alloggio")
        st.caption("Chi ha scritto da YesAlps non ha scelto l'alloggio. Finché non lo scegli, nessuna data è bloccata.")
        for r in richieste:
            scheda_da_assegnare(r)
    riepilogo_oggi()


# --------------------------------------------------------------------------- #
# Pagina: Calendario
# --------------------------------------------------------------------------- #
def cambia_mese(passo: int) -> None:
    if passo == 0:
        oggi = dt.date.today()
        st.session_state["cal_mese"] = (oggi.year, oggi.month)
        return
    anno, mese = st.session_state["cal_mese"]
    indice = anno * 12 + (mese - 1) + passo
    st.session_state["cal_mese"] = (indice // 12, indice % 12 + 1)


def segmenti_mese(alloggio: str, primo: dt.date, ultimo: dt.date) -> list[tuple[int, int, pr.Voce]]:
    """Prenotazioni dell'alloggio nel mese come (primo giorno, notti nel mese, voce); giorni da 0."""
    attive = [v for v in CTX.attive if v.alloggio == alloggio and v.inizio < ultimo and v.fine > primo]
    segmenti, giorno = [], primo
    while giorno < ultimo:
        v = next((x for x in attive if x.inizio <= giorno < x.fine), None)
        if v is None:
            giorno += UN_GIORNO
            continue
        fine = min(v.fine, ultimo)
        segmenti.append(((giorno - primo).days, (fine - giorno).days, v))
        giorno = fine
    return segmenti


def corsie_settimana(voci: list[pr.Voce], inizio: dt.date) -> dict[int, int]:
    """Riga (corsia) di ogni prenotazione nella settimana: la prima libera, così la barra resta dritta.
    Due prenotazioni attaccate non condividono la corsia, così si vede dove finisce una e inizia l'altra."""
    corsie: list[dt.date] = []          # per corsia: il giorno da cui è libera
    posto: dict[int, int] = {}
    for v in voci:
        da = max(v.inizio, inizio)
        k = next((k for k, libera in enumerate(corsie) if libera < da), len(corsie))
        if k == len(corsie):
            corsie.append(v.fine)
        else:
            corsie[k] = v.fine
        posto[id(v)] = k
    return posto


def mese_html(primo: dt.date, ultimo: dt.date) -> str:
    """Il mese come il calendario del telefono: numeri grandi, oggi nel cerchio e sotto ogni giorno una barra
    per prenotazione, verde se confermata e ambra se da confermare. Sul computer le barre sono più alte e
    portano il nome dell'alloggio (lo decide il CSS)."""
    voci = sorted((v for v in CTX.attive if v.inizio < ultimo and v.fine > primo),
                  key=lambda v: (v.inizio, -v.notti, v.alloggio))
    testa = "".join(f'<div class="cm-gs{" we" if i >= 5 else ""}">{l}</div>' for i, l in enumerate("LMMGVSD"))
    settimane, inizio = [], primo - dt.timedelta(days=primo.weekday())
    while inizio < ultimo:
        fine = inizio + dt.timedelta(days=7)
        nella = [v for v in voci if v.inizio < fine and v.fine > inizio]
        posto = corsie_settimana(nella, inizio)
        n_corsie = max(posto.values(), default=-1) + 1
        celle = []
        for g in (inizio + dt.timedelta(days=i) for i in range(7)):
            if not primo <= g < ultimo:
                celle.append('<div class="cm-giorno vuoto"></div>')
                continue
            barre = []
            for k in range(n_corsie):
                v = next((x for x in nella if posto[id(x)] == k and x.inizio <= g < x.fine), None)
                if v is None:
                    barre.append('<span class="cm-barra"></span>')
                    continue
                classi = ["conf" if v.stato == STATO_CONFERMATA else "att"]
                if g == v.inizio:
                    classi.append("ini")
                if g + UN_GIORNO == v.fine:
                    classi.append("fin")
                etichetta = ""
                if g in (v.inizio, primo) or g.weekday() == 0:      # il nome all'inizio di ogni tratto
                    tratto = (min(v.fine, fine, ultimo) - g).days    # giorni della barra in questa riga
                    etichetta = (f'<em style="width: calc({tratto} * 100% - 0.5rem)">'
                                 f"{e(nome_breve(v.alloggio))}</em>")
                titolo = (f"{nome_breve(v.alloggio)} · {v.ospite} · {stile.data_breve(v.inizio)} → "
                          f"{stile.data_breve(v.fine)} · {stato_leggibile(v)}")
                barre.append(f'<span class="cm-barra {" ".join(classi)}" title="{e(titolo)}">{etichetta}</span>')
            classi_giorno = " ".join(c for c in ("we" if g.weekday() >= 5 else "",
                                                 "oggi" if g == CTX.oggi else "") if c)
            celle.append(f'<div class="cm-giorno {classi_giorno}"><div class="cm-num">{g.day}</div>'
                         f'<div class="cm-barre">{"".join(barre)}</div></div>')
        settimane.append(f'<div class="cm-settimana">{"".join(celle)}</div>')
        inizio = fine
    return f'<div class="cal-mese"><div class="cm-testa">{testa}</div>{"".join(settimane)}</div>'


def griglia_tabella(giorni: list[dt.date], righe: list[tuple[str, list]]) -> pd.DataFrame:
    """Il mese per Excel: una riga per alloggio, in ogni notte occupata il nome dell'ospite."""
    dati = {}
    for nome, segmenti in righe:
        riga = [""] * len(giorni)
        for inizio, n, v in segmenti:
            for j in range(inizio, inizio + n):
                riga[j] = v.ospite + ("" if v.stato == STATO_CONFERMATA else " (da confermare)")
        dati[nome_breve(nome)] = riga
    colonne = [f"{stile.GIORNI_BREVI[g.weekday()][:2]} {g.day}" for g in giorni]
    return pd.DataFrame.from_dict(dati, orient="index", columns=colonne).reset_index(names="Alloggio")


def elenco_mese_html(voci: list[pr.Voce]) -> str:
    """Prenotazioni del mese come elenco a righe: quando, alloggio, ospite, notti e stato a semaforo."""
    righe = []
    for v in sorted(voci, key=lambda x: (x.inizio, x.alloggio)):
        stato = stile.etichetta(stato_leggibile(v), TIPO_STATO.get(v.stato, "origine"))
        righe.append(f'<div class="riga-elenco"><div class="quando">{stile.periodo(v.inizio, v.fine)}</div>'
                     f'<div><b>{e(nome_breve(v.alloggio))}</b> · {e(v.ospite or v.titolo)} '
                     f'<span class="dettaglio">· {stile.notti(v.notti)}</span> {stato}</div></div>')
    return '<div class="elenco-giorni">' + "".join(righe) + "</div>"


def vista_calendario() -> None:
    anno, mese = st.session_state.setdefault("cal_mese", (CTX.oggi.year, CTX.oggi.month))
    nome_mese = f"{stile.MESI[mese - 1]} {anno}"
    with st.container(horizontal=True, wrap=False, vertical_alignment="center", key="nav-mese"):
        st.button("Mese prima", key="mese-prima", icon=":material/chevron_left:", on_click=cambia_mese, args=(-1,),
                  help="Mese prima")
        st.markdown(f'<div class="titolo-mese">{stile.MESI[mese - 1].capitalize()} '
                    f'<span class="anno">{anno}</span></div>', unsafe_allow_html=True)
        st.button("Mese dopo", key="mese-dopo", icon=":material/chevron_right:", on_click=cambia_mese, args=(1,),
                  help="Mese dopo")
    if (anno, mese) != (CTX.oggi.year, CTX.oggi.month):
        st.button("Torna al mese di oggi", icon=":material/today:", on_click=cambia_mese, args=(0,), width="stretch")

    primo = dt.date(anno, mese, 1)
    giorni = [primo + dt.timedelta(days=i) for i in range(calendar.monthrange(anno, mese)[1])]
    ultimo = giorni[-1] + UN_GIORNO
    righe = [(a["nome"], segmenti_mese(a["nome"], primo, ultimo)) for a in CTX.alloggi]
    st.html(mese_html(primo, ultimo)
            + '<div class="legenda"><span class="l-conf"></span>Confermata<span class="l-att"></span>Da confermare'
            '<span class="l-oggi"></span>Oggi</div>')

    nel_mese = [v for v in CTX.attive if v.inizio < ultimo and v.fine > primo]
    st.subheader(f"Prenotazioni di {nome_mese}")
    elenco = tabella_prenotazioni(nel_mese, ["Alloggio", "Ospite", "Arrivo", "Partenza", "Notti", "Stato"])
    if nel_mese:
        st.html(elenco_mese_html(nel_mese))
    else:
        st.markdown("Nessuna prenotazione in questo mese.")
    documento = esporta.pdf_calendario(
        f"Calendario {nome_mese}", giorni,
        [(nome_breve(n), [(i, k, v.ospite, v.stato == STATO_CONFERMATA) for i, k, v in s]) for n, s in righe],
        elenco)
    esporta.barra(f"Calendario {nome_mese}", [("Calendario", griglia_tabella(giorni, righe)), ("Prenotazioni", elenco)],
                  chiave="calendario", pdf_pronto=documento,
                  tabelle_whatsapp=[("Prenotazioni", elenco[["Ospite", "Alloggio", "Arrivo", "Partenza", "Stato"]])])


# --------------------------------------------------------------------------- #
# Pagina: Nuova prenotazione
# --------------------------------------------------------------------------- #
def passo(numero: int, titolo: str) -> None:
    """Titolo di un passo del modulo, con il numero in un cerchio."""
    st.html(f'<div class="passo"><span class="passo-num">{numero}</span>{e(titolo)}</div>')


def pagina_nuova() -> None:
    indietro(PAGINE["prenotazioni"], "Prenotazioni")
    stile.fascia("Nuova prenotazione", "prenotazioni")
    if not dati_pronti():
        return
    versione = st.session_state.get("nuova_versione", 0)      # cambia dopo il salvataggio: campi vuoti

    def k(nome: str) -> str:
        return f"nuova-{nome}-{versione}"

    with st.container(key="card-passo-quando"):
        passo(1, "Quando arriva?")
        with st.container(horizontal=True, wrap=False, key="azioni-quando", vertical_alignment="bottom"):
            arrivo = st.date_input("Arrivo", CTX.oggi, format="DD/MM/YYYY", key=k("arrivo"))
            quante = st.number_input("Notti", min_value=1, max_value=120, value=2, step=1, key=k("notti"))
        partenza = arrivo + dt.timedelta(days=int(quante))
        st.markdown(f'<div class="sc-quando">Riparte {stile.data_lunga(partenza)}</div>'
                    f'<div class="sc-dettaglio">{stile.periodo(arrivo, partenza, partenza.year != CTX.oggi.year)}'
                    f' · {stile.notti(int(quante))}</div>', unsafe_allow_html=True)

    with st.container(key="card-passo-dove"):
        passo(2, "In quale alloggio?")
        nomi = [a["nome"] for a in CTX.alloggi]
        occupati = {n: occupato(n, arrivo, partenza) for n in nomi}
        scelto = st.pills("Alloggio", nomi, key=k("alloggio"), label_visibility="collapsed",
                          format_func=lambda n: (OCCUPATO if occupati[n] else LIBERO) + nome_breve(n))
        st.caption(LEGENDA_LIBERO)
        forza = False
        if scelto and occupati[scelto]:
            st.warning(f"{nome_breve(scelto)} è già occupato in queste date: " + "; ".join(
                f"{o.ospite} ({stile.data_breve(o.inizio)} → {stile.data_breve(o.fine)})" for o in occupati[scelto]))
            forza = st.checkbox("Lo so, inseriscila lo stesso", key=k("forza"))

    with st.container(key="card-passo-chi"):
        passo(3, "Chi arriva?")
        nome = st.text_input("Nome e cognome", key=k("nome"), placeholder="es. Mario Rossi")
        with st.container(horizontal=True, wrap=False, key="azioni-chi", vertical_alignment="bottom"):
            telefono = st.text_input("Telefono", key=k("telefono"), placeholder="facoltativo")
            persone = st.number_input("Persone", min_value=1, max_value=40, value=2, step=1, key=k("persone"))
        email = st.text_input("Email", key=k("email"), placeholder="facoltativa")
        with st.expander("Altri dettagli (facoltativi)", icon=":material/edit_note:"):
            prezzo = st.text_input("Prezzo", key=k("prezzo"), placeholder="es. 450 €")
            note = st.text_area("Note", key=k("note"), height=90)

    with st.container(key="card-passo-stato"):
        passo(4, "È già confermata?")
        stato = st.segmented_control("Stato", ["Confermata", "Da confermare"], default="Confermata",
                                     key=k("stato"), label_visibility="collapsed", width="stretch")
        confermata = stato != "Da confermare"
        st.caption("Confermata: le date si chiudono ovunque. Da confermare: le date restano bloccate finché "
                   "non decidi, poi la trovi in «Da gestire».")

    mancano = [x for x, ok in (("l'alloggio (punto 2)", scelto), ("il nome dell'ospite (punto 3)", nome.strip()))
               if not ok]
    if mancano:
        st.caption(":material/info: Per salvare manca " + " e ".join(mancano) + ".")
    else:
        with st.container(key="card-riepilogo-nuova"):
            st.markdown(
                f'<div class="sc-testa"><div><div class="nome-ospite">{e(nome.strip())}</div>'
                f'<div class="sc-alloggio">{e(scelto)}</div></div><div class="sc-stato">'
                + stile.etichetta("Confermata" if confermata else "Da confermare",
                                  "confermata" if confermata else "attesa")
                + f'</div></div><div class="sc-quando">{stile.periodo(arrivo, partenza, partenza.year != CTX.oggi.year)}'
                f' · {stile.notti(int(quante))}</div>'
                f'<div class="sc-dettaglio">{persone} person{"a" if persone == 1 else "e"}</div>',
                unsafe_allow_html=True)
    if not st.button("Salva la prenotazione", icon=":material/save:", type="primary", width="stretch", key=k("salva")):
        return
    if not scelto:
        st.error("Scegli l'alloggio (punto 2).")
        return
    if not nome.strip():
        st.error("Scrivi il nome dell'ospite (punto 3).")
        return
    alloggio = next(a for a in CTX.alloggi if a["nome"] == scelto)
    try:
        occupanti = pr.libero(CTX.google, alloggio, arrivo, partenza, CTX.tz)   # controllo aggiornato al secondo
    except Exception as errore:  # noqa: BLE001
        st.error(f"Non riesco a controllare il calendario ({errore}). Riprova tra poco.")
        return
    if occupanti and not forza:
        st.error(f"{nome_breve(scelto)} è già occupato in quelle date: " + "; ".join(
            f"{o.ospite} ({stile.data_breve(o.inizio)} → {stile.data_breve(o.fine)})" for o in occupanti)
            + ". Scegli un altro alloggio o altre date.")
        return
    creato = prova(pr.nuova, CTX.google, alloggio, arrivo, partenza, nome.strip(), email.strip(), telefono.strip(),
                   int(persone), prezzo.strip(), note.strip(), confermata=confermata)
    if not creato:
        return
    st.session_state["nuova_versione"] = versione + 1
    voce = pr.voce_da_evento(alloggio, creato, CTX.tz) if isinstance(creato, dict) else None
    fatto(f"Prenotazione salvata: {nome.strip()} – {nome_breve(scelto)}, {stile.data_breve(arrivo)} → "
          f"{stile.data_breve(partenza)} ({'confermata' if confermata else 'da confermare'}).",
          voce, True if confermata and voce else None)


# --------------------------------------------------------------------------- #
# Pagina: Prenotazioni
# --------------------------------------------------------------------------- #
FILTRI = {"Attive": {STATO_CONFERMATA, STATO_IN_ATTESA}, "Da confermare": {STATO_IN_ATTESA},
          "Confermate": {STATO_CONFERMATA}, "Annullate": {STATO_RIFIUTATA}}   # Annullate = anche le rifiutate
QUANTE_SCHEDE = 30


def vista_tutte() -> None:
    cerca = st.text_input("Cerca", icon=":material/search:", placeholder="Nome, telefono o email…", key="el_cerca",
                          label_visibility="collapsed")
    quali = st.pills("Quali prenotazioni?", list(FILTRI), default="Attive", key="el_quali",
                     label_visibility="collapsed") or "Attive"
    tutti = "Tutti gli alloggi"
    alloggio = st.session_state.get("el_alloggio", tutti)
    passate = st.session_state.get("el_passate", False)
    attivi = [nome_breve(alloggio) if alloggio != tutti else "", "anche quelle finite" if passate else ""]
    titolo = "Altri filtri" + (" · " + ", ".join(x for x in attivi if x) if any(attivi) else "")
    with st.expander(titolo, icon=":material/filter_list:"):
        alloggio = st.selectbox("Alloggio", [tutti] + [a["nome"] for a in CTX.alloggi], key="el_alloggio")
        passate = st.toggle("Mostra anche quelle già finite (ultimo anno)", key="el_passate")

    testo = cerca.strip().lower()
    scelte = [v for v in CTX.voci if v.stato in FILTRI[quali]
              and (passate or v.fine > CTX.oggi)
              and (alloggio == tutti or v.alloggio == alloggio)
              and (not testo or testo in " ".join((v.ospite, v.titolo, v.email, v.telefono)).lower())]

    st.markdown(f'<div class="conteggio">{len(scelte)} prenotazion{"e" if len(scelte) == 1 else "i"}</div>',
                unsafe_allow_html=True)
    if not scelte:
        st.caption("Nessuna prenotazione con questi filtri: prova a cambiarli o a svuotare la ricerca.")
        return
    mostra_tutte = st.session_state.get("el_tutte", False)
    mese_prima = None
    for v in scelte if mostra_tutte else scelte[:QUANTE_SCHEDE]:
        if (v.inizio.year, v.inizio.month) != mese_prima:       # un titolo per ogni mese di arrivo
            mese_prima = (v.inizio.year, v.inizio.month)
            st.markdown(f'<div class="titolo-gruppo">{stile.MESI[v.inizio.month - 1].capitalize()} '
                        f'{v.inizio.year}</div>', unsafe_allow_html=True)
        azioni = {STATO_IN_ATTESA: "decidi", STATO_CONFERMATA: "annulla"}.get(v.stato, "")
        scheda(v, azioni if v.fine > CTX.oggi else "", "elenco")
    if not mostra_tutte and len(scelte) > QUANTE_SCHEDE:
        if st.button(f"Mostra le altre {len(scelte) - QUANTE_SCHEDE}", icon=":material/expand_more:",
                     width="stretch"):
            st.session_state["el_tutte"] = True
            st.rerun()

    st.write("")
    sottotitolo = " - ".join(x for x in (quali, alloggio, "comprese le passate" if passate else "da oggi in poi",
                                         f"ricerca: {cerca.strip()}" if testo else "") if x)
    tabella = tabella_prenotazioni(scelte)
    esporta.barra("Prenotazioni Alpes d'OC", [("Prenotazioni", tabella)], sottotitolo=sottotitolo, chiave="elenco",
                  tabelle_whatsapp=[("Prenotazioni", tabella[["Ospite", "Alloggio", "Arrivo", "Partenza", "Ospiti",
                                                              "Stato", "Telefono"]])])


# --------------------------------------------------------------------------- #
# Pagina: Contrassegni
# --------------------------------------------------------------------------- #
def pagina_contrassegni() -> None:
    import vista_contrassegni
    indietro(PAGINE["home"], "Home")
    stile.fascia("Contrassegni", "contrassegni")
    if CTX.config is None and not DEMO:     # senza configurazione non so dove sono i dati: meglio non scrivere
        st.error(CTX.errore or "Configurazione mancante.")
        return
    config = CTX.config or {}
    vista_contrassegni.mostra(config.get("contrassegni", {}).get("drive_id") or None,
                              config.get("generale", {}).get("credenziali_google"))


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Struttura dell'app: le sezioni
# --------------------------------------------------------------------------- #
# Libero / occupato negli elenchi degli alloggi: icone a tinta unica, niente pallini colorati
LIBERO, OCCUPATO = ":material/check: ", ":material/block: "
LEGENDA_LIBERO = ":material/check: libero in queste date · :material/block: già occupato"
NOME_PREDEFINITO = "Paolo"      # chi usa il cruscotto; si cambia con [cruscotto] nome = "..."


@dataclass
class Sezione:
    """Una grande categoria dell'app: un blocco colorato nella home e una voce nella barra in basso.
    Per aggiungerne una basta una voce in sezioni(): `chiave` è anche il nome del suo colore in tema.py."""
    chiave: str
    nome: str
    icona: str
    pagina: st.Page
    stato: tuple[str, str] | None = None     # (testo, "attesa" | "ok") mostrato sul blocco della home


SEZIONI: list[Sezione] = []


def stato_contrassegni() -> tuple[str, str] | None:
    if CTX.config is None and not DEMO:
        return None
    import vista_contrassegni
    config = CTX.config or {}
    n = vista_contrassegni.da_verificare(config.get("contrassegni", {}).get("drive_id") or None,
                                         config.get("generale", {}).get("credenziali_google"))
    if n is None:
        return None
    return (f"{n} da verificare", "attesa") if n else ("Tutto in regola", "ok")


def sezioni() -> list[Sezione]:
    n = CTX.da_decidere
    stato_pren = None if CTX.errore else (f"{n} da confermare", "attesa") if n else ("Niente da decidere", "ok")
    return [
        Sezione("prenotazioni", "Prenotazioni", ":material/calendar_month:", PAGINE["prenotazioni"], stato_pren),
        Sezione("contrassegni", "Contrassegni", ":material/liquor:", PAGINE["contrassegni"], stato_contrassegni()),
    ]


def pagina_home() -> None:
    tz = CTX.tz or ZoneInfo("Europe/Rome")
    adesso = dt.datetime.now(tz)
    nome = ((CTX.config or {}).get("cruscotto", {}).get("nome") or NOME_PREDEFINITO).strip()
    stile.fascia(f"<em>Benvenuto, {e(nome)}!</em>", sotto=stile.data_lunga(adesso.date(), anno=False).capitalize(),
                 logo=True)
    if CTX.errore:
        st.error(CTX.errore + " Riprova tra qualche minuto.")
    colonne = st.columns(len(SEZIONI), gap="medium")
    for colonna, sez in zip(colonne, SEZIONI):
        with colonna.container(key=f"blocco-{sez.chiave}"):
            stile.colore_sezione(sez.chiave)
            if sez.stato:
                testo, tipo = sez.stato
                st.html(f'<div class="distintivo d-{tipo}">{e(testo)}</div>')
            st.page_link(sez.pagina, label=sez.nome, icon=sez.icona, width="stretch")
    if not CTX.errore:
        stato_sincronizzazione()
    dimentica_telefono()


VISTE_PRENOTAZIONI = {"gestire": vista_da_gestire, "calendario": vista_calendario, "tutte": vista_tutte}


def indietro(pagina: st.Page, testo: str = "Indietro") -> None:
    """Freccia per tornare alla pagina precedente, in alto a sinistra in ogni pagina interna."""
    with st.container(key="indietro"):
        st.page_link(pagina, label=testo, icon=":material/arrow_back:")


def pagina_prenotazioni() -> None:
    indietro(PAGINE["home"], "Home")
    stile.fascia("Prenotazioni", "prenotazioni")
    if not dati_pronti():
        return
    n = CTX.da_decidere
    nomi = {"gestire": f"Da gestire · {n}" if n else "Da gestire", "calendario": "Calendario", "tutte": "Tutte"}
    st.session_state.setdefault("vista_prenotazioni", "gestire")
    vista = st.segmented_control("Cosa vuoi vedere", list(VISTE_PRENOTAZIONI), format_func=nomi.get,
                                 key="vista_prenotazioni", label_visibility="collapsed", width="stretch") or "gestire"
    with st.container(key="azione-principale"):
        st.page_link(PAGINE["nuova"], label="Nuova prenotazione", icon=":material/add:", width="stretch")
    VISTE_PRENOTAZIONI[vista]()
    st.write("")
    if st.button("Aggiorna i dati", icon=":material/refresh:"):
        leggi_calendari.clear()
        ultima_sincronizzazione.clear()
        st.rerun()


def barra_sezioni() -> None:
    """Barra fissa in basso: Home più una voce per sezione (si allunga da sola con nuove sezioni)."""
    with st.container(key="barra-sezioni"):
        voci = [(PAGINE["home"], "Home", ":material/home:")] + [(z.pagina, z.nome, z.icona) for z in SEZIONI]
        for colonna, (pagina, nome, icona) in zip(st.columns(len(voci)), voci):
            colonna.page_link(pagina, label=nome, icon=icona, width="stretch")


def registra_iscrizione() -> None:
    """L'app installabile (docs/app) passa l'iscrizione alle notifiche del telefono in ?iscrizione=...:
    dopo la password la salvo nel file dei dati su Drive, dove la legge la sincronizzazione."""
    testo = st.query_params.get("iscrizione")
    if not testo:
        return
    del st.query_params["iscrizione"]
    import contrassegni
    import notifiche
    config = CTX.config or {}
    id_drive = config.get("contrassegni", {}).get("drive_id")
    if CTX.config is None and not DEMO:
        return
    try:
        iscrizione = notifiche.leggi_iscrizione(testo)
        archivio = (contrassegni.ArchivioDrive(id_drive, config.get("generale", {}).get("credenziali_google"))
                    if id_drive else contrassegni.Archivio())
        dati = archivio.carica()
        if notifiche.aggiungi_iscrizione(dati, iscrizione, dt.datetime.now().isoformat(timespec="minutes")):
            archivio.salva(dati)
            st.toast(f"Notifiche attivate su {questo_dispositivo()}. Il primo avviso arriva entro una ventina "
                     "di minuti.", icon=":material/notifications_active:")
    except Exception as errore:  # noqa: BLE001
        st.toast(f"Non sono riuscito ad attivare le notifiche ({type(errore).__name__}).", icon=":material/error:")


def consegna_gettone() -> None:
    """Dopo l'accesso dall'app con "Ricordami": passo all'app un gettone nuovo (una volta per sessione)."""
    password = os.environ.get("CRUSCOTTO_PASSWORD", "")
    if not (st.session_state.pop("ricordami", False) and st.session_state.get("da_app") and password):
        return
    with st.container(key="gettone"):
        st.html(accesso.script_consegna(accesso.crea_gettone(password)), unsafe_allow_javascript=True)


def dimentica_telefono() -> None:
    """In fondo alla Home, solo nell'app: smette di ricordare la password su questo telefono (o computer)."""
    if not st.session_state.get("da_app") or senza_password():
        return
    if st.button(f"Esci e non ricordarmi su {questo_dispositivo()}", icon=":material/logout:", type="tertiary",
                 key="dimentica-telefono"):
        st.session_state["entrato"] = False
        st.session_state["dimentica"] = True
        st.rerun()


def main() -> None:
    global CTX
    controlla_password()
    consegna_gettone()
    CTX = prepara()
    registra_iscrizione()
    PAGINE.update(
        home=st.Page(pagina_home, title="Home", icon=":material/home:", default=True),
        prenotazioni=st.Page(pagina_prenotazioni, title="Prenotazioni", icon=":material/calendar_month:",
                             url_path="prenotazioni"),
        nuova=st.Page(pagina_nuova, title="Nuova prenotazione", icon=":material/add:", url_path="nuova"),
        contrassegni=st.Page(pagina_contrassegni, title="Contrassegni", icon=":material/liquor:",
                             url_path="contrassegni"),
    )
    pagina = st.navigation(list(PAGINE.values()), position="hidden")
    SEZIONI[:] = sezioni()
    notifiche_iniziali()
    mostra_avviso()
    barra_sezioni()
    pagina.run()


main()
