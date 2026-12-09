"""Chiamate a Google (Calendar, Drive) che resistono alle linee cadute.

Il cruscotto tiene aperto il collegamento con Google per tutta la giornata. Dopo qualche minuto di pausa la rete,
Windows o Google chiudono la linea senza avvisare: la prima richiesta successiva falliva con errori come
"ConnectionAbortedError: [WinError 10053] Connessione interrotta dal software del computer host" e il cruscotto
"si piantava" dopo una modifica (Ed, 9/12/2026). Qui ogni richiesta, se la linea è caduta, si ricollega da capo e
riprova, in silenzio.
"""
from __future__ import annotations

import errno
import http.client
import socket
import ssl
import time
from typing import Any, Callable

TENTATIVI = 3            # prima prova + 2 ripetizioni con un collegamento nuovo
PAUSA = 0.6              # secondi, moltiplicati per il numero del tentativo
RIPROVE_GOOGLE = 2       # ripetizioni di googleapiclient per errori 429/5xx (con attesa crescente)


def errori_linea() -> tuple[type[BaseException], ...]:
    """Errori di rete (linea chiusa, interrotta, scaduta), non risposte di Google come 403 o 404."""
    errori: list[type[BaseException]] = [ConnectionError, TimeoutError, socket.timeout, ssl.SSLError,
                                         http.client.HTTPException]
    try:
        import httplib2
        errori.append(httplib2.HttpLib2Error)
    except ImportError:   # pragma: no cover
        pass
    return tuple(errori)


def e_linea_caduta(errore: BaseException) -> bool:
    if isinstance(errore, errori_linea()):
        return True
    # Alcune interruzioni arrivano come OSError generico: su Windows con il codice WinError (10038 linea già
    # chiusa, 10053 interrotta dal computer, 10054 chiusa da Google, 10057/10058 non collegata, 10060 scaduta)
    if not isinstance(errore, OSError):
        return False
    return (getattr(errore, "winerror", None) in (10038, 10053, 10054, 10057, 10058, 10060)
            or errore.errno in (errno.EBADF, errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED, errno.ETIMEDOUT,
                                errno.ENOTCONN))


def esegui(cliente: Any, richiesta: Callable[[Any], Any], attendi: Callable[[float], None] = time.sleep):
    """Esegue `richiesta(cliente._api)` e ne restituisce il risultato. Se la linea è caduta chiede a
    `cliente.ricollega()` un collegamento nuovo e riprova (fino a TENTATIVI volte); gli altri errori passano."""
    for tentativo in range(1, TENTATIVI + 1):
        try:
            return richiesta(cliente._api).execute(num_retries=RIPROVE_GOOGLE)
        except Exception as errore:  # noqa: BLE001
            if tentativo == TENTATIVI or not e_linea_caduta(errore):
                raise
            attendi(PAUSA * tentativo)
            cliente.ricollega()
