"""
Tema grafico del cruscotto: colori e font definiti UNA SOLA VOLTA e riusati ovunque
(stile.py per le schermate, esporta.py per Excel e PDF, .streamlit/config.toml per Streamlit).

Colori e font sono quelli del sito www.alpesdoc.com (colore tema #3A2516, titoli in Playfair Display,
testi in Geist). Eccezione voluta: lo stato di una prenotazione o di un contrassegno, e le azioni di
conferma o cancellazione, usano i classici colori a semaforo (verde, ambra, rosso), e SOLO per quello.
Tutte le coppie testo/sfondo usate superano il contrasto 4,5:1 (test_tema.py lo controlla).
"""

COLORI: dict[str, str] = {
    # Identità Alpes d'OC (dal sito)
    "marrone": "#3A2516",       # colore tema del sito: titoli, testo, fascia in alto
    "prenotazioni": "#593F28",  # colore della sezione Prenotazioni e dei pulsanti principali
    "contrassegni": "#737153",  # colore della sezione Contrassegni (oliva scuro)
    "terra": "#5E5142",         # testo secondario
    "crema": "#F6F2EA",         # sfondo della pagina
    "crema_chiara": "#FAF8F5",  # sfondo di schede e campi
    "bianco": "#FFFFFF",
    "pietra": "#E4E0D8",        # bordi e divisori
    "sabbia": "#D0B796",        # evidenze tenui, bordi dei pulsanti secondari
    "oro": "#EED89B",           # dettagli su fondo marrone
    "festivo": "#7F7262",       # numeri del sabato e della domenica nel calendario
    # Semaforo: solo per stati e per le azioni Conferma / Cancella
    "verde": "#3B7A2A", "verde_chiaro": "#E3F1DF", "verde_scuro": "#1E4620",
    "ambra": "#E8A317", "ambra_chiaro": "#FFF1CC", "ambra_scuro": "#5C3D00",
    "rosso": "#A61B1B", "rosso_chiaro": "#FBE3E1", "rosso_scuro": "#7A1010",
    # Pulsante Modifica, tra Conferma e Rifiuta (richiesta di Ed, 7/12/2026): giallo ocra
    "ocra": "#D4A02A",
    # Un colore per alloggio (Ed, 10/12/2026: camere e appartamenti più facili da distinguere nel calendario).
    # Tinte lontane tra loro (verde, blu, viola, arancio, rosa, verde acqua, vinaccia, senape), tutte scure
    # abbastanza da reggere il nome scritto in bianco. Seguono l'ordine degli alloggi nella configurazione.
    "alloggio_1": "#3D6B1F",    # verde prato     – Regina delle Alpi
    "alloggio_2": "#1F5A99",    # blu             – Annalisa
    "alloggio_3": "#6B3A8C",    # viola           – Isotta
    "alloggio_4": "#A64B00",    # arancio         – Isabella
    "alloggio_5": "#B0226E",    # rosa fucsia     – Panorama
    "alloggio_6": "#00707A",    # verde acqua     – Anemone
    "alloggio_7": "#8C2F39",    # vinaccia        – Rododendro
    "alloggio_8": "#7A5C00",    # senape          – Bucaneve
    "alloggio_9": "#2B2B2B",    # antracite
    "alloggio_10": "#4A5560",   # ardesia
    # Marchio di WhatsApp (solo per il suo pulsante)
    "whatsapp": "#25D366", "whatsapp_scuro": "#0B3D1E",
}

FONT_TITOLI = "Playfair Display"
FONT_TESTO = "Geist"

# Coppie (testo, sfondo) che le schermate usano: devono restare leggibili.
COPPIE_LEGGIBILI = [
    ("marrone", "crema"), ("terra", "crema"), ("marrone", "crema_chiara"), ("terra", "bianco"),
    ("bianco", "prenotazioni"), ("bianco", "contrassegni"), ("crema", "marrone"), ("oro", "marrone"),
    ("bianco", "verde"), ("verde_scuro", "verde_chiaro"), ("marrone", "ambra"), ("ambra_scuro", "ambra_chiaro"),
    ("bianco", "rosso"), ("rosso_scuro", "rosso_chiaro"), ("rosso", "bianco"), ("prenotazioni", "bianco"),
    ("whatsapp_scuro", "whatsapp"),
    # Fasce della gradazione nei Contrassegni (dalla più chiara alla più scura)
    ("marrone", "pietra"), ("marrone", "sabbia"),
    # Calendario (sabato e domenica) e provenienza delle richieste
    ("festivo", "bianco"), ("marrone", "bianco"),
    ("marrone", "ocra"),
    # Barre del calendario: il nome dell'alloggio o dell'ospite in bianco sul colore dell'alloggio
    *[("bianco", f"alloggio_{i}") for i in range(1, 11)],
]

COLORI_ALLOGGI = [f"alloggio_{i}" for i in range(1, 11)]


def contrasto(testo: str, sfondo: str) -> float:
    """Rapporto di contrasto WCAG tra due colori del tema (per nome)."""
    def luminanza(esadecimale: str) -> float:
        canali = [int(esadecimale[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canali]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    chiaro, scuro = sorted((luminanza(COLORI[testo]), luminanza(COLORI[sfondo])), reverse=True)
    return (chiaro + 0.05) / (scuro + 0.05)
