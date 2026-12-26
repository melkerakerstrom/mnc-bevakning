"""Personliga konton: egna innehav och köporder, besked per innehav och notiser via push och mejl.

Så hålls innehaven privata (det publika repot innehåller bara krypterade filer). Melker valde det enklaste sättet
(appen är för familj och vänner), så ingen ny hemlighet behövs: bevakningens kontonyckel räknas ur familjekoden.
  * Telefonen skapar en egen kod per person. Ur koden räknas ett konto-id (filnamn) och en egen AES-nyckel.
  * Appen skickar kontot till brevlådan på ntfy.sh krypterat med bevakningens publika nyckel (ECDH P-256 + AES-GCM).
    Inuti ligger ett bevis krypterat med familjekoden, så bara den som har familjekoden kan skapa konton.
  * Alla konton sparas i konton.json, krypterad med en egen lagringsnyckel (också härledd ur familjekoden).
  * Varje person får sin egen fil konto/<id>.json, krypterad med personens egen nyckel. Den läser appen, och med koden
    går kontot att hämta till en ny telefon. I appen ser ingen någon annans innehav. Den som har familjekoden och kan
    programmera skulle i teorin kunna läsa konton.json; utan familjekoden går ingenting att läsa.

Två processer, en skrivare per fil:
  * Huvudprocessen (loop/registrera): registreringar() och publicera() skriver konton.json och konto/<id>.json.
  * Rek-processen: besked_och_notiser() läser konton.json, räknar besked från dagens listor, skickar notiser och
    skriver konton_besked.json. Huvudprocessen lägger in beskeden i varje persons fil vid nästa varv.

Utan familjekoden gör modulen ingenting. Utan MNC_MEJL ("adress app-lösenord") skickas inga mejl, bara push.
"""
import base64
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr
from zoneinfo import ZoneInfo

import requests

from . import krypto

ALG = "ECDH-P256+A256GCM+gzip"
LAGER, BESKED, MAPP = "konton.json", "konton_besked.json", "konto"
NTFY = "https://ntfy.sh/{}/json"
N_P256 = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
SE = ZoneInfo("Europe/Stockholm")
MAX_MEJL_PER_DAG = 6
LISTNAMN = dict(lang="Långsiktigt", medel="Mellannivå", kort="Raketer")
# Reservens lägen som inte är värda en notis. Motorns egna besked (Granskaren 1.4) säger själva vad som ska meddelas
# med fältet handelse: en nyckel som är oförändrad så länge samma råd gäller, null = ingen notis.
TYSTA = {"behall", "okand", "giltig", "vanta", "ej_kopt", "saknas"}


def logg(*a):
    print(dt.datetime.now(SE).strftime("%H:%M:%S"), "[konton]", *a, flush=True)


# ----------------------------------------------------------------------------- nycklar
_HEMLIS = {}


def hemlis():
    """Kontonyckeln, härledd ur familjekoden (samma familjekod ger samma nyckel och samma publika nyckel i appen)."""
    kod = os.environ.get("MNC_FAMILJEKOD")
    if not kod:
        return None
    if kod not in _HEMLIS:
        from .kor import APPCFG
        fam = krypto.nyckel(kod, APPCFG["salt"])
        _HEMLIS[kod] = base64.urlsafe_b64encode(hashlib.sha256(b"mnc-konto|" + fam).digest()).decode().rstrip("=")
    return _HEMLIS[kod]


def _b64d(s):
    s = str(s).replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))


def _ec_priv(s):
    from cryptography.hazmat.primitives.asymmetric import ec
    d = int.from_bytes(hashlib.sha256(b"mnc-konto-ec|" + s.encode()).digest(), "big") % (N_P256 - 1) + 1
    return ec.derive_private_key(d, ec.SECP256R1())


def publik_nyckel(s):
    """Den publika nyckeln (base64url, okomprimerad punkt) som står i config/app.json och docs/config.js."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    raw = _ec_priv(s).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _lager_nyckel(s):
    return hashlib.sha256(b"mnc-konton-lager|" + s.encode()).digest()


def oppna(blob, s):
    """Dekrypterar ett konto som appen krypterat med bevakningens publika nyckel."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    epk = _b64d(blob["epk"])
    delad = _ec_priv(s).exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), epk))
    k = HKDF(algorithm=hashes.SHA256(), length=32, salt=epk, info=b"mnc-konto-v1").derive(delad)
    return json.loads(gzip.decompress(AESGCM(k).decrypt(_b64d(blob["iv"]), _b64d(blob["ct"]), None)))


def forsegla(obj, pub_b64):
    """Samma kryptering som appen gör (används av testerna)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    eph = ec.generate_private_key(ec.SECP256R1())
    epk = eph.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    delad = eph.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _b64d(pub_b64)))
    k = HKDF(algorithm=hashes.SHA256(), length=32, salt=epk, info=b"mnc-konto-v1").derive(delad)
    iv = os.urandom(12)
    ct = AESGCM(k).encrypt(iv, gzip.compress(json.dumps(obj).encode()), None)
    e = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return dict(v=1, alg=ALG, epk=e(epk), iv=e(iv), ct=e(ct))


def kod_till_id_nyckel(kod):
    """Samma härledning som appen: konto-id (filnamn) och personens egen AES-nyckel ur koden."""
    k = re.sub(r"[^0-9A-Z]", "", kod.upper())
    return (hashlib.sha256(b"mnc-konto-id|" + k.encode()).hexdigest()[:20],
            hashlib.sha256(b"mnc-konto-nyckel|" + k.encode()).digest())


# ----------------------------------------------------------------------------- filer
def _las(path, key):
    try:
        with open(path) as f:
            return krypto.dekryptera(json.load(f), key)
    except FileNotFoundError:
        return None


def _skriv(path, obj, key):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(krypto.kryptera(obj, key), f, separators=(",", ":"))
    os.replace(tmp, path)


def las_lager(ut, s):
    return _las(os.path.join(ut, LAGER), _lager_nyckel(s)) or dict(v=1, konton={})


def las_besked(ut, s):
    return _las(os.path.join(ut, BESKED), _lager_nyckel(s)) or dict(v=1, tid=None, konton={}, skickat={})


# ----------------------------------------------------------------------------- tvätt av indata
_EPOST = re.compile(r"^[^@\s<>\"',;]{1,64}@[^@\s<>\"',;]{1,190}\.[A-Za-z]{2,24}$")
_SYM = re.compile(r"^[A-Za-z0-9.\-^=]{1,24}$")
_DAG = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _tal(x, lo=0.0, hi=1e9):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if lo < x < hi and x == x else None


def _str(x, n):
    return re.sub(r"[\x00-\x1f]", "", str(x or ""))[:n]


def _post(p, typ):
    if not isinstance(p, dict) or not _SYM.match(str(p.get("s", ""))) or p.get("lista") not in LISTNAMN:
        return None
    ut = dict(id=_str(p.get("id"), 16), s=p["s"], namn=_str(p.get("namn"), 60), lista=p["lista"],
              valuta=_str(p.get("valuta"), 4).upper(), antal=_tal(p.get("antal"), 0, 1e8))
    if not ut["id"] or ut["antal"] is None:
        return None
    if typ == "innehav":
        ut.update(kop_kurs=_tal(p.get("kop_kurs")), kop_dag=p.get("kop_dag") if _DAG.match(str(p.get("kop_dag", ""))) else None,
                  tp_procent=_tal(p.get("tp_procent"), -1, 100))
        h = p.get("halv_sald")
        if isinstance(h, dict) and _tal(h.get("kurs")):
            ut["halv_sald"] = dict(dag=_str(h.get("dag"), 10), kurs=_tal(h.get("kurs")), antal=_tal(h.get("antal"), 0, 1e8))
        v = p.get("vid_mal")                                                # Granskaren 1.5: valet när målet nåddes
        if isinstance(v, dict) and v.get("val") in ("golv", "plan") and _DAG.match(str(v.get("dag", ""))):
            ut["vid_mal"] = dict(val=v["val"], dag=v["dag"])
        return ut if ut["kop_kurs"] and ut["kop_dag"] else None
    if typ == "order":
        ut.update(order_kurs=_tal(p.get("order_kurs")), lagd_dag=_str(p.get("lagd_dag"), 10))
        return ut if ut["order_kurs"] else None
    ut.update(kop_kurs=_tal(p.get("kop_kurs")), kop_dag=_str(p.get("kop_dag"), 10), salj_kurs=_tal(p.get("salj_kurs")),
              salj_dag=_str(p.get("salj_dag"), 10))
    return ut if ut["salj_kurs"] else None


def _rensa(p):
    """Bara kända fält med rimliga värden sparas."""
    if not re.fullmatch(r"[0-9a-f]{20}", str(p.get("id", ""))):
        return None
    try:
        if len(_b64d(p.get("nyckel", ""))) != 32:
            return None
    except Exception:  # noqa: BLE001
        return None
    epost = str(p.get("epost") or "").strip()
    sub = p.get("push") if isinstance(p.get("push"), dict) else None
    if sub and not (str(sub.get("endpoint", "")).startswith("https://") and (sub.get("keys") or {}).get("p256dh")):
        sub = None
    lista = lambda k, n: [x for x in (_post(q, k) for q in (p.get(k) or [])[:n]) if x]  # noqa: E731
    return dict(id=p["id"], nyckel=p["nyckel"], tid=int(p.get("tid") or 0), namn=_str(p.get("namn"), 40),
                epost=epost if _EPOST.match(epost) else "", mejl=bool(p.get("mejl")) and bool(_EPOST.match(epost)),
                push=sub, innehav=lista("innehav", 80), order=lista("order", 80), salda=lista("salda", 200))


# ----------------------------------------------------------------------------- brevlådan
def _meddelanden(topic):
    try:
        r = requests.get(NTFY.format(topic), params={"poll": "1", "since": "12h"}, timeout=20)
    except requests.RequestException:
        return
    if r.status_code != 200:
        return
    for rad in r.text.splitlines():
        try:
            msg = json.loads(rad)
        except ValueError:
            continue
        if msg.get("event") != "message":
            continue
        body = msg.get("message") or ""
        bil = msg.get("attachment") or {}
        if bil.get("url") and str(bil["url"]).startswith("https://ntfy.sh/") and int(bil.get("size") or 0) < 200_000:
            try:
                body = requests.get(bil["url"], timeout=20).text           # stora meddelanden blir bilagor hos ntfy
            except requests.RequestException:
                continue
        yield body


def registreringar(ut, famkey, cfg):
    """Hämtar nya och ändrade konton från brevlådan. Returnerar antalet ändrade konton."""
    s, topic = hemlis(), cfg.get("ntfy_registrering")
    if not s or not topic or famkey is None:
        return 0
    st = las_lager(ut, s)
    andrade, raderade = set(), set()
    for body in _meddelanden(topic):
        try:
            blob = json.loads(body)
            if not isinstance(blob, dict) or blob.get("alg") != ALG:
                continue
            p = oppna(blob, s)
            bevis = krypto.dekryptera(p["fbevis"], famkey)                 # bara den som har familjekoden
            if bevis.get("id") != p.get("id"):
                continue
        except Exception:  # noqa: BLE001  skräp, fel nyckel eller fel kod
            continue
        i, gam = str(p.get("id")), st["konton"].get(str(p.get("id")))
        if gam and gam.get("nyckel") != p.get("nyckel"):                 # bara den som har kontots kod kan ändra det
            continue
        if gam and gam.get("tid", 0) >= int(p.get("tid") or 0):
            continue
        if p.get("radera"):
            if gam:
                st["konton"].pop(i, None)
                raderade.add(i)
            continue
        k = _rensa(p)
        if not k:
            continue
        k["valkommen"] = (gam or {}).get("valkommen")
        k["mottagen"] = dt.datetime.now(SE).isoformat(timespec="seconds")
        st["konton"][i] = k
        andrade.add(i)
        raderade.discard(i)
    if not (andrade or raderade):
        return 0
    for i in andrade:
        k = st["konton"][i]
        if not k.get("valkommen") and (k.get("push") or k.get("mejl")):
            namn = k["namn"].split(" ")[0] if k["namn"] else ""
            text = (f"Välkommen{(' ' + namn) if namn else ''}! Nu bevakar M.N.C. dina aktier. Du får besked här när det är "
                    "dags att sälja, när en köporder bör ändras och när något riktigt bra dyker upp.")
            skicka_konto(k, "Välkommen till M.N.C. Bevakning", text, cfg, {})
            k["valkommen"] = dt.date.today().isoformat()
    _skriv(os.path.join(ut, LAGER), st, _lager_nyckel(s))
    for i in raderade:
        try:
            os.remove(os.path.join(ut, MAPP, i + ".json"))
        except FileNotFoundError:
            pass
    publicera(ut, st, ids=andrade)
    logg("ändrade konton:", len(andrade), "raderade:", len(raderade))
    return len(andrade) + len(raderade)


def publicera(ut, st=None, ids=None):
    """Skriver varje persons egen fil (krypterad med personens nyckel): kontot som bevakningen har det, plus beskeden.
    Utan ids skrivs bara de filer vars besked har ändrats sedan förra gången."""
    s = hemlis()
    if not s:
        return 0
    st = st or las_lager(ut, s)
    B = las_besked(ut, s)
    ids = set(ids or [])
    if B.get("tid") and B["tid"] != st.get("besked_tid"):
        ids |= set(st["konton"])
        st["besked_tid"] = B["tid"]
        _skriv(os.path.join(ut, LAGER), st, _lager_nyckel(s))
    for i in ids:
        k = st["konton"].get(i)
        if not k:
            continue
        b = B["konton"].get(i) or {}
        ut_ = dict(v=1, tid=k["tid"], mottagen=k.get("mottagen"), namn=k["namn"], epost=k["epost"], mejl=k["mejl"],
                   push=bool(k.get("push")), innehav=k["innehav"], order=k["order"], salda=k["salda"],
                   besked=dict(beraknad=B.get("tid"), innehav=b.get("innehav", {}), order=b.get("order", {})),
                   notiser=b.get("notiser", [])[-20:], valutor=B.get("valutor"))
        _skriv(os.path.join(ut, MAPP, i + ".json"), ut_, _b64d(k["nyckel"]))
    return len(ids)


def synka(ut, famkey, cfg):
    """Ett varv i huvudprocessen: nya registreringar och nya besked till personernas filer."""
    try:
        n = registreringar(ut, famkey, cfg)
        publicera(ut)
        return n
    except Exception as e:  # noqa: BLE001  konton får aldrig stoppa bevakningen
        logg("FEL:", repr(e))
        return 0


# ----------------------------------------------------------------------------- besked från dagens listor
def _hitta(data, lista, s):
    L = next((x for x in data.get("listor", []) if x.get("id") == lista), None)
    if not L:
        return None, None
    for del_ in ("hall", "kop", "klara"):
        a = next((x for x in L.get(del_) or [] if x.get("s") == s), None)
        if a:
            return a, del_
    return None, None


def _pris(x, v):
    from .rekommendationer import pengar
    return pengar(x, v) if x is not None else ""


def besked_innehav(h, data):
    """Reserv tills motorn har innehav_besked: listans eget säljbesked för samma aktie."""
    a, del_ = _hitta(data, h["lista"], h["s"])
    if not a:
        return dict(lage="okand", rubrik="Behåll tills vidare", text="Aktien finns inte längre på listan. "
                    "Bevakningen räknar på ditt eget köp när den nya säljplanen är klar.")
    b = dict(kurs=a.get("kurs"), kurs_dag=a.get("kurs_dag"), valuta=a.get("valuta"))
    if del_ == "klara":
        b.update(lage="klar", rubrik="Sälj", text=f"Listan har sålt {a.get('namn', h['s'])}. Sälj om du fortfarande äger den.")
        return b
    sa = a.get("salj") or {}
    if sa.get("lage") in ("behall", "snart", "salj"):
        b.update(lage=sa["lage"], rubrik=sa.get("rubrik"), text=sa.get("text"), datum=sa.get("datum"))
    else:
        inn = a.get("innehav") or {}
        b.update(lage="behall", rubrik="Behåll", text=inn.get("text") or sa.get("text") or "", datum=sa.get("datum"))
    # nödbroms och säljtrigger räknas på personens egen köpkurs; de kommer bara från motorns innehav_besked
    return b


def besked_order(o, data):
    a, del_ = _hitta(data, o["lista"], o["s"])
    if not a or del_ != "kop":
        return dict(lage="okand", rubrik="Köporder", text="Aktien finns inte längre bland köpen. Fundera på att ta bort köpordern.")
    tr, g, k = a.get("trigger") or {}, a.get("ingang") or {}, a.get("kurs")
    b = dict(kurs=k, kurs_dag=a.get("kurs_dag"), valuta=a.get("valuta"), hogst=g.get("hogst"), kop_senast=g.get("kop_senast"))
    if tr.get("lage") == "stangd":
        b.update(lage="for_sent", rubrik="Ta bort köpordern", text=f"Köpläget för {a.get('namn')} är över. Ta bort köpordern hos Avanza.")
    elif k is not None and k <= o["order_kurs"]:
        b.update(lage="gick_in", rubrik="Gick köpet igenom?", text=f"{a.get('namn')} har stängt på {_pris(k, a.get('valuta'))}, "
                 f"på eller under din köpkurs {_pris(o['order_kurs'], a.get('valuta'))}. Kolla hos Avanza och markera köpet i appen.")
    else:
        b.update(lage="giltig", rubrik="Köporder ligger", text=g.get("text") or tr.get("text") or "")
    return b


def _motor(R, namn, poster):
    """Motorns egna besked från personens köpkurs och köpdag (Granskaren 1.4 och senare). Ett läge 'saknas' lämnas åt reserven."""
    fn = getattr(R, namn, None)
    if not fn or not poster:
        return [None] * len(poster)
    try:
        ut = fn([dict(p) for p in poster])
        return [b if isinstance(b, dict) and b.get("lage") not in (None, "saknas") else None for b in ut]
    except Exception as e:  # noqa: BLE001  reserven tar över
        logg(namn, "misslyckades:", repr(e)[:200])
        return [None] * len(poster)


def besked_och_notiser(ut, data, R=None, cfg=None, valutor=None):
    """Körs i rek-processen efter dagens listor: besked per innehav och order, notiser på nya besked."""
    s = hemlis()
    if not s:
        return 0
    st, B = las_lager(ut, s), las_besked(ut, s)
    skickat, idag = B.get("skickat") or {}, dt.datetime.now(SE).date().isoformat()
    topp = [(L.get("id"), a) for L in data.get("listor", []) for a in L.get("kop") or []
            if (a.get("toppval") or {}).get("id") and (a.get("trigger") or {}).get("lage") in ("kop", "nara")]
    nya = {}
    for i, k in st["konton"].items():
        inn = {h["id"]: b for h, b in zip(k["innehav"], _motor(R, "innehav_besked", k["innehav"]))}
        ordr = {o["id"]: b for o, b in zip(k["order"], _motor(R, "order_besked", k["order"]))}
        inn = {h["id"]: inn.get(h["id"]) or besked_innehav(h, data) for h in k["innehav"]}
        ordr = {o["id"]: ordr.get(o["id"]) or besked_order(o, data) for o in k["order"]}
        sk, rader = set(skickat.get(i) or []), []
        for typ, poster, B_ in (("i", k["innehav"], inn), ("o", k["order"], ordr)):
            for p in poster:
                b = B_[p["id"]]
                if "handelse" in b:                                         # motorns besked: handelse styr notisen
                    nyck = f"{typ}|{p['id']}|{b['handelse']}" if b.get("handelse") else None
                else:                                                       # reserven: nytt läge = ny notis
                    nyck = f"{typ}|{p['id']}|{b.get('lage')}|{b.get('datum') or ''}" if b.get("lage") not in TYSTA else None
                if nyck and nyck not in sk:
                    rader.append((f"{p.get('namn') or p['s']}: {b.get('rubrik') or 'Besked'}", b.get("text") or ""))
                    sk.add(nyck)
        for lid, a in topp:
            nyck = f"t|{a['toppval']['id']}"
            if nyck not in sk:
                skal = a["toppval"].get("skal") or ""
                rader.append((f"Riktigt bra köp: {a.get('namn')}", f"Ny på {LISTNAMN.get(lid, lid)}. {skal} Även ett toppval går ner i "
                              "ungefär fyra fall av tio, så följ planen i aktiens blad.".replace("  ", " ")))
                sk.add(nyck)
        notiser = (B["konton"].get(i) or {}).get("notiser", [])
        if rader:
            rub = rader[0][0] if len(rader) == 1 else "Besked om dina aktier"
            text = rader[0][1] if len(rader) == 1 else "\n".join(f"{t}. {x}" for t, x in rader)
            if skicka_konto(k, rub, text, cfg or {}, B.setdefault("mejl_dag", {})):
                notiser = (notiser + [dict(dag=idag, rubrik=rub, rader=[f"{t}. {x}" for t, x in rader])])[-20:]
        skickat[i] = sorted(sk)[-300:]
        nya[i] = dict(innehav=inn, order=ordr, notiser=notiser)
    B.update(tid=dt.datetime.now(SE).isoformat(timespec="seconds"), konton=nya,
             skickat={i: v for i, v in skickat.items() if i in st["konton"]}, valutor=valutor or B.get("valutor"))
    B["mejl_dag"] = {k_: v for k_, v in (B.get("mejl_dag") or {}).items() if k_.startswith(idag)}
    _skriv(os.path.join(ut, BESKED), B, _lager_nyckel(s))
    logg("besked räknade för", len(nya), "konton")
    return len(nya)


# ----------------------------------------------------------------------------- utskick
def skicka_konto(k, rubrik, text, cfg, raknare):
    """Push till personens telefon och mejl om personen vill det. True om något gick iväg."""
    url = (cfg.get("app_url") or "./") + "#mina"
    ok = False
    if k.get("push"):
        ok |= skicka_push(k["push"], rubrik, text, url, cfg)
    if k.get("mejl") and k.get("epost"):
        nyck = f"{dt.date.today().isoformat()}|{k['id']}"
        if raknare.get(nyck, 0) < MAX_MEJL_PER_DAG and skicka_mejl(k["epost"], k.get("namn", ""), rubrik, text, url):
            raknare[nyck] = raknare.get(nyck, 0) + 1
            ok = True
    return ok


def skicka_push(sub, rubrik, text, url, cfg):
    from .notiser import vapid_nyckel
    priv = vapid_nyckel()
    if not priv:
        return False
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        return False
    body = text if len(text) < 600 else text[:590] + " …"
    try:
        webpush(subscription_info=sub, data=json.dumps(dict(title=rubrik, body=body, url=url, tag="mina"), ensure_ascii=False),
                vapid_private_key=priv, vapid_claims={"sub": cfg.get("vapid_sub", "https://github.com")}, ttl=86400)
        return True
    except WebPushException as e:
        logg("push misslyckades", getattr(getattr(e, "response", None), "status_code", None))
        return False


def _smtp_server(adress):
    dom = adress.rsplit("@", 1)[-1].lower()
    if dom in ("icloud.com", "me.com", "mac.com"):
        return "smtp.mail.me.com", 587
    if dom in ("gmail.com", "googlemail.com"):
        return "smtp.gmail.com", 587
    return os.environ.get("MNC_MEJL_SERVER") or f"smtp.{dom}", 587


def mejl_html(namn, rubrik, text, url):
    from html import escape
    rader = "".join(f'<p style="margin:0 0 12px;font-size:16px;line-height:1.5">{escape(r)}</p>' for r in text.split("\n") if r.strip())
    ikon = (url.split("#")[0].rstrip("/") + "/ikoner/ikon-192.png") if url.startswith("https://") else ""
    return f"""<!doctype html><html><body style="margin:0;background:#F5F3EE;font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',Arial,sans-serif;color:#0B1220">
<div style="max-width:520px;margin:0 auto;padding:24px 16px">
<div style="display:flex;align-items:center;gap:10px;margin-bottom:18px">{f'<img src="{escape(ikon)}" width="40" height="40" alt="M.N.C." style="border-radius:10px">' if ikon else ''}
<div><div style="font-family:Georgia,serif;font-size:20px;font-weight:700;letter-spacing:.02em">M.N.C.</div><div style="font-size:11px;letter-spacing:.18em;color:#7C5F2A">BEVAKNING</div></div></div>
<div style="background:#fff;border-radius:18px;padding:20px 20px 8px">
<h1 style="font-family:Georgia,serif;font-size:22px;font-weight:600;margin:0 0 12px">{escape(rubrik)}</h1>{rader}</div>
<p style="margin:18px 0 0"><a href="{escape(url)}" style="display:inline-block;background:#0B1220;color:#fff;text-decoration:none;border-radius:12px;padding:12px 18px;font-weight:600">Öppna Mina aktier</a></p>
<p style="font-size:12px;color:#6B7280;margin:18px 0 0">Egna beräkningar, inte personlig rådgivning. Vill du inte ha mejl? Stäng av "Besked via e-post" under Mina aktier i appen.</p>
</div></body></html>"""


def skicka_mejl(till, namn, rubrik, text, url):
    """Skickar från Melkers egen adress (MNC_MEJL = "adress app-lösenord", t.ex. iCloud med ett appspecifikt lösenord)."""
    v = (os.environ.get("MNC_MEJL") or "").split()
    if len(v) < 2 or "@" not in v[0]:
        return False
    adress, losen = v[0], "".join(v[1:])
    m = EmailMessage()
    m["From"] = formataddr(("M.N.C. Bevakning", adress))
    m["To"] = formataddr((namn, till)) if namn else till
    m["Subject"] = rubrik
    m.set_content(f"{rubrik}\n\n{text}\n\nÖppna appen: {url}\n\nEgna beräkningar, inte personlig rådgivning.")
    m.add_alternative(mejl_html(namn, rubrik, text, url), subtype="html")
    host, port = _smtp_server(adress)
    for anv in (adress, adress.split("@")[0]):                       # iCloud vill ibland bara ha namnet före @
        try:
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                smtp.login(anv, losen)
                smtp.send_message(m)
            return True
        except smtplib.SMTPAuthenticationError:
            continue
        except Exception as e:  # noqa: BLE001
            logg("mejl misslyckades:", type(e).__name__)
            return False
    logg("mejl: inloggningen nekades")
    return False


def hamta_valutor():
    """Kronor per enhet för listornas valutor (Yahoos dagskurser), så att appen kan räkna ihop innehaven i kronor."""
    ut = {"SEK": 1.0}
    for v in ("EUR", "NOK", "DKK", "USD", "GBP", "CHF"):
        try:
            r = requests.get(f"https://query2.finance.yahoo.com/v8/finance/chart/{v}SEK=X", params={"range": "5d", "interval": "1d"},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            c = [x for x in r.json()["chart"]["result"][0]["indicators"]["quote"][0]["close"] if x]
            if c:
                ut[v] = round(float(c[-1]), 5)
        except Exception:  # noqa: BLE001
            continue
        time.sleep(0.2)
    return ut
