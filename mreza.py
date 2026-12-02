# -*- coding: utf-8 -*-
"""
Stara računala (Windows XP) kao kase preko lokalne mreže (modul "stara_racunala").

Na XP-u ne radi ni novi Python ni fiskalizacija (od 1. 1. 2027. Porezna traži TLS 1.2+ i
RSA-SHA256). Zato kasa radi na JEDNOM novijem računalu u trgovini (server: Windows 10/11,
može i mali rabljeni PC), a staro računalo na blagajni samo otvori kasu u pregledniku
(Supermium, preglednik za XP) preko lokalne mreže: http://<IP servera>:<port>.
Potpis, slanje Poreznoj, baza i sigurnosne kopije ostaju na serveru.

Sigurnost:
- Dok je modul isključen, kasa sluša samo na 127.0.0.1 (kao dosad).
- Kad je uključen (i kasa ponovno pokrenuta), sluša na svim mrežnim karticama, ali računalo
  iz mreže vidi samo stranicu /spoji dok se ne upari: na serveru u Postavkama piše 6-znamenkasti
  kod, na starom računalu se upiše kod i naziv (npr. "Blagajna 1"). Upareno računalo dobije
  kolačić (kasa_terminal), na serveru se čuva samo SHA-256 sažetak. Kod se poslije svakog
  uparivanja mijenja; poslije 10 krivih kodova uparivanje je zaključano do novog koda.
- Upravljanje uparenim računalima, nadogradnja programa i gašenje kase rade samo na serveru.
- Radnici s PIN-om (modul "radnici") vrijede i na starim računalima.

Po računalu se može podesiti:
- ispis: "pisac" = kao na serveru (termalni pisač iz postavki modula, npr. mrežni pisač ili
  USB pisač utaknut u server), "preglednik" = obični prozor za ispis na starom računalu
  (pisač s XP driverom, ladica preko drivera pisača);
- oznaka naplatnog uređaja za fiskalizaciju (prazno = ista kao u postavkama fiskalizacije).
  Svaka blagajna treba svoju oznaku ako ih radi više istovremeno.
"""

import datetime as dt
import hashlib
import ipaddress
import re
import secrets
import socket
import threading
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

import postavke
from nabava import Greska

MODUL = "stara_racunala"
KOLACIC = "kasa_terminal"
MAX_KRIVIH = 10
ISPISI = ("pisac", "preglednik")

SHEMA = """
CREATE TABLE IF NOT EXISTS mreza_terminali (
    id         INTEGER PRIMARY KEY,
    naziv      TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    ispis      TEXT NOT NULL DEFAULT 'pisac',
    uredjaj    TEXT NOT NULL DEFAULT '',
    spojen     TEXT NOT NULL
);
"""

_brava = threading.Lock()
_terminali = {}       # token_hash -> dict retka
_vidjen = {}          # id -> (vrijeme, ip)  samo u memoriji, dok kasa radi
_krivi = {"n": 0}
SLUSA = {"mreza": False, "port": 0}   # postavlja kasa.main()


def pripremi(con):
    con.executescript(SHEMA)


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def ucitaj(con):
    pripremi(con)
    with _brava:
        _terminali.clear()
        for r in con.execute("SELECT * FROM mreza_terminali"):
            _terminali[r["token_hash"]] = dict(r)


def ukljucen(con):
    return postavke.ukljucen(con, MODUL)


def adresa_slusanja(con):
    """Na koju adresu kasa sluša: 0.0.0.0 (cijela lokalna mreža) samo uz uključen modul."""
    pripremi(con)
    return "0.0.0.0" if ukljucen(con) else "127.0.0.1"


# ---------------------------------------------------------------- tko šalje zahtjev

def je_lokalni(h):
    ip = h.client_address[0]
    if ip.startswith("::ffff:"):
        ip = ip[7:]
    return ip == "::1" or ip.startswith("127.")


def _token(h):
    c = SimpleCookie()
    try:
        c.load(h.headers.get("Cookie") or "")
    except Exception:
        return ""
    m = c.get(KOLACIC)
    return m.value if m else ""


def terminal(h):
    """Upareno staro računalo koje šalje zahtjev, ili None (server sam ili neupareno)."""
    if je_lokalni(h):
        return None
    t = _token(h)
    if not t:
        return None
    with _brava:
        r = _terminali.get(_hash(t))
        if r:
            _vidjen[r["id"]] = (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), h.client_address[0])
        return dict(r) if r else None


def _host_u_redu(host):
    """Host zaglavlje mora biti IP adresa ili ime ovog računala (zaštita od DNS rebindinga)."""
    host = (host or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):
        ime = host[1:].split("]", 1)[0]
    else:
        ime = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    try:
        ipaddress.ip_address(ime)
        return True
    except ValueError:
        pass
    moje = socket.gethostname().lower()
    return ime in (moje, moje + ".local", moje + ".lan", moje + ".home")


SAMO_NA_SERVERU = ("/zatvori", "/api/mreza", "/api/postavke/nadogradnja")


def odbij_udaljeni(h, post, put):
    """Zahtjev s drugog računala u mreži: True = odbij. /spoji smije bez uparivanja."""
    if not SLUSA["mreza"]:
        return True
    if not _host_u_redu(h.headers.get("Host")):
        return True
    if post:
        origin = (h.headers.get("Origin") or "").strip().lower()
        if origin and origin.split("://", 1)[-1] != (h.headers.get("Host") or "").strip().lower():
            return True
    if put == "/spoji":
        return False
    if any(put == p or put.startswith(p + "/") for p in SAMO_NA_SERVERU):
        return True
    return terminal(h) is None


# ---------------------------------------------------------------- uparivanje

def _kod(con):
    k = postavke.vrijednost(con, "mreza.kod")
    if not re.fullmatch(r"\d{6}", k or ""):
        k = "%06d" % secrets.randbelow(1000000)
        postavke.postavi(con, "mreza.kod", k)
    return k


def novi_kod(con):
    postavke.postavi(con, "mreza.kod", "%06d" % secrets.randbelow(1000000))
    _krivi["n"] = 0


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def stranica_spoji(poruka="", naziv=""):
    """Obični HTML obrazac bez JavaScripta: radi u svakom pregledniku."""
    return ("""<!DOCTYPE html><html lang="hr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Spajanje na kasu</title>
<style>body{font-family:Tahoma,Arial,sans-serif;background:#f4f4f0;margin:0;padding:40px 16px}
form{max-width:420px;margin:0 auto;background:#fff;border:1px solid #ccc;padding:20px 24px}
h1{font-size:22px;margin:0 0 12px}label{display:block;margin:12px 0 4px}
input{font-size:20px;width:100%%;padding:6px;box-sizing:border-box}
button{margin-top:16px;font-size:18px;padding:8px 20px}.g{color:#b00020;font-weight:bold}
p{color:#555;font-size:14px}</style></head><body>
<form method="post" action="/spoji"><h1>Spajanje na kasu</h1>
<p>Na računalu na kojem radi kasa otvorite <b>Postavke</b>, dio <b>Stara računala (Windows XP)</b>,
i ovdje upišite kod koji tamo piše.</p>%s
<label for="kod">Kod (6 brojki)</label><input id="kod" name="kod" inputmode="numeric" maxlength="6" autocomplete="off" autofocus>
<label for="naziv">Naziv ovog računala</label><input id="naziv" name="naziv" maxlength="40" value="%s" placeholder="npr. Blagajna 1">
<button type="submit">Spoji</button></form></body></html>"""
            % ('<p class="g">%s</p>' % _esc(poruka) if poruka else "", _esc(naziv or "")))


def spoji(con, tijelo):
    """POST /spoji (obrazac). Vraća (token, None) ili (None, poruka greške)."""
    p = {k: v[0] for k, v in parse_qs(tijelo.decode("utf-8", "replace")).items()}
    kod = (p.get("kod") or "").strip()
    naziv = re.sub(r"\s+", " ", (p.get("naziv") or "").strip())[:40]
    if not ukljucen(con):
        return None, "Na serveru je modul Stara računala isključen."
    if _krivi["n"] >= MAX_KRIVIH:
        return None, "Previše krivih kodova. Na serveru u Postavkama kliknite Novi kod."
    if not naziv:
        return None, "Upišite naziv ovog računala."
    if not secrets.compare_digest(kod, _kod(con)):
        _krivi["n"] += 1
        return None, "Krivi kod."
    token = secrets.token_urlsafe(32)
    with con:
        con.execute("INSERT INTO mreza_terminali (naziv, token_hash, spojen) VALUES (?, ?, ?)",
                    (naziv, _hash(token), dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
    novi_kod(con)  # kod vrijedi za jedno uparivanje
    ucitaj(con)
    return token, None


def kolacic(token):
    # bez Secure: u lokalnoj mreži je običan http; HttpOnly i SameSite=Strict kao prijava radnika
    return "%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=315360000" % (KOLACIC, token)


# ---------------------------------------------------------------- za kasu

def za_pocetak(h):
    """Što kasa u pregledniku treba znati o ovom računalu (None na serveru)."""
    t = terminal(h)
    if not t:
        return None
    return {"naziv": t["naziv"], "ispis": t["ispis"], "uredjaj": t["uredjaj"]}


def uredjaj(h):
    """Oznaka naplatnog uređaja za fiskalizaciju s ovog računala ('' = iz postavki fiskalizacije)."""
    t = terminal(h)
    return t["uredjaj"] if t else ""


# ---------------------------------------------------------------- Postavke (samo na serveru)

def _ip_adrese():
    ips = set()
    try:
        for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(a[4][0])
    except OSError:
        pass
    try:
        from inventura import lokalna_adresa
        ips.add(lokalna_adresa())
    except Exception:
        pass
    return sorted(i for i in ips if not i.startswith("127.") and not i.startswith("169.254."))


def stanje(con):
    pripremi(con)
    uk = ukljucen(con)
    port = SLUSA["port"]
    with _brava:
        vidjen = dict(_vidjen)
    terminali = []
    for r in con.execute("SELECT id, naziv, ispis, uredjaj, spojen FROM mreza_terminali ORDER BY id"):
        d = dict(r)
        v = vidjen.get(r["id"])
        d["zadnji"], d["ip"] = (v if v else ("", ""))
        terminali.append(d)
    return {"ukljucen": uk, "slusa": SLUSA["mreza"], "kod": _kod(con) if uk else "",
            "zakljucano": _krivi["n"] >= MAX_KRIVIH,
            "adrese": ["http://%s:%d" % (ip, port) for ip in _ip_adrese()] if port else [],
            "racunalo": socket.gethostname(), "port": port, "terminali": terminali}


def akcija(con, p):
    a = p.get("akcija")
    if a == "novi_kod":
        novi_kod(con)
    elif a in ("uredi", "obrisi"):
        try:
            tid = int(p.get("id"))
        except (TypeError, ValueError):
            raise Greska("Nepoznato računalo.")
        if not con.execute("SELECT 1 FROM mreza_terminali WHERE id = ?", (tid,)).fetchone():
            raise Greska("Nepoznato računalo.")
        if a == "obrisi":
            with con:
                con.execute("DELETE FROM mreza_terminali WHERE id = ?", (tid,))
        else:
            naziv = re.sub(r"\s+", " ", str(p.get("naziv") or "").strip())[:40]
            ispis = str(p.get("ispis") or "pisac")
            ur = str(p.get("uredjaj") or "").strip()
            if not naziv:
                raise Greska("Upišite naziv računala.")
            if ispis not in ISPISI:
                raise Greska("Nepoznat način ispisa.")
            if ur and not re.fullmatch(r"[1-9][0-9]{0,19}", ur):
                raise Greska("Oznaka naplatnog uređaja je broj bez vodećih nula (npr. 2), ili prazno.")
            with con:
                con.execute("UPDATE mreza_terminali SET naziv = ?, ispis = ?, uredjaj = ? WHERE id = ?",
                            (naziv, ispis, ur, tid))
        ucitaj(con)
    else:
        raise Greska("Nepoznata radnja.")
    return stanje(con)
