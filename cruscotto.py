"""
Cruscotto prenotazioni – Alpes d'OC
===================================

Due sezioni (menu a sinistra):

GESTIONE PRENOTAZIONI – unico punto di comando per le prenotazioni:
  • vedi le richieste in arrivo dal sito, da agriturismo.it e da YesAlps e le confermi o rifiuti;
  • inserisci nuove prenotazioni;
  • controlli l'occupazione di tutti gli alloggi;
  • annulli una prenotazione (le date tornano libere sui portali).

CONTRASSEGNI – registri alcol, bottiglie, contrassegni, semilavorato, prodotto finito e scarichi
  (logica in contrassegni.py, schermate in vista_contrassegni.py).

Avvio in locale:      streamlit run cruscotto.py
Prova senza Google:   CRUSCOTTO_DEMO=1 streamlit run cruscotto.py
"""
from __future__ import annotations

import datetime as dt
import hmac
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st

import prenotazioni as pr
from sync_calendari import (STATO_CONFERMATA, STATO_IN_ATTESA, STATO_RIFIUTATA, ORIGINE_AGRI,
                            ORIGINE_YESALPS, CalendarioGoogle, carica_config)

st.set_page_config(page_title="Alpes d'OC", page_icon="🏔️", layout="wide")

DEMO = os.environ.get("CRUSCOTTO_DEMO") == "1"
GIORNI_SETTIMANA = ["lu", "ma", "me", "gi", "ve", "sa", "do"]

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
def controlla_password() -> None:
    if DEMO or st.session_state.get("entrato"):
        return
    attesa = os.environ.get("CRUSCOTTO_PASSWORD", "")
    st.title("🏔️ Alpes d'OC")
    if not attesa:
        st.error("Password del cruscotto non impostata (CRUSCOTTO_PASSWORD).")
        st.stop()
    with st.form("accesso"):
        scritta = st.text_input("Password", type="password")
        if st.form_submit_button("Entra", type="primary"):
            if hmac.compare_digest(scritta.encode(), attesa.encode()):
                st.session_state["entrato"] = True
                st.rerun()
            st.error("Password errata.")
    st.stop()


# --------------------------------------------------------------------------- #
# Dati
# --------------------------------------------------------------------------- #
CONFIG_DEMO = {
    "generale": {"fuso_orario": "Europe/Rome", "blocca_richieste": True},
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
                 "Nome: Giulia Conti\nEmail: giulia@example.com\nOspiti: 2")
        self._ev("demo-6", d(3), d(5), "Paolo Gallo", "confirmed", "Nome: Paolo Gallo")
        self._ev("demo-7", d(20), d(27), "[CONFERMATA] Camera Bucaneve - Sara Ricci", "confirmed",
                 "Nome: Sara Ricci\nOspiti: 2")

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
        return "I portali si aggiorneranno alla prossima sincronizzazione automatica (entro 20 minuti)."
    try:
        r = requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/sync.yml/dispatches",
                          headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                          json={"ref": config.get("cruscotto", {}).get("branch", "main")}, timeout=15)
        r.raise_for_status()
        return "Sincronizzazione avviata: i portali si aggiornano tra pochi minuti."
    except requests.RequestException as errore:
        return f"Sincronizzazione non avviata ({errore}): partirà da sola entro 20 minuti."


def dopo_azione(testo: str, config: dict, voce: pr.Voce | None = None, confermata: bool | None = None) -> None:
    st.session_state["avviso"] = {"testo": testo, "sync": avvia_sincronizzazione(config),
                                  "mail": pr.link_email(voce, confermata) if voce and confermata is not None else "",
                                  "portale": voce.origine if voce else ""}
    st.rerun()


def mostra_avviso(config: dict) -> None:
    avviso = st.session_state.pop("avviso", None)
    if not avviso:
        return
    st.success(avviso["testo"])
    st.caption(avviso["sync"])
    link = config.get("cruscotto", {})
    if avviso["portale"] == ORIGINE_AGRI:
        st.info("Ricorda di rispondere all'ospite anche su **agriturismo.it**: il portale non accetta conferme "
                "da programmi esterni." + (f" [Apri l'area riservata]({link['link_agriturismo_it']})"
                                          if link.get("link_agriturismo_it") else ""))
    elif avviso["portale"] == ORIGINE_YESALPS:
        st.info("Ricorda di rispondere all'ospite anche su **YesAlps**." +
                (f" [Apri YesAlps]({link['link_yesalps']})" if link.get("link_yesalps") else ""))
    if avviso["mail"]:
        st.link_button("✉️ Scrivi all'ospite (messaggio già pronto)", avviso["mail"])


# --------------------------------------------------------------------------- #
# Viste
# --------------------------------------------------------------------------- #
def periodo(v: pr.Voce) -> str:
    return (f"{GIORNI_SETTIMANA[v.inizio.weekday()]} {v.inizio:%d/%m/%Y} → "
            f"{GIORNI_SETTIMANA[v.fine.weekday()]} {v.fine:%d/%m/%Y} · {v.notti} nott{'e' if v.notti == 1 else 'i'}")


ICONA_ORIGINE = {"sito": "🌐", ORIGINE_AGRI: "🟠", ORIGINE_YESALPS: "🔵", pr.ORIGINE_CRUSCOTTO: "🖥️"}


def scheda(v: pr.Voce, google, config: dict, azioni: str, sezione: str) -> None:
    with st.container(border=True):
        sinistra, destra = st.columns([3, 1])
        with sinistra:
            st.markdown(f"**{v.alloggio}** · {ICONA_ORIGINE.get(v.origine, '📅')} {v.origine_leggibile}")
            st.markdown(f"### {v.ospite or v.titolo}")
            st.write(periodo(v))
            dettagli = [x for x in (f"👥 {v.ospiti}" if v.ospiti else "", f"💶 {v.prezzo}" if v.prezzo else "",
                                    f"📞 {v.telefono}" if v.telefono else "", f"✉️ {v.email}" if v.email else "") if x]
            if dettagli:
                st.write(" · ".join(dettagli))
            if v.note:
                st.write(f"📝 {v.note}")
            if v.conflitto:
                st.warning("Queste date si sovrappongono a un'altra prenotazione dello stesso alloggio.")
        with destra:
            chiave = f"{sezione}-{v.evento['id']}"
            if azioni == "decidi":
                if st.button("✅ Conferma", key=f"ok{chiave}", type="primary", use_container_width=True):
                    pr.conferma(google, v)
                    dopo_azione(f"Confermata: {v.ospite} – {v.alloggio}, {periodo(v)}.", config, v, True)
                if st.button("❌ Rifiuta", key=f"no{chiave}", use_container_width=True):
                    st.session_state[f"conferma_no{chiave}"] = True
                if st.session_state.get(f"conferma_no{chiave}"):
                    st.caption("Le date torneranno libere.")
                    if st.button("Sì, rifiuta", key=f"si{chiave}", use_container_width=True):
                        pr.rifiuta(google, v)
                        dopo_azione(f"Rifiutata: {v.ospite} – {v.alloggio}. Le date sono di nuovo libere.",
                                    config, v, False)
            elif azioni == "annulla":
                if st.button("Annulla prenotazione", key=f"an{chiave}", use_container_width=True):
                    st.session_state[f"conferma_an{chiave}"] = True
                if st.session_state.get(f"conferma_an{chiave}"):
                    if st.button("Sì, annulla", key=f"sian{chiave}", type="primary", use_container_width=True):
                        pr.rifiuta(google, v, annullata=True)
                        dopo_azione(f"Annullata: {v.ospite} – {v.alloggio}. Le date sono di nuovo libere.", config, v)


def vista_da_confermare(voci, google, config) -> None:
    attesa = [v for v in voci if v.stato == STATO_IN_ATTESA]
    if not attesa:
        st.info("Nessuna richiesta da confermare. 🎉")
        return
    if config.get("generale", {}).get("blocca_richieste", True):
        st.caption("Le date di queste richieste sono già bloccate su tutti i portali finché non decidi.")
    else:
        st.caption("Queste richieste NON bloccano ancora i portali: lo faranno appena le confermi.")
    for v in attesa:
        scheda(v, google, config, "decidi", "attesa")


def vista_occupazione(voci, config, oggi: dt.date) -> None:
    giorni = st.select_slider("Giorni da mostrare", options=[14, 30, 60, 90], value=30)
    date = [oggi + dt.timedelta(days=i) for i in range(giorni)]
    righe = {}
    for alloggio in config["alloggi"]:
        riga = []
        for g in date:
            stati = {v.stato for v in voci if v.alloggio == alloggio["nome"] and v.inizio <= g < v.fine
                     and v.stato != STATO_RIFIUTATA}
            riga.append("■" if STATO_CONFERMATA in stati else "◐" if stati else "")
        righe[alloggio["nome"]] = riga
    tabella = pd.DataFrame.from_dict(righe, orient="index",
                                     columns=[f"{GIORNI_SETTIMANA[g.weekday()]} {g:%d/%m}" for g in date])
    colori = {"■": "background-color:#2e7d32;color:#2e7d32", "◐": "background-color:#f9a825;color:#f9a825"}
    st.dataframe(tabella.style.map(lambda x: colori.get(x, "")), use_container_width=True)
    st.caption("🟩 confermata · 🟨 in attesa di conferma · bianco = libero")


def vista_nuova(google, config, tz) -> None:
    nomi = [a["nome"] for a in config["alloggi"]]
    with st.form("nuova", clear_on_submit=False):
        c1, c2, c3 = st.columns([2, 1, 1])
        alloggio_nome = c1.selectbox("Alloggio", nomi)
        oggi = dt.date.today()
        arrivo = c2.date_input("Arrivo", oggi, format="DD/MM/YYYY")
        partenza = c3.date_input("Partenza", oggi + dt.timedelta(days=2), format="DD/MM/YYYY")
        c1, c2, c3 = st.columns(3)
        nome = c1.text_input("Nome ospite")
        email = c2.text_input("Email")
        telefono = c3.text_input("Telefono")
        c1, c2 = st.columns(2)
        ospiti = c1.number_input("Ospiti", min_value=1, max_value=20, value=2)
        prezzo = c2.text_input("Prezzo (facoltativo)")
        note = st.text_area("Note", height=70)
        stato = st.radio("Stato", ["Confermata", "In attesa di conferma"], horizontal=True)
        forza = st.checkbox("Inserisci anche se le date sono già occupate")
        if st.form_submit_button("Salva prenotazione", type="primary"):
            alloggio = next(a for a in config["alloggi"] if a["nome"] == alloggio_nome)
            if not nome.strip():
                st.error("Scrivi il nome dell'ospite.")
            elif partenza <= arrivo:
                st.error("La partenza deve essere dopo l'arrivo.")
            elif (occupanti := pr.libero(google, alloggio, arrivo, partenza, tz)) and not forza:
                elenco = "; ".join(f"{o.ospite} ({o.inizio:%d/%m}→{o.fine:%d/%m})" for o in occupanti)
                st.error(f"{alloggio_nome} è già occupato in quelle date: {elenco}.")
            else:
                pr.nuova(google, alloggio, arrivo, partenza, nome.strip(), email.strip(), telefono.strip(),
                         int(ospiti), prezzo.strip(), note.strip(), confermata=(stato == "Confermata"))
                dopo_azione(f"Salvata: {nome} – {alloggio_nome}, {arrivo:%d/%m/%Y} → {partenza:%d/%m/%Y}.", config)


def vista_elenco(voci, google, config) -> None:
    c1, c2 = st.columns(2)
    alloggio = c1.selectbox("Alloggio", ["Tutti"] + [a["nome"] for a in config["alloggi"]])
    mostra = c2.multiselect("Stato", ["Confermata", "In attesa", "Rifiutata/annullata"],
                            default=["Confermata", "In attesa"])
    codici = {"Confermata": STATO_CONFERMATA, "In attesa": STATO_IN_ATTESA, "Rifiutata/annullata": STATO_RIFIUTATA}
    scelte = [v for v in voci if (alloggio == "Tutti" or v.alloggio == alloggio)
              and v.stato in {codici[m] for m in mostra}]
    if not scelte:
        st.info("Nessuna prenotazione.")
    for v in scelte:
        if v.stato == STATO_CONFERMATA:
            scheda(v, google, config, "annulla", "elenco")
        elif v.stato == STATO_IN_ATTESA:
            scheda(v, google, config, "decidi", "elenco")
        else:
            scheda(v, google, config, "", "elenco")


# --------------------------------------------------------------------------- #
def prenotazioni_main() -> None:
    config, google = collegamento()
    tz = ZoneInfo(config.get("generale", {}).get("fuso_orario", "Europe/Rome"))
    oggi = dt.datetime.now(tz).date()

    st.title("🏔️ Prenotazioni Alpes d'OC")
    if DEMO:
        st.caption("Modalità prova: dati di esempio, nessuna modifica a Google Calendar.")
    mostra_avviso(config)

    mesi = int(config.get("generale", {}).get("mesi_avanti", 18))
    voci, errori = pr.elenca(google, config, oggi - dt.timedelta(days=1), oggi + dt.timedelta(days=31 * mesi), tz)
    for errore in errori:
        st.error(errore)
    voci = [v for v in voci if v.fine > oggi]

    in_attesa = sum(1 for v in voci if v.stato == STATO_IN_ATTESA)
    c1, c2, c3 = st.columns(3)
    c1.metric("Da confermare", in_attesa)
    c2.metric("Arrivi nei prossimi 7 giorni",
              sum(1 for v in voci if v.stato == STATO_CONFERMATA and oggi <= v.inizio < oggi + dt.timedelta(days=7)))
    c3.metric("Alloggi occupati stanotte",
              f"{len({v.alloggio for v in voci if v.stato == STATO_CONFERMATA and v.inizio <= oggi < v.fine})}"
              f" / {len(config['alloggi'])}")

    schede = st.tabs([f"🕓 Da confermare ({in_attesa})", "📅 Occupazione", "➕ Nuova prenotazione", "📋 Prenotazioni"])
    with schede[0]:
        vista_da_confermare(voci, google, config)
    with schede[1]:
        vista_occupazione(voci, config, oggi)
    with schede[2]:
        vista_nuova(google, config, tz)
    with schede[3]:
        vista_elenco(voci, google, config)

    if st.button("🔄 Aggiorna"):
        st.rerun()


def main() -> None:
    controlla_password()
    sezione = st.sidebar.radio("Sezione", ["🏔️ Gestione prenotazioni", "🏷️ Contrassegni"])
    if sezione == "🏷️ Contrassegni":
        import vista_contrassegni
        vista_contrassegni.mostra()
    else:
        prenotazioni_main()


main()
