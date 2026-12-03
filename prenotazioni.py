"""
Prenotazioni Alpes d'OC – logica del cruscotto.

Il "database" è Google Calendar: ogni alloggio ha il suo calendario e ogni prenotazione è un evento
giornata intera. Lo stato della prenotazione è salvato nell'evento stesso:

  in_attesa  → evento "provvisorio" (tentative). Arriva dal sito, da agriturismo.it o da YesAlps.
               Blocca le date sui portali se `blocca_richieste = true`.
  confermata → evento normale. Blocca le date ovunque.
  rifiutata  → evento "Disponibile" (trasparente) con titolo [RIFIUTATA]/[ANNULLATA]: resta come
               storico ma non blocca nulla e la sincronizzazione non lo ricrea.

Il cruscotto (cruscotto.py) e la sincronizzazione (sync_calendari.py) usano entrambi queste funzioni.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass
from urllib.parse import quote

from sync_calendari import (ORIGINE_AGRI, ORIGINE_GOOGLE, ORIGINE_YESALPS, STATO_CONFERMATA,
                            STATO_IN_ATTESA, STATO_RIFIUTATA, UN_GIORNO, da_evento_google, stato_evento)

log = logging.getLogger("sync.prenotazioni")

ORIGINE_CRUSCOTTO = "cruscotto"
PREFISSI = ("[RICHIESTA]", "[DA CONFERMARE]", "[CONFERMATA]", "[RIFIUTATA]", "[ANNULLATA]")
NOMI_ORIGINE = {ORIGINE_AGRI: "agriturismo.it", ORIGINE_YESALPS: "YesAlps",
                ORIGINE_CRUSCOTTO: "Cruscotto", "sito": "Sito web", ORIGINE_GOOGLE: "Google Calendar"}
COLORE = {ORIGINE_AGRI: "6", ORIGINE_YESALPS: "9"}       # arancione, blu


@dataclass
class Voce:
    """Una prenotazione come la mostra il cruscotto."""
    alloggio: str
    calendario: str
    evento: dict
    inizio: dt.date
    fine: dt.date
    stato: str
    origine: str                     # chiave di NOMI_ORIGINE
    titolo: str
    ospite: str = ""
    email: str = ""
    telefono: str = ""
    ospiti: str = ""
    prezzo: str = ""
    note: str = ""
    conflitto: bool = False          # si sovrappone a un'altra prenotazione attiva dello stesso alloggio

    @property
    def notti(self) -> int:
        return (self.fine - self.inizio).days

    @property
    def origine_leggibile(self) -> str:
        return NOMI_ORIGINE.get(self.origine, self.origine)


# --------------------------------------------------------------------------- #
# Lettura
# --------------------------------------------------------------------------- #
def titolo_pulito(titolo: str) -> str:
    titolo = titolo.strip()
    cambiato = True
    while cambiato:
        cambiato = False
        for prefisso in PREFISSI:
            if titolo.upper().startswith(prefisso):
                titolo, cambiato = titolo[len(prefisso):].strip(), True
    return titolo


def origine_evento(evento: dict) -> str:
    privato = evento.get("extendedProperties", {}).get("private", {})
    if privato.get("sync_source"):
        return privato["sync_source"]
    creatore = evento.get("creator", {}).get("email", "")
    if creatore.endswith("gserviceaccount.com") or evento.get("summary", "").upper().startswith("[RICHIESTA]"):
        return "sito"
    return ORIGINE_GOOGLE


def _campo(descrizione: str, *etichette: str) -> str:
    for etichetta in etichette:
        trovato = re.search(rf"^\s*{etichetta}\s*:\s*(.+)$", descrizione, re.IGNORECASE | re.MULTILINE)
        if trovato:
            return trovato.group(1).strip()
    return ""


def voce_da_evento(alloggio: dict, evento: dict, tz) -> Voce | None:
    p = da_evento_google(evento, tz)
    if p is None:
        return None
    descrizione = evento.get("description", "") or ""
    titolo = titolo_pulito(evento.get("summary", ""))
    ospite = _campo(descrizione, "Nome", "Ospite")
    if not ospite:
        ospite = titolo.split(" - ", 1)[-1] if " - " in titolo else titolo
    return Voce(
        alloggio=alloggio["nome"], calendario=alloggio["google_calendar_id"], evento=evento,
        inizio=p.inizio, fine=p.fine, stato=p.stato, origine=origine_evento(evento), titolo=titolo,
        ospite=ospite, email=_campo(descrizione, "Email", "E-mail"), telefono=_campo(descrizione, "Telefono", "Tel"),
        ospiti=_campo(descrizione, "Ospiti"), prezzo=_campo(descrizione, "Prezzo"), note=_campo(descrizione, "Note"),
    )


def segna_conflitti(voci: list[Voce]) -> None:
    """Segna le prenotazioni attive che si sovrappongono nello stesso alloggio."""
    attive = [v for v in voci if v.stato != STATO_RIFIUTATA]
    for i, a in enumerate(attive):
        for b in attive[i + 1:]:
            if a.alloggio == b.alloggio and a.inizio < b.fine and b.inizio < a.fine:
                a.conflitto = b.conflitto = True


def elenca(google, config: dict, da: dt.date, a: dt.date, tz) -> tuple[list[Voce], list[str]]:
    """Tutte le prenotazioni di tutti gli alloggi tra `da` e `a`. Restituisce (voci, errori)."""
    voci: list[Voce] = []
    errori: list[str] = []
    for alloggio in config["alloggi"]:
        try:
            eventi = google.elenca(alloggio["google_calendar_id"], da, a)
        except Exception as errore:  # noqa: BLE001
            errori.append(f"{alloggio['nome']}: calendario non leggibile ({errore})")
            continue
        voci += [v for ev in eventi if (v := voce_da_evento(alloggio, ev, tz))]
    segna_conflitti(voci)
    voci.sort(key=lambda v: (v.inizio, v.alloggio))
    return voci, errori


def libero(google, alloggio: dict, inizio: dt.date, fine: dt.date, tz, escludi_id: str | None = None) -> list[Voce]:
    """Prenotazioni attive (confermate o in attesa) che occupano l'alloggio in quel periodo."""
    eventi = google.elenca(alloggio["google_calendar_id"], inizio - UN_GIORNO, fine + UN_GIORNO)
    occupanti = []
    for ev in eventi:
        v = voce_da_evento(alloggio, ev, tz)
        if v and v.stato != STATO_RIFIUTATA and ev.get("id") != escludi_id and v.inizio < fine and inizio < v.fine:
            occupanti.append(v)
    return occupanti


# --------------------------------------------------------------------------- #
# Azioni del cruscotto
# --------------------------------------------------------------------------- #
def _privato(evento: dict, **valori: str) -> dict:
    privato = dict(evento.get("extendedProperties", {}).get("private", {}))
    privato.update(valori)
    return {"private": privato}


def conferma(google, voce: Voce) -> dict:
    corpo = {
        "status": "confirmed",
        "transparency": "opaque",
        "summary": f"[CONFERMATA] {voce.titolo}",
        "extendedProperties": _privato(voce.evento, sync_stato=STATO_CONFERMATA),
    }
    return google.aggiorna(voce.calendario, voce.evento["id"], corpo)


def rifiuta(google, voce: Voce, annullata: bool = False) -> dict:
    """Rifiuta una richiesta (o annulla una prenotazione confermata): le date tornano libere."""
    corpo = {
        "status": "confirmed",
        "transparency": "transparent",
        "colorId": "8",
        "summary": f"{'[ANNULLATA]' if annullata else '[RIFIUTATA]'} {voce.titolo}",
        "extendedProperties": _privato(voce.evento, sync_stato=STATO_RIFIUTATA),
    }
    return google.aggiorna(voce.calendario, voce.evento["id"], corpo)


def descrizione_prenotazione(nome: str, email: str = "", telefono: str = "", ospiti: int | str = "",
                             prezzo: str = "", note: str = "", intestazione: str = "Prenotazione") -> str:
    righe = [intestazione, "OSPITE", f"Nome: {nome}"]
    righe += [f"Email: {email}"] if email else []
    righe += [f"Telefono: {telefono}"] if telefono else []
    righe += ["DETTAGLI"]
    righe += [f"Ospiti: {ospiti}"] if ospiti else []
    righe += [f"Prezzo: {prezzo}"] if prezzo else []
    righe += [f"\nNote: {note}"] if note else []
    return "\n".join(righe)


def nuova(google, alloggio: dict, inizio: dt.date, fine: dt.date, nome: str, email: str = "",
          telefono: str = "", ospiti: int | str = "", prezzo: str = "", note: str = "",
          confermata: bool = True) -> dict:
    if fine <= inizio:
        raise ValueError("La partenza deve essere dopo l'arrivo.")
    stato = STATO_CONFERMATA if confermata else STATO_IN_ATTESA
    corpo = {
        "summary": f"{'[CONFERMATA]' if confermata else '[DA CONFERMARE]'} {alloggio['nome']} - {nome}",
        "description": descrizione_prenotazione(nome, email, telefono, ospiti, prezzo, note,
                                                "Prenotazione inserita dal cruscotto"),
        "start": {"date": inizio.isoformat()},
        "end": {"date": fine.isoformat()},
        "status": "confirmed" if confermata else "tentative",
        "transparency": "opaque",
        "extendedProperties": {"private": {"sync_source": ORIGINE_CRUSCOTTO, "sync_stato": stato}},
    }
    return google.crea(alloggio["google_calendar_id"], corpo)


def link_email(voce: Voce, confermata: bool, struttura: str = "Alpes d'OC") -> str:
    """Link mailto: con un messaggio già scritto per l'ospite (si apre nel programma di posta)."""
    if not voce.email:
        return ""
    periodo = f"dal {voce.inizio:%d/%m/%Y} al {voce.fine:%d/%m/%Y}"
    nome = voce.ospite.split()[0].title() if voce.ospite else ""
    if confermata:
        oggetto = f"{struttura} – prenotazione confermata"
        testo = (f"Gentile {nome},\n\nsiamo lieti di confermare la sua prenotazione per {voce.alloggio} "
                 f"{periodo}.\n\nA presto!\n{struttura}")
    else:
        oggetto = f"{struttura} – la sua richiesta di prenotazione"
        testo = (f"Gentile {nome},\n\nla ringraziamo per la richiesta per {voce.alloggio} {periodo}. "
                 f"Purtroppo l'alloggio non è disponibile per queste date.\n\nCordiali saluti,\n{struttura}")
    return f"mailto:{quote(voce.email)}?subject={quote(oggetto)}&body={quote(testo)}"


# --------------------------------------------------------------------------- #
# Importazione da YesAlps (chiamata dalla sincronizzazione)
# --------------------------------------------------------------------------- #
def scegli_alloggio(google, config: dict, richiesta, tz) -> tuple[dict | None, bool]:
    """Alloggio per una richiesta YesAlps: (alloggio, libero?). Prende il primo libero della tipologia."""
    candidati = [a for a in config["alloggi"] if a.get("yesalps")
                 and a.get("yesalps_codice_categoria") == richiesta.categoria
                 and (not richiesta.camera or not a.get("yesalps_codice_camera")
                      or a.get("yesalps_codice_camera") == richiesta.camera)]
    for alloggio in candidati:
        if not libero(google, alloggio, richiesta.inizio, richiesta.fine, tz):
            return alloggio, True
    return (candidati[0], False) if candidati else (None, False)


def corpo_da_yesalps(richiesta, alloggio: dict) -> dict:
    tipo = "Prenotazione" if richiesta.stato.lower() == "reserved" else "Richiesta di prenotazione"
    return {
        "summary": f"[DA CONFERMARE] YesAlps – {alloggio['nome']} - {richiesta.nome or 'Ospite'}",
        "description": descrizione_prenotazione(
            richiesta.nome, richiesta.email, richiesta.telefono, richiesta.ospiti or "", "", richiesta.note,
            f"{tipo} da YesAlps\nRiferimento YesAlps: {richiesta.id_yesalps}"),
        "start": {"date": richiesta.inizio.isoformat()},
        "end": {"date": richiesta.fine.isoformat()},
        "status": "tentative",
        "transparency": "opaque",
        "colorId": COLORE[ORIGINE_YESALPS],
        "extendedProperties": {"private": {"sync_source": ORIGINE_YESALPS, "sync_uid": richiesta.uid,
                                           "sync_res": richiesta.id_yesalps, "sync_stato": STATO_IN_ATTESA}},
    }


def importa_da_yesalps(google, config: dict, richieste: list, tz, dry_run: bool = False) -> tuple[list[str], list[str], list]:
    """Registra in Google le richieste lette da YesAlps.

    Restituisce (messaggi, errori, richieste_registrate): solo le registrate vanno confermate come
    ricevute a YesAlps, così quelle non registrate vengono riproposte alla prossima esecuzione.
    """
    messaggi: list[str] = []
    errori: list[str] = []
    registrate = []
    calendari = [a["google_calendar_id"] for a in config["alloggi"] if a.get("yesalps")]
    for r in richieste:
        try:
            esistenti = [(cal, ev) for cal in calendari for ev in google.cerca(cal, "sync_res", r.id_yesalps)]
            if not r.categoria and not r.camera and not esistenti:
                # Richiesta alla struttura senza alloggio (es. preventivo per un gruppo): non si sa quale
                # calendario bloccare, quindi solo un avviso (senza dati dell'ospite) e conferma di ricezione.
                # L'alloggio lo sceglie Ed quando risponde dal portale.
                periodo = f"{r.inizio:%d/%m/%Y} → {r.fine:%d/%m/%Y}"
                if r.annullata:
                    messaggi.append(f"❌ YesAlps: richiesta {periodo} ritirata dall'ospite")
                else:
                    tipo = "prenotazione" if r.stato.lower() == "reserved" else "richiesta di disponibilità"
                    notti = (r.fine - r.inizio).days
                    messaggi.append(f"📩 YesAlps: nuova {tipo} {periodo} ({notti} notti, {r.ospiti} ospiti), "
                                    "alloggio non indicato: rispondi dal portale YesAlps")
                registrate.append(r)
                continue
            if r.annullata:
                for cal, ev in esistenti:
                    if not dry_run:
                        google.elimina(cal, ev["id"])
                    messaggi.append(f"❌ YesAlps: prenotazione {r.id_yesalps} annullata dall'ospite "
                                    f"({titolo_pulito(ev.get('summary', ''))})")
                registrate.append(r)
                continue
            if any(ev.get("extendedProperties", {}).get("private", {}).get("sync_uid") == r.uid
                   for _, ev in esistenti):
                registrate.append(r)       # già registrata (es. conferma di ricezione non arrivata)
                continue
            alloggio, era_libero = scegli_alloggio(google, config, r, tz)
            if alloggio is None:
                errori.append(f"⚠️ YesAlps: prenotazione {r.id_yesalps} per la tipologia '{r.categoria}' "
                              "che non corrisponde a nessun alloggio in configurazione.")
                continue
            if not dry_run:
                google.crea(alloggio["google_calendar_id"], corpo_da_yesalps(r, alloggio))
            avviso = "" if era_libero else " ⚠️ DATE GIÀ OCCUPATE: controlla nel cruscotto"
            messaggi.append(f"🕓 {alloggio['nome']}: nuova richiesta da YesAlps "
                            f"{r.inizio:%d/%m/%Y} → {r.fine:%d/%m/%Y} ({r.nome}) – da confermare{avviso}")
            registrate.append(r)
        except Exception as errore:  # noqa: BLE001
            errori.append(f"⚠️ YesAlps: prenotazione {r.id_yesalps} non registrata ({errore}).")
    return messaggi, errori, registrate
