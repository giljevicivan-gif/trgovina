# -*- coding: utf-8 -*-
"""Test modula Stara računala (mreza.py): uparivanje, zaštita zahtjeva iz mreže i
oznaka naplatnog uređaja po računalu u fiskalnom broju.

Pokretanje (iz mape programa):  python -m unittest discover -s testovi -v
Radi na privremenoj bazi, ne dira trgovina.db ni certifikat.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import baza  # noqa: E402
import fiskal  # noqa: E402
import kasa  # noqa: E402
import mreza  # noqa: E402
import postavke  # noqa: E402


class _H:
    """Najmanji zamjenski HTTP zahtjev: IP klijenta i zaglavlja."""

    def __init__(self, ip, host="192.168.1.10:8790", cookie="", origin=""):
        self.client_address = (ip, 50000)
        self.headers = {"Host": host, "Cookie": cookie, "Origin": origin}


class Uparivanje(unittest.TestCase):
    def setUp(self):
        self.con = baza.spoji(os.path.join(tempfile.mkdtemp(), "t.db"))
        postavke.spremi(self.con, {"stara_racunala": True})
        mreza.ucitaj(self.con)
        mreza._krivi["n"] = 0
        mreza.SLUSA.update(mreza=True, port=8790)

    def tearDown(self):
        mreza.SLUSA.update(mreza=False, port=0)
        self.con.close()

    def _upari(self, naziv="Blagajna 1"):
        kod = mreza.stanje(self.con)["kod"]
        token, greska = mreza.spoji(self.con, ("kod=%s&naziv=%s" % (kod, naziv)).encode())
        self.assertIsNone(greska)
        return token

    def test_neupareno_vidi_samo_spoji(self):
        h = _H("192.168.1.20")
        self.assertTrue(mreza.odbij_udaljeni(h, False, "/"))
        self.assertTrue(mreza.odbij_udaljeni(h, False, "/api/pocetak"))
        self.assertFalse(mreza.odbij_udaljeni(h, False, "/spoji"))

    def test_upareno_radi_i_kod_se_mijenja(self):
        kod = mreza.stanje(self.con)["kod"]
        token = self._upari()
        h = _H("192.168.1.20", cookie="%s=%s" % (mreza.KOLACIC, token))
        self.assertFalse(mreza.odbij_udaljeni(h, False, "/api/pocetak"))
        self.assertEqual(mreza.za_pocetak(h)["naziv"], "Blagajna 1")
        self.assertNotEqual(mreza.stanje(self.con)["kod"], kod)
        _, greska = mreza.spoji(self.con, ("kod=%s&naziv=X" % kod).encode())
        self.assertEqual(greska, "Krivi kod.")
        # u bazi samo sažetak, ne token
        self.assertFalse(self.con.execute("SELECT 1 FROM mreza_terminali WHERE token_hash = ?", (token,)).fetchone())

    def test_samo_na_serveru_i_tudji_host_origin(self):
        c = "%s=%s" % (mreza.KOLACIC, self._upari())
        for put in ("/zatvori", "/api/mreza", "/api/postavke/nadogradnja"):
            self.assertTrue(mreza.odbij_udaljeni(_H("192.168.1.20", cookie=c), True, put), put)
        self.assertTrue(mreza.odbij_udaljeni(_H("192.168.1.20", host="zlo.com:8790", cookie=c), False, "/"))
        self.assertTrue(mreza.odbij_udaljeni(_H("192.168.1.20", cookie=c, origin="http://zlo.com"), True, "/api/naplati"))
        self.assertFalse(mreza.odbij_udaljeni(_H("192.168.1.20", cookie=c, origin="http://192.168.1.10:8790"),
                                              True, "/api/naplati"))

    def test_ugasen_modul_ili_ne_slusa(self):
        c = "%s=%s" % (mreza.KOLACIC, self._upari())
        mreza.SLUSA["mreza"] = False
        self.assertTrue(mreza.odbij_udaljeni(_H("192.168.1.20", cookie=c), False, "/"))
        postavke.spremi(self.con, {"stara_racunala": False})
        self.assertEqual(mreza.adresa_slusanja(self.con), "127.0.0.1")

    def test_zakljucavanje_poslije_krivih_kodova(self):
        for _ in range(mreza.MAX_KRIVIH):
            mreza.spoji(self.con, b"kod=000000&naziv=X")
        kod = mreza.stanje(self.con)["kod"]
        _, greska = mreza.spoji(self.con, ("kod=%s&naziv=X" % kod).encode())
        self.assertIn("Previše", greska)
        mreza.akcija(self.con, {"akcija": "novi_kod"})
        self._upari()

    def test_odspajanje(self):
        token = self._upari()
        tid = mreza.stanje(self.con)["terminali"][0]["id"]
        mreza.akcija(self.con, {"akcija": "obrisi", "id": tid})
        h = _H("192.168.1.20", cookie="%s=%s" % (mreza.KOLACIC, token))
        self.assertTrue(mreza.odbij_udaljeni(h, False, "/"))

    def test_lokalno_nije_terminal(self):
        self.assertTrue(mreza.je_lokalni(_H("127.0.0.1")))
        self.assertTrue(mreza.je_lokalni(_H("::ffff:127.0.0.1")))
        self.assertFalse(mreza.je_lokalni(_H("192.168.1.20")))
        self.assertIsNone(mreza.za_pocetak(_H("127.0.0.1")))


class UredjajPoRacunalu(unittest.TestCase):
    """Svaka blagajna sa svojom oznakom naplatnog uređaja dobiva svoj niz fiskalnih brojeva."""

    def test_vlastiti_niz_brojeva(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        con = baza.spoji(os.path.join(tempfile.mkdtemp(), "t.db"))
        fiskal.pripremi(con)
        with con:
            con.execute("INSERT INTO nacini_placanja (id, naziv) VALUES (1, 'Gotovina')")
            con.execute("INSERT INTO artikli (id, sifra, naziv, jm, cijena, pdv_stopa) VALUES (1, '1', 'A', 'Kom', 199, 25.0)")
        pst = dict(fiskal.sve_postavke(con), oib="12345678903", prostor="P1", uredjaj="1")
        with mock.patch.object(fiskal, "spreman", return_value=pst), \
                mock.patch.object(fiskal, "_ucitaj", return_value=(key, None)):
            for ur in ("", "2", "", "2", "2"):
                kasa.naplati(con, {"stavke": [{"artikl_id": 1, "kolicina": 1}], "nacin_placanja_id": 1},
                             lambda c, i, ur=ur: fiskal.pri_naplati(c, i, "", "", ur))
            with self.assertRaises(fiskal.Greska):
                kasa.naplati(con, {"stavke": [{"artikl_id": 1, "kolicina": 1}], "nacin_placanja_id": 1},
                             lambda c, i: fiskal.pri_naplati(c, i, "", "", "02"))
        nizovi = [tuple(r) for r in con.execute("SELECT uredjaj, broj FROM fiskal_racuni ORDER BY racun_id")]
        self.assertEqual(nizovi, [("1", 1), ("2", 1), ("1", 2), ("2", 2), ("2", 3)])
        con.close()


if __name__ == "__main__":
    unittest.main()
