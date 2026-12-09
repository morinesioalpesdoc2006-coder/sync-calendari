"""Test del ricollegamento automatico a Google quando la linea è caduta (rete_google.py)."""
import unittest

import rete_google


class Richiesta:
    def __init__(self, cliente):
        self.cliente = cliente

    def execute(self, num_retries=0):
        self.cliente.chiamate += 1
        if self.cliente.errori:
            raise self.cliente.errori.pop(0)
        return {"ok": self.cliente.collegamento}


class Cliente:
    def __init__(self, errori):
        self.errori = list(errori)
        self.chiamate = 0
        self.collegamento = 1
        self._api = object()

    def ricollega(self):
        self.collegamento += 1


def esegui(cliente):
    return rete_google.esegui(cliente, lambda api: Richiesta(cliente), attendi=lambda s: None)


class TestRicollega(unittest.TestCase):
    def test_linea_chiusa_da_windows_si_ricollega_e_riprova(self):
        errore = ConnectionAbortedError(10053, "Connessione interrotta dal software del computer host")
        cliente = Cliente([errore])
        self.assertEqual(esegui(cliente), {"ok": 2})          # seconda prova, con un collegamento nuovo
        self.assertEqual(cliente.chiamate, 2)

    def test_dopo_tre_cadute_lerrore_arriva(self):
        cliente = Cliente([ConnectionResetError()] * 3)
        with self.assertRaises(ConnectionResetError):
            esegui(cliente)
        self.assertEqual(cliente.chiamate, rete_google.TENTATIVI)

    def test_gli_altri_errori_non_si_ripetono(self):
        cliente = Cliente([ValueError("403 permesso negato")])
        with self.assertRaises(ValueError):
            esegui(cliente)
        self.assertEqual((cliente.chiamate, cliente.collegamento), (1, 1))

    def test_oserror_di_windows_con_codice(self):
        errore = OSError()
        errore.winerror = 10054
        self.assertTrue(rete_google.e_linea_caduta(errore))
        self.assertFalse(rete_google.e_linea_caduta(FileNotFoundError("x")))


if __name__ == "__main__":
    unittest.main()
