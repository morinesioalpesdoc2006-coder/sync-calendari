"""
Prenotazioni Alpes d'OC – logica del cruscotto.

Il "database" è Google Calendar: ogni alloggio ha il suo calendario e ogni prenotazione è un evento
giornata intera. Lo stato della prenotazione è salvato nell'evento stesso:

  in_attesa  → evento "provvisorio" (tentative). Arriva dal sito, da agriturismo.it o da YesAlps.
               Blocca le date sui portali se `blocca_richieste = true`.
  confermata → evento normale. Blocca le date ovunque.
  rifiutata  → evento con titolo [RIFIUTATA]/[ANNULLATA], spostato nel calendario d'archivio
               (`generale.calendario_archivio`): esce dal calendario dell'alloggio, così anche il sito
               (che conta come occupato qualunque evento dell'alloggio) torna a mostrare le date libere.
               Resta come storico e la sincronizzazione non lo ricrea. Senza archivio configurato resta
               nell'alloggio come evento trasparente (vecchio comportamento: il sito non lo libera).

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
PREFISSI = ("[RICHIESTA]", "[DA CONFERMARE]", "[CONFERMATA]", "[RIFIUTATA]", "[ANNULLATA]",
            "[DA ASSEGNARE]", "[ASSEGNATA]", "[SCARTATA]", "[RITIRATA]")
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


def _note(descrizione: str) -> str:
    """Le note sono l'ultima voce della descrizione e possono essere su più righe (es. quelle di YesAlps)."""
    trovato = re.search(r"^\s*Note\s*:\s*(.+)", descrizione, re.IGNORECASE | re.MULTILINE | re.DOTALL)
    return trovato.group(1).strip() if trovato else ""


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
        ospiti=_campo(descrizione, "Ospiti"), prezzo=_campo(descrizione, "Prezzo"), note=_note(descrizione),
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


def calendario_archivio(config: dict) -> str:
    """Calendario dove finiscono le richieste rifiutate e le prenotazioni annullate ("" se non configurato)."""
    return (config.get("generale", {}) or {}).get("calendario_archivio", "") or ""


def rifiuta(google, voce: Voce, annullata: bool = False, archivio: str = "") -> dict:
    """Rifiuta una richiesta (o annulla una prenotazione confermata): le date tornano libere ovunque.

    Con `archivio`: l'evento viene ricreato lì (con l'alloggio di provenienza) e cancellato dall'alloggio.
    Prima si crea la copia, poi si cancella l'originale: se qualcosa va storto non si perde nulla.
    """
    corpo = {
        "status": "confirmed",
        "transparency": "transparent",
        "colorId": "8",
        "summary": f"{'[ANNULLATA]' if annullata else '[RIFIUTATA]'} {voce.titolo}",
        "extendedProperties": _privato(voce.evento, sync_stato=STATO_RIFIUTATA, sync_alloggio=voce.alloggio),
    }
    if not archivio:
        return google.aggiorna(voce.calendario, voce.evento["id"], corpo)
    copia = {k: voce.evento[k] for k in ("description", "start", "end") if k in voce.evento}
    # Nel calendario d'archivio il titolo deve dire di che alloggio era.
    copia["summary"] = corpo["summary"] + ("" if voce.alloggio in voce.titolo else f" ({voce.alloggio})")
    archiviato = google.crea(archivio, dict(copia, **{k: v for k, v in corpo.items() if k != "summary"}))
    google.elimina(voce.calendario, voce.evento["id"])
    return archiviato


def archiviate(google, config: dict, da: dt.date, a: dt.date, tz) -> list[Voce]:
    """Richieste rifiutate e prenotazioni annullate finite nell'archivio, come voci del loro alloggio."""
    cal = calendario_archivio(config)
    if not cal:
        return []
    voci = []
    for ev in google.elenca(cal, da, a):
        alloggio = ev.get("extendedProperties", {}).get("private", {}).get("sync_alloggio", "Archivio")
        if v := voce_da_evento({"nome": alloggio, "google_calendar_id": cal}, ev, tz):
            coda = f" ({alloggio})"                                    # aggiunta da rifiuta()
            v.titolo = v.titolo.removesuffix(coda)
            v.ospite = v.ospite.removesuffix(coda)
            voci.append(v)
    return voci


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


def messaggio_ospite(voce: Voce, confermata: bool, struttura: str = "Alpes d'OC") -> tuple[str, str]:
    """(oggetto, testo) del messaggio già pronto per l'ospite: conferma o risposta negativa."""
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
    return oggetto, testo


def link_email(voce: Voce, confermata: bool, struttura: str = "Alpes d'OC") -> str:
    """Link mailto: con un messaggio già scritto per l'ospite (si apre nel programma di posta)."""
    if not voce.email:
        return ""
    oggetto, testo = messaggio_ospite(voce, confermata, struttura)
    return f"mailto:{quote(voce.email)}?subject={quote(oggetto)}&body={quote(testo)}"


def numero_whatsapp(telefono: str) -> str:
    """Numero nel formato di wa.me (solo cifre, con prefisso internazionale; italiano se manca)."""
    cifre = re.sub(r"\D", "", telefono or "")
    if (telefono or "").strip().startswith("00"):
        cifre = cifre[2:]
    elif len(cifre) in (9, 10) and cifre[0] in "03":      # cellulare o fisso italiano senza prefisso
        cifre = "39" + cifre
    return cifre if len(cifre) >= 8 else ""


def link_whatsapp(voce: Voce, confermata: bool, struttura: str = "Alpes d'OC") -> str:
    """Link WhatsApp all'ospite con lo stesso messaggio dell'email ("" se manca il telefono)."""
    numero = numero_whatsapp(voce.telefono)
    if not numero:
        return ""
    return f"https://wa.me/{numero}?text={quote(messaggio_ospite(voce, confermata, struttura)[1])}"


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


def calendario_richieste(config: dict) -> str:
    """Calendario delle richieste YesAlps senza alloggio ("" se non configurato)."""
    return (config.get("yesalps", {}) or {}).get("calendario_richieste", "") or ""


def corpo_richiesta_generica(richiesta) -> dict:
    """Evento per una richiesta YesAlps senza alloggio: aspetta che Ed scelga gli alloggi dal cruscotto."""
    tipo = "Prenotazione" if richiesta.stato.lower() == "reserved" else "Richiesta di disponibilità"
    return {
        "summary": f"[DA ASSEGNARE] YesAlps - {richiesta.nome or 'Ospite'}",
        "description": descrizione_prenotazione(
            richiesta.nome or "Ospite", richiesta.email, richiesta.telefono, richiesta.ospiti or "", "",
            richiesta.note, f"{tipo} da YesAlps (alloggio non indicato)\nRiferimento YesAlps: {richiesta.id_yesalps}"),
        "start": {"date": richiesta.inizio.isoformat()},
        "end": {"date": richiesta.fine.isoformat()},
        "status": "tentative",
        "transparency": "transparent",          # questo calendario non va sui portali: non deve segnare "occupato"
        "colorId": COLORE[ORIGINE_YESALPS],
        "extendedProperties": {"private": {"sync_source": ORIGINE_YESALPS, "sync_uid": richiesta.uid,
                                           "sync_res": richiesta.id_yesalps, "sync_stato": STATO_IN_ATTESA}},
    }


def importa_da_yesalps(google, config: dict, richieste: list, tz, dry_run: bool = False) -> tuple[list[str], list[str], list]:
    """Registra in Google le richieste lette da YesAlps.

    Con l'alloggio indicato: evento "da confermare" nel primo alloggio libero di quella tipologia.
    Senza alloggio (richieste generiche alla struttura): evento nel calendario `calendario_richieste`,
    da cui Ed sceglie gli alloggi nel cruscotto; se il calendario non è configurato, solo un avviso.

    Restituisce (messaggi, errori, richieste_registrate): solo le registrate vanno confermate come
    ricevute a YesAlps, così quelle non registrate vengono riproposte alla prossima esecuzione.
    I messaggi finiscono nel registro di GitHub Actions, che è pubblico: mai nomi o contatti degli ospiti.
    """
    messaggi: list[str] = []
    errori: list[str] = []
    registrate = []
    cal_richieste = calendario_richieste(config)
    calendari = [a["google_calendar_id"] for a in config["alloggi"] if a.get("yesalps")]
    calendari += [cal_richieste] if cal_richieste else []
    cal_archivio = calendario_archivio(config)
    calendari += [cal_archivio] if cal_archivio else []    # già rifiutate: non vanno ricreate
    nomi = {a["google_calendar_id"]: a["nome"] for a in config["alloggi"]}
    for r in richieste:
        try:
            periodo = f"{r.inizio:%d/%m/%Y} → {r.fine:%d/%m/%Y}"
            generica = not r.categoria and not r.camera
            esistenti = [(cal, ev) for cal in calendari for ev in google.cerca(cal, "sync_res", r.id_yesalps)]
            if r.annullata:
                for cal, ev in esistenti:
                    if cal == cal_archivio:
                        continue                   # già rifiutata o annullata da Ed
                    if cal == cal_richieste:
                        if not dry_run:
                            google.aggiorna(cal, ev["id"], {
                                "summary": f"[RITIRATA] {titolo_pulito(ev.get('summary', ''))}",
                                "extendedProperties": _privato(ev, sync_stato=STATO_RIFIUTATA)})
                        messaggi.append(f"❌ YesAlps: richiesta {periodo} ritirata dall'ospite")
                    else:
                        if not dry_run:
                            google.elimina(cal, ev["id"])
                        messaggi.append(f"❌ YesAlps: prenotazione {r.id_yesalps} annullata dall'ospite "
                                        f"({nomi.get(cal, 'alloggio')}, {periodo})")
                if not esistenti and generica:
                    messaggi.append(f"❌ YesAlps: richiesta {periodo} ritirata dall'ospite")
                registrate.append(r)
                continue
            if any(ev.get("extendedProperties", {}).get("private", {}).get("sync_uid") == r.uid
                   for _, ev in esistenti):
                registrate.append(r)       # già registrata (es. conferma di ricezione non arrivata)
                continue
            if generica:
                tipo = "prenotazione" if r.stato.lower() == "reserved" else "richiesta di disponibilità"
                dettagli = f"{periodo} ({(r.fine - r.inizio).days} notti, {r.ospiti} ospiti)"
                if cal_richieste:
                    if not dry_run:
                        google.crea(cal_richieste, corpo_richiesta_generica(r))
                    messaggi.append(f"📩 YesAlps: nuova {tipo} {dettagli}: scegli gli alloggi nel cruscotto")
                else:
                    messaggi.append(f"📩 YesAlps: nuova {tipo} {dettagli}, alloggio non indicato: "
                                    "rispondi dal portale YesAlps")
                registrate.append(r)
                continue
            alloggio, era_libero = scegli_alloggio(google, config, r, tz)
            if alloggio is None:
                errori.append(f"⚠️ YesAlps: prenotazione {r.id_yesalps} per la tipologia '{r.categoria}' "
                              "che non corrisponde a nessun alloggio in configurazione.")
                continue
            if not dry_run:
                google.crea(alloggio["google_calendar_id"], corpo_da_yesalps(r, alloggio))
            avviso = "" if era_libero else " ⚠️ DATE GIÀ OCCUPATE: controlla nel cruscotto"
            messaggi.append(f"🕓 {alloggio['nome']}: nuova richiesta da YesAlps {periodo} – da confermare{avviso}")
            registrate.append(r)
        except Exception as errore:  # noqa: BLE001
            errori.append(f"⚠️ YesAlps: prenotazione {r.id_yesalps} non registrata ({errore}).")
    return messaggi, errori, registrate


# --------------------------------------------------------------------------- #
# Richieste YesAlps senza alloggio (azioni del cruscotto)
# --------------------------------------------------------------------------- #
def richieste_da_assegnare(google, config: dict, da: dt.date, a: dt.date, tz) -> list[Voce]:
    """Richieste del calendario `calendario_richieste` ancora da assegnare (non scartate, non ritirate)."""
    cal = calendario_richieste(config)
    if not cal:
        return []
    contenitore = {"nome": "Richiesta YesAlps", "google_calendar_id": cal}
    voci = [v for ev in google.elenca(cal, da, a) if (v := voce_da_evento(contenitore, ev, tz))]
    return sorted((v for v in voci if v.stato == STATO_IN_ATTESA), key=lambda v: v.inizio)


def assegna(google, richiesta: Voce, alloggi: list[dict], confermata: bool) -> list[dict]:
    """Blocca le date della richiesta negli alloggi scelti e segna la richiesta come assegnata."""
    if not alloggi:
        raise ValueError("Scegli almeno un alloggio.")
    privato = richiesta.evento.get("extendedProperties", {}).get("private", {})
    riferimento = privato.get("sync_res", "")
    stato = STATO_CONFERMATA if confermata else STATO_IN_ATTESA
    creati = []
    for alloggio in alloggi:
        creati.append(google.crea(alloggio["google_calendar_id"], {
            "summary": f"{'[CONFERMATA]' if confermata else '[DA CONFERMARE]'} YesAlps – {alloggio['nome']} - "
                       f"{richiesta.ospite or 'Ospite'}",
            "description": richiesta.evento.get("description", ""),
            "start": {"date": richiesta.inizio.isoformat()},
            "end": {"date": richiesta.fine.isoformat()},
            "status": "confirmed" if confermata else "tentative",
            "transparency": "opaque",
            "colorId": COLORE[ORIGINE_YESALPS],
            "extendedProperties": {"private": {
                "sync_source": ORIGINE_YESALPS, "sync_res": riferimento,
                "sync_uid": f"{privato.get('sync_uid', riferimento)}@{alloggio['google_calendar_id']}",
                "sync_stato": stato}},
        }))
    google.aggiorna(richiesta.calendario, richiesta.evento["id"], {
        "summary": f"[ASSEGNATA] {richiesta.titolo} → {', '.join(a['nome'] for a in alloggi)}",
        "extendedProperties": _privato(richiesta.evento, sync_stato=STATO_CONFERMATA),
    })
    return creati


def scarta(google, richiesta: Voce) -> dict:
    """Richiesta non accettata: esce dalla lista, resta nel calendario come storico."""
    return google.aggiorna(richiesta.calendario, richiesta.evento["id"], {
        "summary": f"[SCARTATA] {richiesta.titolo}",
        "colorId": "8",
        "extendedProperties": _privato(richiesta.evento, sync_stato=STATO_RIFIUTATA),
    })
