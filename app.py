"""Billetterie - Soirée Tout en Blanc (Jeunesse de Kotto Bonamoussadi)

Flux :
 1. Le participant se pré-enregistre (statut « en attente »), aucun billet.
 2. Il paie 5 000 F CFA en Mobile Money avec sa référence.
 3. L'organisateur valide le paiement -> le billet (QR) est généré.
 4. À l'entrée, on scanne le QR : un billet ne passe qu'une seule fois.
"""
import hmac, io, os, secrets, sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo
from functools import wraps
from urllib.parse import quote, urlparse

import qrcode
import unicodedata
from PIL import Image, ImageDraw, ImageFont
from flask import (Flask, Response, abort, g, redirect, render_template_string,
                   request, send_file, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash
import time
from openpyxl import Workbook

PAR_PAGE = 15  # participants affichés par page dans l'espace admin
PRIX = 5000
PRIX_COMITE = 10000


def prix_de(cat):
    return PRIX_COMITE if cat == "Comité" else PRIX
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "blanc2026")
ADMIN_USER = os.environ.get("ADMIN_USER", "Admin")
# ADMINS="Julie,President" : comptes de COMPTES ayant les droits de l'administrateur.
# Opérateurs (validation des paiements) : COMPTES="Marie=<hash>;Paul=<hash>" (hash werkzeug, jamais le mot de passe en clair)
TZ = ZoneInfo("Africa/Douala")
# Fin des inscriptions : mardi 22 déc. 2026 à 23:59:59 (heure du Cameroun, prolongé). Surchargeable : DEADLINE=2026-12-22T23:59:59
DEADLINE = datetime.fromisoformat(os.environ.get("DEADLINE", "2026-12-22T23:59:59")).replace(tzinfo=TZ)
NUM_PAIEMENT = os.environ.get("NUM_PAIEMENT", "+237 675-137-234")  # contact / WhatsApp organisateur
# WhatsApp qui reçoivent les captures d'écran des dépôts
WA_CAPTURES = [("693 012 976", "237693012976")]
# Numéros de réception des paiements : (opérateur, numéro, titulaire, tel: international, couleur)
# Paiement UNIQUEMENT par Orange Money (alerte arnaque sur l'ancien numéro MTN, 18 déc. 2026)
COMPTES_PAIEMENT = [("Orange Money", "688 146 222", "Tcheudeu Nicolaïde", "+237688146222", "#ff7900")]
DB = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "participants.db"))

app = Flask(__name__)
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.secret_key = os.environ.get("SECRET_KEY", "dev-seulement")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=bool(os.environ.get("VERCEL")))
if os.environ.get("VERCEL") and (ADMIN_PASSWORD == "blanc2026" or app.secret_key == "dev-seulement"):
    raise RuntimeError("Définis ADMIN_PASSWORD et SECRET_KEY dans les variables d'environnement Vercel.")


# ---------- base de données ----------
# En production (Vercel) : Postgres via DATABASE_URL. En local : SQLite.
DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
PG = bool(DATABASE_URL)
_schema_ok = False

SCHEMA = """CREATE TABLE IF NOT EXISTS participants(
    id {pk},
    ref TEXT UNIQUE NOT NULL,
    nom TEXT NOT NULL,
    telephone TEXT NOT NULL,
    cree_le TEXT NOT NULL,
    statut TEXT NOT NULL DEFAULT 'en_attente',
    montant INTEGER,
    mode_paiement TEXT,
    ref_paiement TEXT,
    valide_le TEXT,
    code TEXT UNIQUE,
    entre_le TEXT)"""


class Conn:
    """Mince couche commune SQLite / Postgres (placeholders ?)."""

    def __init__(self):
        if PG:
            import psycopg
            from psycopg.rows import dict_row
            self.con = psycopg.connect(DATABASE_URL, row_factory=dict_row, prepare_threshold=None)
        else:
            self.con = sqlite3.connect(DB)
            self.con.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        if PG:
            sql = sql.replace("?", "%s")
        return self.con.execute(sql, params)

    def insert(self, sql, params):
        """INSERT -> id de la ligne créée."""
        if PG:
            return self.con.execute(sql.replace("?", "%s") + " RETURNING id", params).fetchone()["id"]
        return self.con.execute(sql, params).lastrowid

    def commit(self):
        self.con.commit()

    def close(self):
        self.con.close()


def db():
    global _schema_ok
    if "db" not in g:
        g.db = Conn()
        if not _schema_ok:
            g.db.execute(SCHEMA.format(pk="SERIAL PRIMARY KEY" if PG else "INTEGER PRIMARY KEY AUTOINCREMENT"))
            for col in ("categorie TEXT NOT NULL DEFAULT 'Standard'", "valide_par TEXT"):
                try:  # colonnes ajoutées après coup (bases déjà existantes)
                    g.db.execute("ALTER TABLE participants ADD COLUMN " + ("IF NOT EXISTS " if PG else "") + col)
                    g.db.commit()
                except Exception:
                    if PG:
                        g.db.con.rollback()
            g.db.commit()
            _schema_ok = True
    return g.db


@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d:
        d.close()


THEMES = ["or", "blanc", "nuit"]


def lang():
    return "en" if request.cookies.get("lang") == "en" else "fr"


def theme():
    t = request.cookies.get("theme")
    return t if t in THEMES else "or"


def T(fr, en):
    """Texte dans la langue choisie (balises HTML autorisées : textes écrits ici uniquement)."""
    return Markup(en if lang() == "en" else fr)


@app.context_processor
def _ctx():
    return dict(T=T, lang=lang(), theme=theme())


def _retour():
    ref = request.referrer or ""
    return ref if ref.startswith(request.host_url) else url_for("accueil")


@app.route("/lang/<l>")
def set_lang(l):
    r = redirect(_retour())
    r.set_cookie("lang", "en" if l == "en" else "fr", max_age=31536000, samesite="Lax")
    return r


@app.route("/theme/<t>")
def set_theme(t):
    if t == "next":
        t = THEMES[(THEMES.index(theme()) + 1) % len(THEMES)]
    r = redirect(_retour())
    r.set_cookie("theme", t if t in THEMES else "or", max_age=31536000, samesite="Lax")
    return r


def ouvert():
    return datetime.now(TZ) <= DEADLINE


COMPTE = """<div class="card center" id="cd" data-end="{{ end }}" data-u="{{ T('j','d') }}"><div class="sub">{{ T('Fin des inscriptions dans','Registration closes in') }}</div>
<div class="big" id="cdv">--</div></div>
<script>
(function(){const el=document.getElementById('cdv'),end=+document.getElementById('cd').dataset.end;
function t(){let s=Math.floor((end-Date.now())/1000);if(s<=0){location.reload();return}
const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60),x=s%60;
el.textContent=d+document.getElementById('cd').dataset.u+' '+String(h).padStart(2,'0')+'h '+String(m).padStart(2,'0')+'m '+String(x).padStart(2,'0')+'s'}
t();setInterval(t,1000)})();
</script>"""


def date_fr(v):
    """'2026-12-17 14:32:05' -> '17/12/2026 à 14:32' (valeur vide ou illisible : renvoyée telle quelle)."""
    try:
        d = datetime.strptime(str(v)[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return v or ""
    return d.strftime("%d/%m/%Y") + str(T(" à ", " at ")) + d.strftime("%H:%M")


def now():
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


def comptes():
    """{nom en minuscules: (nom affiché, hash du mot de passe)}"""
    out = {}
    for part in os.environ.get("COMPTES", "").split(";"):
        if "=" in part:
            n, h = part.split("=", 1)
            if n.strip() and h.strip():
                out[n.strip().lower()] = (n.strip(), h.strip())
    return out


def authentifier(user, pw):
    u = user.strip().lower()
    if u == ADMIN_USER.lower():
        return (ADMIN_USER, "admin") if hmac.compare_digest(pw.encode(), ADMIN_PASSWORD.encode()) else None
    c = comptes().get(u)
    if c and check_password_hash(c[1], pw):
        admins = {x.strip().lower() for x in os.environ.get("ADMINS", "").split(",") if x.strip()}
        return (c[0], "admin" if u in admins else "operateur")
    return None


def admin_required(f):
    @wraps(f)
    def w(*a, **k):
        if not (session.get("admin") and session.get("op") and session.get("role")):
            return redirect(url_for("login"))
        return f(*a, **k)
    return w


def admin_only(f):
    """Réservé à l'administrateur (vider la liste)."""
    @wraps(f)
    @admin_required
    def w(*a, **k):
        if session.get("role") != "admin":
            session["msg"] = str(T("Action réservée à l'administrateur.", "Action reserved for the administrator."))
            return redirect(url_for("admin"))
        return f(*a, **k)
    return w


def emettre_billet(pid, montant, mode, ref_paiement, categorie="Standard"):
    code = secrets.token_hex(5).upper()  # 10 caractères, impossible à deviner
    db().execute("""UPDATE participants SET statut='paye', montant=?, mode_paiement=?,
                    ref_paiement=?, valide_le=?, code=?, categorie=?, valide_par=? WHERE id=?""",
                 (montant, mode, ref_paiement, now(), code, categorie, session.get("op", ""), pid))
    db().commit()
    return code


# ---------- gabarits ----------
BASE = """<!doctype html><html lang="{{ lang }}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ T('Soirée Tout en Blanc 2026','Tout en Blanc Party 2026') }}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;800&family=Great+Vibes&family=Poppins:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{--or:#b8892b;--or2:#e6c569;--noir:#1b1b1b;--ivoire:#fdfaf2}
*{box-sizing:border-box}
body{margin:0;font-family:Poppins,Georgia,sans-serif;color:var(--noir);min-height:100vh;
background:radial-gradient(circle at 50% 0,#fff 0,#fbf5e3 55%,#f1e3b8 100%) fixed}
.wrap{max-width:560px;margin:0 auto;padding:22px 18px 60px}
h1{font-family:Cinzel,Georgia,serif;font-weight:800;font-size:2.3rem;line-height:1.05;margin:.1em 0 .2em;text-align:center;
background:linear-gradient(180deg,#f3d77a,#b8892b 55%,#8a6414);-webkit-background-clip:text;background-clip:text;color:transparent;
filter:drop-shadow(0 2px 0 #fff8)}
.script{font-family:'Great Vibes',cursive;font-size:2rem;text-align:center;color:#a87c1f;margin:.2em 0 0}
.sub{text-align:center;letter-spacing:.18em;font-size:.72rem;text-transform:uppercase;font-weight:600}
.sub a{color:var(--or)}
.date{display:flex;justify-content:center;gap:10px;margin:14px 0}
.pill{background:var(--noir);color:var(--or2);padding:8px 16px;border-radius:999px;font-weight:600;font-size:.85rem}
.badge{width:96px;height:96px;border-radius:50%;margin:10px auto;background:var(--noir);color:#fff;border:4px double var(--or2);
display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:Cinzel,serif;font-weight:800;font-size:1.3rem;box-shadow:0 0 0 5px var(--or2)}
.badge.duo{width:auto;height:auto;border-radius:18px;flex-direction:row;gap:22px;padding:10px 24px}.badge.duo span{display:flex;flex-direction:column;align-items:center}
.badge small{font-family:Poppins;font-size:.6rem;font-weight:600;color:var(--or2)}
.card{background:#fffdf7;border:1.5px solid var(--or2);border-radius:18px;padding:20px;margin:16px 0;box-shadow:0 8px 24px #b8892b2e}
label{display:block;margin:12px 0 4px;font-weight:600;font-size:.85rem}
input,select{width:100%;padding:12px;border:1px solid #d9c892;border-radius:10px;font-size:1rem;background:#fff;font-family:inherit}
button,.btn{display:inline-block;background:var(--noir);color:var(--or2);border:0;border-radius:999px;padding:13px 26px;font-size:1rem;
cursor:pointer;text-decoration:none;margin-top:14px;font-family:inherit;font-weight:600}
.btn.or{background:linear-gradient(180deg,#e6c569,#b8892b);color:#fff}.btn.sm{padding:6px 14px;font-size:.8rem;margin:0}
.btn.wa{background:#25d366;color:#fff}
table{width:100%;border-collapse:collapse;font-size:.82rem}td,th{padding:6px;border-bottom:1px solid #eee;text-align:left}
.tag{display:inline-block;padding:4px 10px;border-radius:99px;font-size:.78rem;font-weight:600;margin:1px 0;white-space:nowrap}
.cm{background:#efe3ff;color:#4a2a8a}.att{background:#ffd9d6;color:#9b1c14}.ok{background:#c9f0d2;color:#0b5a22}.in{background:#cfe3ff;color:#144a99}
tr.np td{background:#fff3f1}tr.pp td{background:#f3fbf4}
.filtres{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}.filtres .btn{margin:0;padding:8px 16px;font-size:.85rem}
.btn.act{background:#1b1b1b;color:#fff}
.err{color:#a00}.big{font-size:1.5rem;text-align:center;margin:8px 0;font-family:Cinzel,serif}
.wide{max-width:980px}.center{text-align:center}
.verse{font-family:'Great Vibes',cursive;font-size:1.25rem;text-align:center;color:#6b5314;margin-top:22px}
@media print{.noprint{display:none}}
.nav{display:flex;flex-wrap:wrap;gap:10px;justify-content:center;margin:14px 0}
.nav .btn{margin:0;padding:12px 18px;font-size:.95rem;box-shadow:0 3px 0 #0003}
.btn.scan{background:#1b1b1b;color:#fff}.btn.xl{background:#1f7a3d;color:#fff}.btn.rf{background:#1d5fbf;color:#fff}
.btn.out{background:#fff;color:#1b1b1b;border:2px solid #1b1b1b}.btn.del{background:#c62828;color:#fff}
.btn.sm{padding:9px 14px;font-size:.85rem;font-weight:600}.btn.pay{background:#1f7a3d;color:#fff}
.acts{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.acts form{display:flex;flex-wrap:wrap;gap:6px;margin:0}
/* langue + fond */
.tools{position:relative;z-index:9;display:flex;width:max-content;margin:8px 10px 0 auto;gap:2px;background:#ffffffd9;border:1px solid #d9c892;border-radius:999px;padding:3px 4px;font-size:.78rem;backdrop-filter:blur(6px)}
.tools a{padding:4px 9px;border-radius:999px;text-decoration:none;color:#3a3a3a;font-weight:600}.tools a.on{background:#1b1b1b;color:#fff}
body.t-blanc{background:#fff}html{background:#fbf5e3}html:has(body.t-nuit){background:#0d0d11}html:has(body.t-blanc){background:#fff}
body.t-nuit{background:radial-gradient(circle at 50% 0,#2b2b33 0,#17171c 60%,#0d0d11 100%) fixed;color:#f1ead6}
body.t-nuit .card,body.t-nuit tr{background:#1f1f26!important;border-color:#4a4330}
body.t-nuit input,body.t-nuit select{background:#15151a;color:#f1ead6;border-color:#4a4330}
body.t-nuit td,body.t-nuit th{border-color:#33303a!important;color:#f1ead6}
body.t-nuit tr.np td{background:#2e1d1d!important}body.t-nuit tr.pp td{background:#18281d!important}
body.t-nuit .nav .btn,body.t-nuit .filtres .btn,body.t-nuit .btn.out,body.t-nuit .btn.sm.out{background:#26262e;color:#f1ead6;border-color:#4a4330}
body.t-nuit .filtres .btn.act{background:#e6c569;color:#1b1b1b}
body.t-nuit .verse,body.t-nuit .script{color:#e6c569}body.t-nuit .sub a{color:#e6c569}body.t-nuit .err{color:#ff8a80}
body.t-nuit .choix span{background:#15151a;border-color:#4a4330}body.t-nuit .choix input:checked+span{background:#2b2616;border-color:#e6c569}body.t-nuit .choix em{color:#e6c569}
body.t-nuit .tools{background:#1f1f26d9;border-color:#4a4330}body.t-nuit .tools a{color:#f1ead6}body.t-nuit .tools a.on{background:#e6c569;color:#1b1b1b}
/* responsive v2 */
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:12px 0}
.stats div{background:#fffdf7;border:1px solid #eadfb8;border-radius:12px;padding:10px 6px;text-align:center}
.stats b{display:block;font-size:1.25rem;font-family:Cinzel,serif}.stats span{font-size:.72rem;color:#6b5a2a;letter-spacing:.04em}
.addf{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px 10px;align-items:end;margin-top:6px}
.addf label{margin:6px 0 4px}
input[type=file]{padding:8px;font-size:.9rem}
input[type=file]::file-selector-button{border:0;background:#1b1b1b;color:#e6c569;border-radius:999px;padding:8px 14px;margin-right:10px;font-family:inherit;font-weight:600;cursor:pointer}
img,video,canvas{max-width:100%}
td:first-child{white-space:nowrap}
body.t-nuit .stats div{background:#1f1f26;border-color:#4a4330}body.t-nuit .stats span{color:#cdbf8f}
@media(max-width:640px){
.stats{grid-template-columns:repeat(2,1fr)}
.nav .btn.out{grid-column:1/-1}
.btn,button,select,input{min-height:44px}
.btn.sm{min-height:40px}
.addf{grid-template-columns:1fr 1fr}.addf>button{grid-column:1/-1}
h1{overflow-wrap:anywhere}
.date{flex-wrap:wrap}
.tools{margin:6px 8px 0 auto}
}
@media(min-width:900px){.wrap.wide{padding-top:30px}}
/* boutons discrets */
.nav{gap:8px;margin:12px 0}
.nav .btn,.filtres .btn{box-shadow:none;padding:9px 14px;font-size:.84rem;font-weight:600;background:#fff;color:#3a3a3a;border:1px solid #d9c892}
.nav .btn:hover,.filtres .btn:hover,.btn.sm:hover{background:#faf3dc}
.btn.scan,.btn.xl,.btn.rf{background:#fff;color:#3a3a3a}
.btn.del{background:#fff;color:#b3261e;border:1px solid #efc4c0}.btn.del:hover{background:#fdeceb}
.nav .btn.del{border-color:#efc4c0;color:#b3261e}
.btn.out{border:1px solid #d9c892;background:#fff;color:#3a3a3a}
.btn.sm{padding:7px 12px;font-size:.8rem;font-weight:500}
.btn.sm.pay{background:#e4f4e8;color:#15602d;border:1px solid #bfe3c9;font-weight:600}
.btn.sm.wa{background:#e6f8ec;color:#17703a;border:1px solid #bfe8cd}
.filtres .btn.act{background:#1b1b1b;color:#fff;border-color:#1b1b1b}
.card .btn.xl{background:#2e7d4a;color:#fff;border:0}
#val{background:#2e7d4a!important;color:#fff!important}
/* responsive */
.wide{max-width:1000px}
@media(max-width:640px){
.wrap{padding:16px 12px 48px}h1{font-size:1.8rem}.script{font-size:1.6rem}
input,select{font-size:16px}
.card{padding:14px;border-radius:14px}
.nav{display:grid;grid-template-columns:1fr 1fr}.nav .btn{text-align:center;padding:10px 6px;font-size:.8rem}
.filtres{display:grid;grid-template-columns:repeat(3,1fr)}.filtres .btn{text-align:center;padding:8px 4px;font-size:.78rem}
table,tbody,tr,td{display:block;width:100%}
table tr:first-child{display:none}
tr{margin:10px 0;border:1px solid #eadfb8;border-radius:12px;overflow:hidden;background:#fff}
td{border:0!important;padding:8px 12px}
td:first-child{padding-bottom:0;font-size:.72rem;color:#8a7a45;font-weight:600}
.acts{gap:6px}.acts>a.btn{flex:1 1 28%;padding:8px 4px}.acts>form{flex:1 1 100%}.acts .btn{text-align:center}.acts>a.btn+form{flex:1 1 100%}
.acts form select,.acts form input{flex:1 1 40%;min-width:0;width:auto}
.acts form .btn{flex:1 1 100%}
}
label.ch{display:block}
.choix{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:6px 0 12px}
.choix label{margin:0;cursor:pointer}.choix input{position:absolute;opacity:0;width:0;height:0}
.choix span{display:block;text-align:center;padding:12px 6px;border:2px solid #eadfb8;border-radius:12px;background:#fff;line-height:1.3}
.choix em{display:block;font-style:normal;color:#8a6414;font-weight:600}
.choix input:checked+span{border-color:var(--or);background:#fff7dc;box-shadow:0 0 0 3px #e6c56955}
.choix input:focus-visible+span{outline:2px solid var(--or)}
.pay{border:1px solid #eadfb8;border-radius:14px;padding:12px;margin:8px 0;background:#fff;display:grid;grid-template-columns:54px 1fr;gap:2px 12px;align-items:center}
.pay>*{grid-column:2}.pay .lg{grid-column:1;grid-row:1/span 4;width:54px;height:54px;border-radius:14px;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:.95rem;letter-spacing:-.02em;font-family:Poppins,Arial,sans-serif}
.lg.om{background:#ff7900;color:#fff;border-radius:6px}.lg.mtn{background:#ffcc00;color:#1b1b1b;border-radius:50%;font-size:.8rem}
.alerte{background:#fff0e0;border:1.5px solid #e08a2c;color:#7a3b00;border-radius:12px;padding:10px 12px;margin:0 0 12px;font-size:.9rem;line-height:1.35}
body.t-nuit .alerte{background:#3a2412;border-color:#a8601c;color:#ffcf9a}
.quand{margin:14px 0 10px;text-align:center}
.qdate{font-family:Cinzel,Georgia,serif;font-weight:800;font-size:1.55rem;letter-spacing:.04em;line-height:1.15;margin-bottom:10px}
.qh{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.qh>div{background:var(--noir);color:var(--or2);border-radius:16px;padding:12px 8px;border:2px solid var(--or2)}
.qh small{display:block;font-size:.78rem;letter-spacing:.2em;text-transform:uppercase;font-weight:600;color:#fff;opacity:.85}
.qh b{display:block;font-family:Cinzel,Georgia,serif;font-size:2rem;line-height:1.15;margin-top:2px}
.qh .deb{background:linear-gradient(180deg,#f3d77a,#b8892b);color:#1b1b1b;border-color:#fff}
.qh>div:first-child b{font-size:1.55rem;white-space:nowrap;line-height:2.6rem;margin-top:0}
.qh .deb small{color:#1b1b1b}.qh .deb b{font-size:2.6rem}
body.t-nuit .qdate{color:#f6e7b4}
@media(max-width:380px){.qdate{font-size:1.3rem}.qh>div:first-child b{font-size:1.2rem;line-height:2.1rem}.qh .deb b{font-size:2.1rem}}
.pay .num{font-size:1.25rem;font-weight:600;letter-spacing:.04em}.pay .fees{color:#a0371b;font-weight:600}.pay .btn{justify-self:start;margin-top:6px}
body.t-nuit .pay{background:#1f1f26;border-color:#4a4330}body.t-nuit .pay .fees{color:#ff9a7a}
.hint{display:block;margin:-4px 0 10px;color:#6b5a24}
.pager{display:flex;justify-content:space-between;align-items:center;gap:10px;margin:16px 0;text-align:center}.pager .btn{margin:0}
body.t-nuit .pager{color:#f1ead6}
.ovl{position:fixed;inset:0;z-index:99;background:#000a;display:flex;align-items:center;justify-content:center;padding:18px;animation:fade .25s}
.dlg{background:#fffdf7;border:2px solid var(--or2);border-radius:22px;padding:26px 22px;max-width:420px;width:100%;text-align:center;box-shadow:0 20px 60px #0007;animation:pop .35s cubic-bezier(.2,1.3,.4,1)}
.dlg h2{font-family:Cinzel,Georgia,serif;margin:.4em 0 .3em;font-size:1.35rem}.dlg p{margin:.5em 0}
.chk{width:84px;height:84px;margin:0 auto}.chk svg{width:100%;height:100%}
.chk circle{fill:#e4f4e8;stroke:#2e7d4a;stroke-width:3;stroke-dasharray:152;stroke-dashoffset:152;animation:draw .5s .1s forwards}
.chk path{fill:none;stroke:#2e7d4a;stroke-width:5;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:40;stroke-dashoffset:40;animation:draw .4s .5s forwards}
@keyframes draw{to{stroke-dashoffset:0}}@keyframes fade{from{opacity:0}}@keyframes pop{from{transform:scale(.85);opacity:0}}
body.t-nuit .dlg{background:#1f1f26;border-color:#4a4330;color:#f1ead6}
@media(prefers-reduced-motion:reduce){.dlg,.ovl,.chk circle,.chk path{animation:none}.chk circle,.chk path{stroke-dashoffset:0}}
/* mode nuit v2 : contrastes et cohérence */
html:has(body.t-nuit){color-scheme:dark}
body.t-nuit a{color:#e6c569}body.t-nuit a.btn{color:inherit}
body.t-nuit .hint,body.t-nuit label,body.t-nuit small{color:#d8ccaa}
body.t-nuit .hint b{color:#f6e7b4}
body.t-nuit button,body.t-nuit .btn{box-shadow:none}
body.t-nuit button:not(.btn){background:linear-gradient(180deg,#e6c569,#b8892b);color:#1b1b1b}
body.t-nuit input::placeholder{color:#8d8571}
body.t-nuit input:focus,body.t-nuit select:focus{outline:2px solid #e6c569;border-color:#e6c569}
body.t-nuit .btn.or{background:linear-gradient(180deg,#e6c569,#b8892b);color:#1b1b1b}
body.t-nuit .btn.out,body.t-nuit .nav .btn,body.t-nuit .filtres .btn{background:#26262e;color:#f1ead6;border:1px solid #4a4330}
body.t-nuit .btn.out:hover,body.t-nuit .nav .btn:hover,body.t-nuit .filtres .btn:hover{background:#31313b}
body.t-nuit .btn.sm.pay{background:#16351f;color:#8fe0a6;border:1px solid #2c5a3a}
body.t-nuit .btn.sm.wa,body.t-nuit .btn.wa{background:#128c4a;color:#fff;border:0}
body.t-nuit .btn.sm.wa{background:#16351f;color:#8fe0a6;border:1px solid #2c5a3a}
body.t-nuit .btn.del,body.t-nuit .nav .btn.del{background:#3a1c1c;color:#ff9a90;border:1px solid #6b2f2f}
body.t-nuit .btn.del:hover{background:#4a2323}
body.t-nuit #val,body.t-nuit .card .btn.xl{background:#2e7d4a!important;color:#fff!important}
body.t-nuit .tag{border:1px solid transparent}
body.t-nuit .att{background:#3a1c1c;color:#ffb0a8;border-color:#6b2f2f}
body.t-nuit .ok{background:#16351f;color:#8fe0a6;border-color:#2c5a3a}
body.t-nuit .cm{background:#2c2147;color:#cdb8ff;border-color:#4a3a7a}
body.t-nuit .in{background:#14294a;color:#9cc4ff;border-color:#2b4a7a}
body.t-nuit .err{color:#ff8a80}
body.t-nuit .pay{background:#1f1f26;border-color:#4a4330}body.t-nuit .pay b{color:#f6e7b4}
body.t-nuit .pill{background:#14141a;border:1px solid #4a4330}
body.t-nuit .badge{background:#14141a}
body.t-nuit .stats b{color:#f6e7b4}
body.t-nuit table{color:#f1ead6}
body.t-nuit tr{background:#1f1f26!important}
body.t-nuit tr.np td{background:#2a1c1e!important}body.t-nuit tr.pp td{background:#17261c!important}
body.t-nuit select option{background:#15151a;color:#f1ead6}
body.t-nuit .chk circle{fill:#16351f;stroke:#5fcf85}body.t-nuit .chk path{stroke:#5fcf85}
body.t-nuit .dlg h2{color:#f6e7b4}
body.t-nuit h1{filter:none}
body.t-nuit #eye{color:#e6c569!important;background:none!important}
body.t-nuit ::selection{background:#e6c569;color:#1b1b1b}
button.load{opacity:.75;cursor:wait;pointer-events:none}
button.load::before{content:"";display:inline-block;width:.9em;height:.9em;margin-right:.55em;vertical-align:-.1em;
border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
</style></head><body class="t-{{ theme }}"><div class="tools noprint">
<a href="{{ url_for('set_lang', l='fr') }}" class="{{ 'on' if lang=='fr' }}">FR</a><a href="{{ url_for('set_lang', l='en') }}" class="{{ 'on' if lang=='en' }}">EN</a>
<a href="{{ url_for('set_theme', t='next') }}" title="{{ T('Changer le fond','Change background') }}">🎨</a></div>
<div class="wrap {{ cls or '' }}">
{{ body|safe }}
<script>
document.addEventListener('submit',function(e){if(e.defaultPrevented)return;var f=e.target,b=f.querySelector('button:not([type=button])');
if(!b||f.dataset.busy)return;f.dataset.busy=1;b.classList.add('load');
var t=b.textContent.trim();var en='{{ lang }}'==='en';b.textContent=(/Pay|Paid/.test(t)?(en?'Validating…':'Validation…'):/^Entrer|^Enter$/.test(t)?(en?'Signing in…':'Connexion…'):(en?'Loading…':'Chargement…'))});
document.addEventListener('change',function(e){if(e.target.name!=='categorie')return;
var m=e.target.form&&e.target.form.querySelector('[name=montant]');
if(m&&['','5000','10000'].indexOf(m.value)>-1)m.value=e.target.value==='Comité'?10000:5000});
window.addEventListener('pageshow',function(e){if(e.persisted)location.reload()});
</script>
</div></body></html>"""


def page(body, cls=""):
    return render_template_string(BASE, body=body, cls=cls)


# ---------- public ----------
@app.route("/", methods=["GET", "POST"])
def accueil():
    erreur = ""
    if not ouvert():
        return page(render_template_string("""<p class="script">{{ T('Soirée de célébration','Celebration evening') }}</p><h1>TOUT EN BLANC</h1>
<div class="card center"><h2>{{ T('Inscriptions closes','Registration is closed') }}</h2>
<p>{{ T('Les inscriptions se sont terminées le 22 déc. 2026. Pour toute question :','Registration ended on 22 Dec 2026. For any question:') }} {{ num }}</p>
<p><a class="btn or" href="{{ url_for('mon_billet') }}">🎫 {{ T('Retrouver mon billet','Find my ticket') }}</a></p></div>""", num=NUM_PAIEMENT))
    if request.method == "POST":
        nom = request.form["nom"].strip()
        tel = tel_norm(request.form["telephone"])
        if len(nom) < 3:
            erreur = T("Nom et prénom requis.", "A full name is required.")
        elif not tel:
            erreur = T("Numéro invalide : un numéro camerounais comporte 9 chiffres et commence par 6 (ex. 6XX XXX XXX).",
                       "Invalid number: a Cameroonian number has 9 digits and starts with 6 (e.g. 6XX XXX XXX).")
        elif tel_existe(tel):
            erreur = T("Ce numéro est déjà enregistré. Si c'est bien toi, contacte l'organisateur au " + NUM_PAIEMENT + ".",
                       "This number is already registered. If it is you, please contact the organizer at " + NUM_PAIEMENT + ".")
        elif nom_existe(nom):
            erreur = T("Ce nom est déjà enregistré. Si c'est bien toi, contacte l'organisateur au " + NUM_PAIEMENT + ".",
                       "This name is already registered. If it is you, please contact the organizer at " + NUM_PAIEMENT + ".")
        else:
            ref = ref_unique()
            db().execute("INSERT INTO participants(ref,nom,telephone,cree_le,categorie) VALUES(?,?,?,?,?)",
                         (ref, nom, tel, now(), categorie_form()))
            db().commit()
            return redirect(url_for("demande", ref=ref, ok=1))
    return page(render_template_string("""
<p class="sub">{{ T('La Jeunesse de','The Youth of') }}<br><b style="font-size:1.05rem;letter-spacing:.2em">Kotto Bonamoussadi</b><br>{{ T('présente · édition 2026','presents · 2026 edition') }}</p>
<p class="script">{{ T('Soirée de célébration','Celebration evening') }}</p>
<h1>TOUT EN BLANC</h1>
<div class="quand"><div class="qdate">{{ T('Jeudi 24 décembre 2026','Thursday, December 24, 2026') }}</div>
<div class="qh"><div><small>{{ T('Installation','Setup') }}</small><b>{{ T('20h30 – 21h','8:30 – 9 PM') }}</b></div>
<div class="deb"><small>{{ T('Début','Start') }}</small><b>{{ T('21h','9 PM') }}</b></div></div></div>
<p class="sub">{{ T('Jeux · Loisirs · Danse · Défilés','Games · Leisure · Dance · Fashion shows') }}</p>
<div class="badge duo"><span>5 000<small>F · Standard</small></span><span>10 000<small>F · {{ T("Comité","Committee") }}</small></span></div>
{{ compte|safe }}
<div class="alerte center"><b>🚨 {{ T('Paiement uniquement par Orange Money : 688 146 222','Payment by Orange Money only: 688 146 222') }}</b><br><small>{{ T("N'envoie rien à un autre numéro.","Do not send anything to another number.") }}</small></div>
<div class="card">
<b>{{ T('Réserve ta place','Book your spot') }}</b> <small>({{ T("jusqu'à ce soir, mardi 22 déc. à minuit",'until tonight, Tuesday Dec 22 at midnight') }})</small>
<form method="post">
<label>{{ T('Type de billet','Ticket type') }}</label>
<div class="choix">
<label><input type="radio" name="categorie" value="Standard" checked><span><b>{{ T('Billet Standard','Standard ticket') }}</b><em>{{ '{:,}'.format(prix).replace(',',' ') }} F CFA</em></span></label>
<label><input type="radio" name="categorie" value="Comité"><span><b>{{ T('Billet Comité','Committee ticket') }}</b><em>{{ '{:,}'.format(prix_c).replace(',',' ') }} F CFA</em></span></label></div>
<label>{{ T('Nom et prénom','First and last name') }}</label><input name="nom" required autocomplete="name" placeholder="{{ T('Ex. : Jean Mballa','e.g. Jean Mballa') }}">
<small class="hint">{{ T("Inscris-toi avec ton <b>nom et prénom tels qu'on te connaît</b>, pour éviter toute confusion.",'Register with your <b>first and last name as people know you</b>, to avoid any confusion.') }}</small>
<label>{{ T('Téléphone (WhatsApp)','Phone (WhatsApp)') }}</label><input name="telephone" type="tel" required placeholder="6XX XXX XXX" inputmode="numeric" pattern="[0-9 +]{9,17}" maxlength="17" title="9 chiffres, ex. 6XX XXX XXX">
{% if erreur %}<p class="err">{{ erreur }}</p>{% endif %}
<button>{{ T('Continuer','Continue') }}</button></form></div>
<p class="center noprint"><a href="{{ url_for('mon_billet') }}">🎫 {{ T('Déjà inscrit(e) et payé(e) ? Retrouver mon billet','Already registered and paid? Find my ticket') }}</a></p>
<p class="sub">{{ T('📍 À 100 m du Collège Pilote · Dress code #BLANC chic &amp; classe','📍 100 m from Collège Pilote · Dress code #WHITE chic &amp; classy') }}</p>
<p class="verse">{{ T("« L'Éternel a fait pour nous de grandes choses ; nous sommes dans la joie. » — Psaume 126:3",'“The LORD has done great things for us; we are glad.” — Psalm 126:3') }}</p>""", prix=PRIX, prix_c=PRIX_COMITE, erreur=erreur,
        compte=render_template_string(COMPTE, end=int(DEADLINE.timestamp() * 1000))))


@app.route("/demande/<ref>")
def demande(ref):
    p = db().execute("SELECT * FROM participants WHERE ref=?", (ref,)).fetchone() or abort(404)
    if p["statut"] == "paye":
        return redirect(url_for("billet", code=p["code"]))
    prix = prix_de(p["categorie"])
    return page(render_template_string("""
{% if ok %}<div class="ovl" id="okdlg" role="dialog" aria-modal="true" aria-labelledby="oktitle">
<div class="dlg"><div class="chk"><svg viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r="24"/><path d="M14 27l8 8 16-17"/></svg></div>
<h2 id="oktitle">{{ T('Enregistrement effectué !','Registration done!') }}</h2>
<p>{{ T('Ta réservation est bien enregistrée au nom de','Your booking is registered under the name') }} <b>{{ p.nom }}</b> ({{ p.ref }}).</p>
<p><b>{{ T("Inutile de t'inscrire une deuxième fois.","No need to register again.") }}</b></p>
<p><small>{{ T("Il te reste à payer et à envoyer ta capture d'écran pour recevoir ton billet.","You still need to pay and send your screenshot to receive your ticket.") }}</small></p>
<button type="button" id="okbtn" class="btn or">{{ T('Continuer','Continue') }} →</button></div></div>
<script>
(function(){var d=document.getElementById('okdlg'),b=document.getElementById('okbtn');
function fermer(){d.remove();document.body.style.overflow='';if(history.replaceState)history.replaceState(null,'',location.pathname)}
document.body.style.overflow='hidden';b.addEventListener('click',fermer);b.focus();
document.addEventListener('keydown',function(e){if(e.key==='Escape'&&document.getElementById('okdlg'))fermer()})})();
</script>{% endif %}
<p class="noprint" style="margin:6px 0 0"><a class="btn sm out" href="{{ url_for('accueil') }}">← {{ T('Retour','Back') }}</a></p>
<h1>{{ T('Presque fini,','Almost done,') }} {{ p.nom.split()[0] }}{{ T(' !','!') }}</h1>
<div class="card">
<p><span class="tag {{ 'cm' if p.categorie=='Comité' else 'att' }}">{{ T('Billet Comité','Committee ticket') if p.categorie=='Comité' else T('Billet Standard','Standard ticket') }}</span></p>
<div class="alerte"><b>🚨 {{ T('Paiement uniquement par Orange Money.','Payment by Orange Money only.') }}</b><br>{{ T("N'envoie rien à un autre numéro (risque d'arnaque signalé sur l'ancien numéro MTN).","Do not send anything to any other number (a scam risk was reported on the former MTN number).") }}</div>
<p>1. {{ T('Envoie','Send') }} <b>{{ prix }} F CFA</b> {{ T('par Orange Money au numéro suivant :','by Orange Money to this number:') }}</p>
{% for op,n,tit,tel,col in comptes %}<div class="pay"><span class="lg om" aria-hidden="true">OM</span><b>{{ op }}</b><span class="num">{{ n }}</span><small>{{ tit }}</small>
<button type="button" class="btn sm out" onclick="navigator.clipboard.writeText('{{ n.replace(' ','') }}');this.textContent='{{ T('✔ Copié','✔ Copied') }}'">{{ T('📋 Copier le numéro','📋 Copy the number') }}</button></div>{% endfor %}
<p>2. {{ T('Mets cette référence en motif/message :','Put this reference in the payment note/message:') }}</p>
<p class="big"><b id="ref">{{ p.ref }}</b></p>
<button type="button" class="btn sm out" onclick="navigator.clipboard.writeText('{{ p.ref }}');this.textContent='{{ T('✔ Copiée','✔ Copied') }}'">{{ T('📋 Copier la référence','📋 Copy the reference') }}</button>
<p>3. {{ T("Après ton dépôt, fais une <b>capture d'écran</b> de la confirmation (SMS ou écran de l'application) et <b>envoie-la par WhatsApp au</b> <b>693 012 976</b> (bouton ci-dessous).",'After your payment, take a <b>screenshot</b> of the confirmation (SMS or app screen) and <b>send it on WhatsApp to</b> <b>693 012 976</b> (button below).') }}</p>
<p>4. {{ T("Dès que l'organisateur confirme le paiement, ton <b>billet électronique</b> apparaît sur cette page (garde ce lien) ou t'est envoyé sur WhatsApp.",'As soon as the organizer confirms your payment, your <b>electronic ticket</b> appears on this page (keep this link) or is sent to you on WhatsApp.') }}</p>
<p><i>{{ T("Sans paiement confirmé, aucun billet n'est délivré.",'No ticket is issued without a confirmed payment.') }}</i></p>
<a class="btn or" href="">{{ T('🔄 Actualiser','🔄 Refresh') }}</a>
<p class="hint" style="margin:10px 0 4px"><b>{{ T("J'ai payé — envoyer la capture par WhatsApp :",'I have paid — send the screenshot on WhatsApp:') }}</b></p>
{% for aff,wa in wa_caps %}<a class="btn wa" style="margin-bottom:6px" href="https://wa.me/{{ wa }}?text={{ msg }}">📲 WhatsApp {{ aff }}</a>{% endfor %}
<p><a class="btn out" href="{{ url_for('accueil') }}">← {{ T("Retour à l'accueil","Back to home") }}</a></p></div>""", p=p, ok=request.args.get("ok") == "1", prix=prix, num=NUM_PAIEMENT, comptes=COMPTES_PAIEMENT, wa_caps=WA_CAPTURES,
        numwa="".join(c for c in NUM_PAIEMENT if c.isdigit()),
        msg=quote(T(f"Bonjour, j'ai payé {prix} F CFA pour la soirée Tout en Blanc. Nom : {p['nom']}. Référence : {p['ref']}. (Capture d'écran du paiement jointe)",
                    f"Hello, I paid {prix} F CFA for the Tout en Blanc party. Name: {p['nom']}. Reference: {p['ref']}. (Screenshot of the payment attached)"))))


ESSAIS = {}  # IP -> [horodatages] des recherches ratées (limite simple, par instance)


def trop_d_essais():
    ip = request.remote_addr or "?"
    t = time.time()
    ESSAIS[ip] = [x for x in ESSAIS.get(ip, []) if t - x < 600]
    return len(ESSAIS[ip]) >= 10


def essai_rate():
    ESSAIS.setdefault(request.remote_addr or "?", []).append(time.time())
    time.sleep(0.8)


@app.route("/mon-billet", methods=["GET", "POST"])
def mon_billet():
    """Retrouver son billet : téléphone + référence TB-XXXX ; ou, si la référence est oubliée, nom + téléphone."""
    msg = ""
    oubli = request.args.get("oubli") == "1" or request.form.get("mode") == "oubli"
    if request.method == "POST":
        tel = tel_norm(request.form.get("telephone", ""))
        if trop_d_essais():
            msg = T("Trop d'essais. Réessaie dans 10 minutes ou contacte l'organisateur au " + NUM_PAIEMENT + ".",
                    "Too many attempts. Try again in 10 minutes or contact the organizer at " + NUM_PAIEMENT + ".")
        elif not tel:
            msg = T("Numéro invalide : 9 chiffres commençant par 6.", "Invalid number: 9 digits starting with 6.")
        else:
            p = None
            if oubli:
                k = cle_nom(request.form.get("nom", ""))
                p = next((r for r in db().execute("SELECT * FROM participants").fetchall()
                          if tel_norm(r["telephone"]) == tel and nom_proche(k, r["nom"])), None) if k else None
            else:
                ref = request.form.get("ref", "").strip().upper().replace(" ", "")
                if ref and not ref.startswith("TB-"):
                    ref = "TB-" + ref
                r = db().execute("SELECT * FROM participants WHERE ref=?", (ref,)).fetchone()
                p = r if r and tel_norm(r["telephone"]) == tel else None
            if not p:
                essai_rate()
                msg = T("Aucune inscription trouvée avec ces informations. Vérifie et réessaie.",
                        "No registration found with this information. Check and try again.")
            elif p["statut"] == "paye":
                return redirect(url_for("billet", code=p["code"]))
            else:
                return page(render_template_string("""<h1>{{ T('Inscription trouvée','Registration found') }}</h1>
<div class="card center"><p>✔ {{ T('Tu es bien inscrit(e), mais ton paiement n’a pas encore été validé par un organisateur.','You are registered, but your payment has not been validated by an organizer yet.') }}</p>
<p>{{ T('Ton billet apparaîtra ici dès la validation.','Your ticket will be available here once validated.') }}</p>
<a class="btn or" href="{{ url_for('demande', ref=p.ref) }}">{{ T('Voir comment payer','See how to pay') }}</a>
<p><a class="btn out" href="{{ url_for('accueil') }}">← {{ T('Retour','Back') }}</a></p></div>""", p=p))
    return page(render_template_string("""<p class="noprint" style="margin:6px 0 0"><a class="btn sm out" href="{{ url_for('accueil') }}">← {{ T('Retour','Back') }}</a></p>
<h1>{{ T('Retrouver mon billet','Find my ticket') }}</h1>
<div class="card">
{% if msg %}<p class="err"><b>{{ msg }}</b></p>{% endif %}
{% if not oubli %}
<form method="post"><input type="hidden" name="mode" value="ref">
<label>{{ T('Référence (reçue à l’inscription)','Reference (received at registration)') }}</label><input name="ref" required placeholder="TB-XXXX" autocomplete="off">
<label>{{ T('Téléphone utilisé à l’inscription','Phone used at registration') }}</label><input name="telephone" type="tel" required placeholder="6XX XXX XXX" inputmode="numeric">
<button>{{ T('Voir mon billet','Show my ticket') }}</button></form>
<p><a href="{{ url_for('mon_billet', oubli=1) }}">{{ T("J'ai oublié ma référence","I forgot my reference") }}</a></p>
{% else %}
<p>{{ T('Pas de référence ? Entre ton nom et ton téléphone, tels que tu les as saisis à l’inscription.','No reference? Enter your name and phone as entered at registration.') }}</p>
<form method="post"><input type="hidden" name="mode" value="oubli">
<label>{{ T('Nom et prénom','Full name') }}</label><input name="nom" required autocomplete="name">
<label>{{ T('Téléphone','Phone') }}</label><input name="telephone" type="tel" required placeholder="6XX XXX XXX" inputmode="numeric">
<button>{{ T('Chercher mon billet','Find my ticket') }}</button></form>
<p><a href="{{ url_for('mon_billet') }}">← {{ T("J'ai ma référence","I have my reference") }}</a></p>
{% endif %}
<p><small class="hint">{{ T("Le billet n'est disponible qu'après validation du paiement par un organisateur.","The ticket is only available after an organizer validates your payment.") }}</small></p></div>""", msg=msg, oubli=oubli))


@app.route("/billet/<code>")
def billet(code):
    p = db().execute("SELECT * FROM participants WHERE code=?", (code.upper(),)).fetchone() or abort(404)
    return page(render_template_string("""
<img src="{{ url_for('billet_png', code=p.code) }}" style="width:100%;border-radius:14px;box-shadow:0 8px 24px #b8892b44" alt="Billet">
<div class="center noprint">
<button class="btn wa" id="share">{{ T('📲 Envoyer sur WhatsApp','📲 Send on WhatsApp') }}</button><br>
<a class="btn or" href="{{ url_for('billet_png', code=p.code) }}?dl=1">{{ T("⬇ Télécharger l'image",'⬇ Download the image') }}</a>
</div>
<script>
document.getElementById('share').onclick=async()=>{
 const blob=await (await fetch("{{ url_for('billet_png', code=p.code) }}")).blob();
 const f=new File([blob],"billet-tout-en-blanc.png",{type:"image/png"});
 if(navigator.canShare&&navigator.canShare({files:[f]})){try{await navigator.share({files:[f],text:"{{ T('Mon billet - Soirée Tout en Blanc','My ticket - Tout en Blanc party') }}"});return}catch(e){return}}
 window.open("https://wa.me/?text="+encodeURIComponent("{{ T('Mon billet - Soirée Tout en Blanc','My ticket - Tout en Blanc party') }} : "+location.href));
};
</script>""", p=p))


FONTS = os.path.join(os.path.dirname(__file__), "fonts")


def _f(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def fabriquer_billet(p):
    W, H = 1080, 1620
    OR, OR2, NOIR = (184, 137, 43), (230, 197, 105), (27, 27, 27)
    img = Image.new("RGB", (W, H), (253, 250, 242))
    d = ImageDraw.Draw(img)
    # dégradé ivoire
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(255 - 12 * t), int(253 - 22 * t), int(246 - 50 * t)))
    # cadre or double
    d.rounded_rectangle((28, 28, W - 28, H - 28), 40, outline=OR, width=6)
    d.rounded_rectangle((48, 48, W - 48, H - 48), 32, outline=OR2, width=2)

    def centre(txt, y, font, fill, spacing=0):
        w = d.textlength(txt, font=font) + spacing * (len(txt) - 1)
        x = (W - w) / 2
        for ch in txt:
            d.text((x, y), ch, font=font, fill=fill)
            x += d.textlength(ch, font=font) + spacing

    centre(T("LA JEUNESSE DE", "THE YOUTH OF"), 100, _f("DejaVuSans-Bold.ttf", 26), NOIR, 6)
    centre("KOTTO BONAMOUSSADI", 140, _f("DejaVuSerif-Bold.ttf", 40), NOIR, 4)
    centre(T("Soirée de célébration", "Celebration evening"), 215, _f("LiberationSerif-Italic.ttf", 64), OR)
    # titre or avec ombre
    t = _f("DejaVuSerif-Bold.ttf", 130)
    for txt, y in (("TOUT EN", 290), ("BLANC", 420)):
        w = d.textlength(txt, font=t)
        d.text(((W - w) / 2 + 5, y + 5), txt, font=t, fill=(120, 85, 15))
        d.text(((W - w) / 2, y), txt, font=t, fill=OR)
    centre(T("BILLET DE CONFIRMATION", "CONFIRMATION TICKET"), 590, _f("DejaVuSans-Bold.ttf", 30), NOIR, 5)
    d.line((220, 650, W - 220, 650), fill=OR2, width=3)
    # nom
    nom = p["nom"].upper()
    fn = _f("DejaVuSerif-Bold.ttf", 54)
    while d.textlength(nom, font=fn) > W - 160 and fn.size > 28:
        fn = _f("DejaVuSerif-Bold.ttf", fn.size - 2)
    centre(nom, 690, fn, NOIR)
    # QR dans cadre
    qrimg = qrcode.make(p["code"], box_size=12, border=1).convert("RGB").resize((470, 470))
    d.rounded_rectangle((W / 2 - 270, 770, W / 2 + 270, 1310), 30, fill="white", outline=OR2, width=5)
    img.paste(qrimg, (int(W / 2 - 235), 805))
    centre(p["code"], 1322, _f("DejaVuSerif-Bold.ttf", 46), NOIR, 8)
    # bandeau info
    d.rounded_rectangle((90, 1395, W - 90, 1465), 35, fill=NOIR)
    centre(T("JEU. 24 DÉC. 2026  ·  21H  ·  DRESS CODE #BLANC", "THU. DEC 24, 2026  ·  9 PM  ·  DRESS CODE #WHITE"), 1414, _f("DejaVuSans-Bold.ttf", 26), OR2)
    centre(T("À 100 m du Collège Pilote  ·  Un seul passage par billet", "100 m from Collège Pilote  ·  One entry per ticket"), 1485, _f("LiberationSerif-Italic.ttf", 32), (90, 70, 20))
    centre(T(f"PAYÉ : {p['montant']} F CFA", f"PAID: {p['montant']} F CFA"), 1530, _f("DejaVuSans-Bold.ttf", 26), OR)
    return img


@app.route("/billet/<code>.png")
def billet_png(code):
    p = db().execute("SELECT * FROM participants WHERE code=?", (code.upper(),)).fetchone() or abort(404)
    buf = io.BytesIO()
    fabriquer_billet(p).save(buf, "PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", as_attachment=bool(request.args.get("dl")),
                     download_name=f"billet-{p['code']}.png")


@app.route("/qr/<code>.png")
def qr(code):
    img = qrcode.make(code.upper(), box_size=8, border=2)
    buf = io.BytesIO(); img.save(buf, "PNG"); buf.seek(0)
    return send_file(buf, mimetype="image/png")


# ---------- admin ----------
@app.route("/admin/login", methods=["GET", "POST"])
def login():
    err = ""
    if request.method == "POST":
        ok = authentifier(request.form.get("user", "")[:40], request.form.get("pw", ""))
        if ok:
            session.clear()
            session["admin"] = True
            session["op"], session["role"] = ok
            return redirect(url_for("admin"))
        time.sleep(0.6)
        err = T("Nom d'utilisateur ou mot de passe incorrect", "Incorrect username or password")
    return page(render_template_string("""<h1>{{ T('Organisateurs','Organizers') }}</h1><div class="card"><form method="post">
<label>{{ T("Nom d'utilisateur",'Username') }}</label>
<input name="user" required maxlength="40" autocomplete="username" autocapitalize="none" value="{{ op }}" autofocus>
<label>{{ T('Mot de passe','Password') }}</label>
<div style="position:relative"><input type="password" name="pw" id="pw" style="padding-right:56px">
<button type="button" id="eye" aria-label="{{ T('Afficher le mot de passe','Show password') }}" title="{{ T('Afficher / masquer','Show / hide') }}"
 style="position:absolute;right:6px;top:50%;transform:translateY(-50%);margin:0;padding:6px 10px;background:none;color:#1b1b1b;font-size:1.3rem;border-radius:8px">👁</button></div>
<script>document.getElementById('eye').onclick=function(){var i=document.getElementById('pw'),h=i.type==='password';
i.type=h?'text':'password';this.textContent=h?'🙈':'👁';this.setAttribute('aria-label',h?'{{ T('Masquer le mot de passe','Hide password') }}':'{{ T('Afficher le mot de passe','Show password') }}')}</script>
<p class="err">{{ err }}</p><button>{{ T('Entrer','Enter') }}</button></form></div>""", err=err, op=request.form.get("user", "")))


def cle_alpha(r):
    """Tri alphabétique français : sans accents ni majuscules (é = e, ç = c), œ = oe."""
    n = unicodedata.normalize("NFD", r["nom"].replace("œ", "oe").replace("Œ", "OE"))
    n = "".join(c for c in n if not unicodedata.combining(c))
    return (" ".join(n.casefold().split()), r["id"])


def cle_nom(nom):
    """Clé de comparaison des noms : sans accents, majuscules ni espaces en trop."""
    n = unicodedata.normalize("NFD", nom.replace("œ", "oe").replace("Œ", "OE"))
    n = "".join(c for c in n if not unicodedata.combining(c))
    return " ".join(n.casefold().split())


def nom_proche(saisi, enregistre):
    """Tolérant : même nom dans un autre ordre, nom partiel (prénom seul) ou petite faute de frappe."""
    import difflib
    a, b = cle_nom(saisi), cle_nom(enregistre)
    if not a or not b:
        return False
    if a == b:
        return True
    ta, tb = set(a.split()), set(b.split())
    if any(len(x) >= 3 and x in tb for x in ta):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8 or any(
        len(x) >= 4 and difflib.get_close_matches(x, list(tb), n=1, cutoff=0.8) for x in ta)


def ref_unique():
    """Référence TB-XXXX qui n'existe pas encore (évite les collisions au hasard)."""
    while True:
        ref = "TB-" + secrets.token_hex(2).upper()
        if not db().execute("SELECT 1 FROM participants WHERE ref=?", (ref,)).fetchone():
            return ref


def tel_norm(tel):
    """Numéro camerounais mobile : 9 chiffres commençant par 6 (indicatif 237 / +237 / 00237 accepté). None si invalide."""
    d = "".join(c for c in tel if c.isdigit())
    if d.startswith("00237"):
        d = d[5:]
    elif d.startswith("237") and len(d) == 12:
        d = d[3:]
    return d if len(d) == 9 and d[0] == "6" else None


def tel_existe(tel):
    return any(tel_norm(r["telephone"]) == tel for r in db().execute("SELECT telephone FROM participants").fetchall())


def nom_existe(nom):
    k = cle_nom(nom)
    return any(cle_nom(r["nom"]) == k for r in db().execute("SELECT nom FROM participants").fetchall())


def filtrer(rows, f):
    """Listes : payes = payés ; cp = membres du comité payés ; np = inscrits non payés."""
    if f == "payes":
        return [r for r in rows if r["statut"] == "paye"]
    if f == "cp":
        return [r for r in rows if r["statut"] == "paye" and r["categorie"] == "Comité"]
    if f == "np":
        return [r for r in rows if r["statut"] != "paye"]
    return rows


def montant_form():
    try:
        m = int(float(request.form.get("montant", PRIX)))
    except ValueError:
        m = PRIX
    return m if 0 <= m <= 1_000_000 else PRIX


def categorie_form():
    return "Comité" if request.form.get("categorie") == "Comité" else "Standard"


def wa_link(r):
    tel = "".join(c for c in r["telephone"] if c.isdigit())
    if not tel.startswith("237"):
        tel = "237" + tel
    msg = T(f"Bonjour {r['nom']}, ton paiement est confirmé ✔ Voici ton billet pour la soirée "
            f"Tout en Blanc : {request.host_url}billet/{r['code']}",
            f"Hello {r['nom']}, your payment is confirmed ✔ Here is your ticket for the "
            f"Tout en Blanc party: {request.host_url}billet/{r['code']}")
    return f"https://wa.me/{tel}?text={quote(msg)}"


def retour_admin():
    """Revient sur la liste telle qu'elle était (page, filtre, recherche) après une action."""
    ref = request.referrer or ""
    u = urlparse(ref)
    if u.netloc == request.host and u.path == "/admin":
        return redirect(ref)
    return redirect(url_for("admin"))


@app.route("/admin")
@admin_required
def admin():
    q = request.args.get("q", "").strip()
    f = request.args.get("f", "")
    rows = db().execute("""SELECT * FROM participants WHERE LOWER(nom) LIKE LOWER(?) OR telephone LIKE ? OR ref LIKE ?
                           """, (f"%{q}%",) * 3).fetchall()
    rows = filtrer(rows, f)
    rows.sort(key=cle_alpha)
    total_liste = len(rows)
    pages = max(1, -(-total_liste // PAR_PAGE))
    try:
        pg = min(max(int(request.args.get("p", 1)), 1), pages)
    except ValueError:
        pg = 1
    rows = rows[(pg - 1) * PAR_PAGE: pg * PAR_PAGE]
    st = db().execute("""SELECT COUNT(*) total, COALESCE(SUM(CASE WHEN statut='paye' THEN 1 ELSE 0 END),0) payes, COALESCE(SUM(montant),0) caisse,
                         COALESCE(SUM(CASE WHEN entre_le IS NOT NULL THEN 1 ELSE 0 END),0) entres,
                         COALESCE(SUM(CASE WHEN statut='paye' AND categorie='Comité' THEN 1 ELSE 0 END),0) comite FROM participants""").fetchone()
    return page(render_template_string("""
<h1>{{ T('Tableau de bord','Dashboard') }}</h1>
<div class="nav noprint">
<a class="btn scan" href="{{ url_for('scan') }}">{{ T("📷 Scanner à l'entrée",'📷 Entrance scanner') }}</a>
<a class="btn xl" href="{{ url_for('export', f=f) }}">{{ T('📊 Fichier Excel','📊 Excel file') }}{% if f %}<br><small>{{ {'payes':T('(payés)','(paid)'),'cp':T('(comité payés)','(paid committee)'),'np':T('(non payés)','(unpaid)')}[f] }}</small>{% endif %}</a>
<a class="btn xl" href="{{ url_for('export_word', f=f or 'payes') }}">{{ T('📝 Liste Word','📝 Word list') }}<br><small>{{ T('(payés)','(paid)') if not f or f=='payes' else T('(filtre actuel)','(current filter)') }}</small></a>
<a class="btn rf" href="{{ url_for('admin', q=q, f=f) }}">{{ T('🔄 Actualiser','🔄 Refresh') }}</a>
{% if role=='admin' %}<a class="btn del" href="{{ url_for('vider') }}">{{ T('🧹 Vider la liste','🧹 Clear the list') }}</a>{% endif %}
<a class="btn out" href="{{ url_for('logout') }}">{{ T('Déconnexion','Log out') }} ({{ op }})</a></div>
{% if msg %}<div class="card" style="border-color:var(--or);font-weight:600">{{ msg }}</div>{% endif %}
<div class="stats">
<div><b>{{ st.total }}</b><span>{{ T('Inscrits','Registered') }}</span></div>
<div><b>{{ st.payes or 0 }}</b><span>{{ T('Payés','Paid') }}</span></div>
<div><b>{{ st.caisse }} F</b><span>{{ T('Caisse','Cash collected') }}</span></div>
<div><b>{{ st.entres or 0 }}</b><span>{{ T('Entrés','Entered') }}</span></div></div>
<p class="center" style="margin:0 0 12px"><small>{{ T('Comité','Committee') }} : <b>{{ st.comite or 0 }}</b> · Standard : <b>{{ (st.payes or 0) - (st.comite or 0) }}</b> {{ T('(payés)','(paid)') }}</small></p>
<div class="card"><b>{{ T('Ajouter un participant déjà payé (espèces)','Add an already-paid participant (cash)') }}</b>
<form method="post" action="{{ url_for('ajout') }}" class="addf">
<div><label>{{ T('Nom','Name') }}</label><input name="nom" required></div>
<div><label>{{ T('Téléphone','Phone') }}</label><input name="telephone" type="tel" required></div>
<div><label>{{ T('Montant payé (F CFA)','Amount paid (F CFA)') }}</label>
<input name="montant" type="number" min="0" step="500" value="{{ prix }}" list="montants" required></div>
<datalist id="montants"><option value="5000"><option value="10000"></datalist>
<div><label>{{ T('Catégorie','Category') }}</label>
<select name="categorie"><option value="Standard">Standard</option><option value="Comité">{{ T('Comité','Committee') }}</option></select></div>
<button class="btn sm pay" style="margin:0">{{ T('Créer + billet','Create + ticket') }}</button></form></div>
<div class="filtres noprint">
<a class="btn out {{ 'act' if not f }}" href="{{ url_for('admin', q=q) }}">{{ T('Tous','All') }} ({{ st.total }})</a>
<a class="btn out {{ 'act' if f=='payes' }}" href="{{ url_for('admin', q=q, f='payes') }}">{{ T('✔ Payés','✔ Paid') }} ({{ st.payes or 0 }})</a>
<a class="btn out {{ 'act' if f=='np' }}" href="{{ url_for('admin', q=q, f='np') }}">{{ T('✖ Non payés','✖ Unpaid') }} ({{ st.total - (st.payes or 0) }})</a>
<a class="btn out {{ 'act' if f=='cp' }}" href="{{ url_for('admin', q=q, f='cp') }}">{{ T('★ Comité payés','★ Paid committee') }} ({{ st.comite or 0 }})</a></div>
<p class="center noprint" style="margin:6px 0"><small>{{ total_liste }} {{ T('personne(s) dans cette liste · le fichier Excel suit la liste choisie','person(s) in this list · the Excel file follows the chosen list') }}</small></p>
<form><input type="hidden" name="f" value="{{ f }}"><input name="q" value="{{ q }}" placeholder="{{ T('Rechercher nom / tél / réf','Search name / phone / ref') }}"></form>
<table><tr><th>{{ T('Réf','Ref') }}</th><th>{{ T('Nom','Name') }}</th><th>{{ T('Statut','Status') }}</th><th></th></tr>
{% for r in rows %}<tr class="{{ 'pp' if r.statut=='paye' else 'np' }}"><td>{{ r.ref }}</td><td>{{ r.nom }}<br><small>{{ r.telephone }}</small><br><small class="dt">📅 {{ T('Inscrit le','Registered on') }} {{ dt(r.cree_le) }}</small></td>
<td>{% if r.statut=='paye' %}<span class="tag ok">{{ T('✔ PAYÉ','✔ PAID') }}</span><br><small>{{ r.montant }} F · {{ T('Espèces','Cash') if r.mode_paiement=='Espèces' else (r.mode_paiement or '') }}</small>
{% else %}<span class="tag att">{{ T('✖ NON PAYÉ','✖ UNPAID') }}</span><br><small>{{ T('À payer','To pay') }} : <b>{{ prix_c if r.categorie=='Comité' else prix }} F</b></small>{% endif %}
{% if r.valide_par %}<br><small>{{ T('Validé par','Validated by') }} <b>{{ r.valide_par }}</b></small>{% endif %}
{% if r.categorie=='Comité' %}<br><span class="tag cm">{{ T('★ Comité','★ Committee') }}</span>{% endif %}
{% if r.entre_le %}<br><span class="tag in">{{ T('🚪 Entré','🚪 Entered') }} {{ r.entre_le[11:16] }}</span>{% endif %}</td>
<td><div class="acts">{% if r.statut=='paye' %}<a class="btn sm out" href="{{ url_for('billet', code=r.code) }}">{{ T('🎫 Billet','🎫 Ticket') }}</a>
<a class="btn sm out" href="{{ url_for('billet_png', code=r.code) }}?dl=1">{{ T('⬇ Image','⬇ Image') }}</a>
<a class="btn sm wa" href="{{ wa(r) }}">📲 WhatsApp</a>
{% if role=='admin' %}<form method="post" action="{{ url_for('modifier_montant', pid=r.id) }}">
<select name="categorie" style="width:auto;padding:6px"><option value="Standard" {{ 'selected' if r.categorie!='Comité' }}>Standard</option><option value="Comité" {{ 'selected' if r.categorie=='Comité' }}>{{ T('Comité','Committee') }}</option></select>
<input name="montant" type="number" min="0" step="500" value="{{ r.montant or prix }}" list="montants" title="{{ T('Montant payé (F CFA)','Amount paid (F CFA)') }}" style="width:105px;padding:6px">
<button class="btn sm out">{{ T('✎ Modifier','✎ Edit') }}</button></form>{% endif %}
<form method="post" action="{{ url_for('annuler', pid=r.id) }}" onsubmit='return confirm({{ T("Annuler la validation de","Cancel the validation of")|tojson }} + " " + {{ r.nom|tojson }} + " ?\\n\\n" + {{ T("Le billet sera invalidé et la personne repassera en « non payé ».","The ticket will be void and the person goes back to unpaid.")|tojson }})'>
<button class="btn sm out">{{ T('↩ Annuler la validation','↩ Cancel validation') }}</button></form>
{% else %}<form method="post" action="{{ url_for('valider', pid=r.id) }}"
 onsubmit='return confirm({{ T("Valider le paiement de","Confirm the payment of")|tojson }} + " " + {{ r.nom|tojson }} + " (" + {{ r.ref|tojson }} + ") ?\\n\\n" + this.montant.value + " F CFA · " + this.categorie.value + " · " + this.mode.value + "\\n\\n" + {{ T("Vérifie bien le SMS de paiement. Une fois validé, ce participant ne pourra plus être supprimé.", "Check the payment SMS carefully. Once validated, this participant can no longer be deleted.")|tojson }})'>
<select name="mode" style="width:auto;padding:6px"><option value="Orange Money">Orange Money</option><option value="MTN MoMo">MTN MoMo</option><option value="Espèces">{{ T('Espèces','Cash') }}</option></select>
<select name="categorie" style="width:auto;padding:6px"><option value="Standard" {{ 'selected' if r.categorie!='Comité' }}>Standard</option><option value="Comité" {{ 'selected' if r.categorie=='Comité' }}>{{ T('Comité','Committee') }}</option></select>
<input name="montant" type="number" min="0" step="500" value="{{ prix_c if r.categorie=='Comité' else prix }}" list="montants" title="{{ T('Montant payé (F CFA)','Amount paid (F CFA)') }}" style="width:105px;padding:6px">
<input name="refp" placeholder="{{ T('ID transaction','Transaction ID') }}" style="width:120px;padding:6px">
<button class="btn sm pay">{{ T('✔ Payé','✔ Paid') }}</button></form>{% endif %}
{% if r.statut!='paye' and role=='admin' %}<form method="post" action="{{ url_for('changer_categorie', pid=r.id) }}"
 onsubmit='return confirm({{ T("Changer le billet de","Change the ticket of")|tojson }} + " " + {{ r.nom|tojson }} + " → " + this.categorie.value + " ?")'>
<select name="categorie" style="width:auto;padding:6px"><option value="Standard" {{ 'selected' if r.categorie!='Comité' }}>Standard ({{ prix }} F)</option><option value="Comité" {{ 'selected' if r.categorie=='Comité' }}>{{ T('Comité','Committee') }} ({{ prix_c }} F)</option></select>
<button class="btn sm out">{{ T('✎ Changer le billet','✎ Change ticket') }}</button></form>{% endif %}
{% if r.statut!='paye' %}<form method="post" action="{{ url_for('supprimer', pid=r.id) }}"
 onsubmit='return confirm({{ T("Supprimer","Delete")|tojson }} + " " + {{ r.nom|tojson }} + " (" + {{ r.ref|tojson }} + ") ? " + {{ T("Action définitive.","This cannot be undone.")|tojson }})'>
<button class="btn sm del">{{ T('🗑 Supprimer','🗑 Delete') }}</button></form>{% endif %}</div></td></tr>{% endfor %}</table>
{% if pages > 1 %}<div class="pager noprint">
{% if pg > 1 %}<a class="btn out" href="{{ url_for('admin', q=q, f=f, p=pg-1) }}">← {{ T('Précédents','Previous') }}</a>{% else %}<span></span>{% endif %}
<span>{{ T('Page','Page') }} <b>{{ pg }}</b> / {{ pages }}<br><small>{{ (pg-1)*per+1 }}–{{ [pg*per, total_liste]|min }} {{ T('sur','of') }} {{ total_liste }}</small></span>
{% if pg < pages %}<a class="btn out" href="{{ url_for('admin', q=q, f=f, p=pg+1) }}">{{ T('Suivants','Next') }} {{ per }} →</a>{% else %}<span></span>{% endif %}</div>{% endif %}""",
        rows=rows, st=st, q=q, f=f, pg=pg, pages=pages, per=PAR_PAGE, total_liste=total_liste, prix=PRIX, prix_c=PRIX_COMITE, wa=wa_link, dt=date_fr, op=session.get("op", ""), msg=session.pop("msg", ""), role=session.get("role")), "wide")


@app.route("/admin/ajout", methods=["POST"])
@admin_required
def ajout():
    nom = request.form["nom"].strip()
    if nom_existe(nom):
        session["msg"] = str(T(f"« {nom} » est déjà enregistré : aucun doublon créé.", f"“{nom}” is already registered: no duplicate created."))
        return retour_admin()
    tel = tel_norm(request.form["telephone"])
    if not tel:
        session["msg"] = str(T("Numéro invalide : 9 chiffres commençant par 6.", "Invalid number: 9 digits starting with 6."))
        return retour_admin()
    if tel_existe(tel):
        session["msg"] = str(T(f"Le numéro {tel} est déjà enregistré : aucun doublon créé.", f"Number {tel} is already registered: no duplicate created."))
        return retour_admin()
    ref = ref_unique()
    pid = db().insert("INSERT INTO participants(ref,nom,telephone,cree_le) VALUES(?,?,?,?)",
                      (ref, nom, tel, now()))
    emettre_billet(pid, montant_form(), "Espèces", "", categorie_form())
    return retour_admin()


@app.route("/admin/valider/<int:pid>", methods=["POST"])
@admin_required
def valider(pid):
    p = db().execute("SELECT statut FROM participants WHERE id=?", (pid,)).fetchone() or abort(404)
    if p["statut"] != "paye":
        emettre_billet(pid, montant_form(), request.form.get("mode", ""), request.form.get("refp", "").strip(), categorie_form())
    return retour_admin()


@app.route("/admin/montant/<int:pid>", methods=["POST"])
@admin_only
def modifier_montant(pid):
    db().execute("UPDATE participants SET montant=?, categorie=? WHERE id=? AND statut='paye'",
                 (montant_form(), categorie_form(), pid))
    db().commit()
    return retour_admin()


@app.route("/admin/categorie/<int:pid>", methods=["POST"])
@admin_only
def changer_categorie(pid):
    """Corrige le type de billet d'une personne NON payée (le montant à payer suit la catégorie)."""
    r = db().execute("SELECT nom, statut FROM participants WHERE id=?", (pid,)).fetchone() or abort(404)
    cat = categorie_form()
    if r["statut"] == "paye":
        session["msg"] = str(T("Cette personne a déjà payé : utilise « ✎ Modifier ».", "This person already paid: use “✎ Edit”."))
    else:
        db().execute("UPDATE participants SET categorie=? WHERE id=? AND statut!='paye'", (cat, pid))
        db().commit()
        session["msg"] = str(T(f"{r['nom']} : billet {cat} — à payer {prix_de(cat)} F CFA.",
                               f"{r['nom']}: {cat} ticket — to pay {prix_de(cat)} F CFA."))
    return retour_admin()


@app.route("/admin/annuler/<int:pid>", methods=["POST"])
@admin_required
def annuler(pid):
    """Annule la validation d'un paiement : retour à « non payé », billet invalidé."""
    p = db().execute("SELECT nom FROM participants WHERE id=? AND statut='paye'", (pid,)).fetchone()
    if p:
        db().execute("""UPDATE participants SET statut='en_attente', montant=NULL, mode_paiement=NULL, ref_paiement=NULL,
                        valide_le=NULL, code=NULL, valide_par=NULL, entre_le=NULL WHERE id=?""", (pid,))
        db().commit()
        session["msg"] = str(T(f"Validation annulée pour {p['nom']} : le billet est invalide.", f"Validation cancelled for {p['nom']}: the ticket is void."))
    return retour_admin()


@app.route("/admin/supprimer/<int:pid>", methods=["POST"])
@admin_required
def supprimer(pid):
    # Un paiement validé ne se supprime plus (évite les erreurs) ; "Vider la liste" reste possible.
    db().execute("DELETE FROM participants WHERE id=? AND statut<>'paye'", (pid,))
    db().commit()
    return retour_admin()


@app.route("/admin/vider", methods=["GET", "POST"])
@admin_only
def vider():
    n = db().execute("SELECT COUNT(*) n FROM participants").fetchone()["n"]
    err = ""
    if request.method == "POST":
        if request.form.get("confirm", "").strip().upper() in ("VIDER", "CLEAR"):
            db().execute("DELETE FROM participants")
            db().commit()
            return redirect(url_for("admin"))
        err = T("Tape exactement VIDER pour confirmer.", "Type exactly CLEAR to confirm.")
    return page(render_template_string("""<h1>{{ T('Vider la liste','Clear the list') }}</h1>
<div class="card center"><p class="big err">⚠ {{ n }} {{ T('participant(s) seront supprimés','participant(s) will be deleted') }}</p>
<p>{{ T('Inscrits, payés et entrées : tout sera effacé, et <b>tous les billets déjà envoyés deviendront invalides</b>. Action définitive.','Registered, paid and entered: everything will be erased, and <b>all tickets already sent will become invalid</b>. This cannot be undone.') }}</p>
<p><b>1.</b> {{ T("Télécharge d'abord une sauvegarde :",'First download a backup:') }}</p>
<a class="btn xl" href="{{ url_for('export') }}">{{ T("📊 Télécharger l'Excel actuel",'📊 Download the current Excel') }}</a>
<form method="post"><p><b>2.</b> {{ T('Puis tape <b>VIDER</b> pour confirmer :','Then type <b>CLEAR</b> to confirm:') }}</p>
<input name="confirm" autocomplete="off" placeholder="{{ T('VIDER','CLEAR') }}" style="text-align:center">
{% if err %}<p class="err">{{ err }}</p>{% endif %}
<button class="btn del" style="width:100%">{{ T('🧹 Vider définitivement','🧹 Clear permanently') }}</button></form>
<a class="btn out" href="{{ url_for('admin') }}" style="margin-top:12px">{{ T('← Annuler','← Cancel') }}</a></div>""", n=n, err=err))


@app.route("/admin/scan")
@admin_required
def scan():
    return page(render_template_string("""<h1>{{ T("Contrôle d'entrée",'Entrance check') }}</h1>
<div class="card center">
<video id="v" style="width:100%;border-radius:10px;background:#000;min-height:200px" playsinline muted></video>
<canvas id="cv" style="display:none"></canvas>
<p id="cam" class="sub">{{ T('📷 Démarrage de la caméra…','📷 Starting the camera…') }}</p>
<button type="button" class="btn sm scan" id="restart">{{ T('📷 Relancer la caméra','📷 Restart the camera') }}</button>
<label class="center">{{ T("ou photographier / choisir l'image du QR code",'or take a photo / choose the QR code image') }}</label>
<input type="file" id="img" accept="image/*" capture="environment">
<label class="center">{{ T('ou saisir le code du billet','or type the ticket code') }}</label>
<input id="c" placeholder="{{ T('CODE DU BILLET','TICKET CODE') }}" autocapitalize="characters" style="text-align:center;font-size:1.2rem;letter-spacing:.1em">
<button type="button" class="btn xl" id="go" style="width:100%">{{ T('🔍 Rechercher','🔍 Search') }}</button></div>
<div id="res" class="card center" style="display:none"></div>
<script src="https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.js"></script>
<script>
const L={{ L|tojson }};
const $=id=>document.getElementById(id),res=$('res'),v=$('v'),cv=$('cv'),cam=$('cam');
let busy=false,stream=null,last='';
const esc=t=>String(t).replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));
function norm(t){t=(t||'').trim();const m=t.match(/billet[/]([0-9A-Za-z]+)/);return (m?m[1]:t).toUpperCase()}
async function api(code,valider){
 return (await fetch('/admin/verifier',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code,valider})})).json()}
function show(r,code){
 res.style.display='block';
 const col=r.etat==='ok'?'#0a7a2a':r.etat==='deja'?'#d97706':'#b00020';
 res.innerHTML='<div class="big" style="color:'+col+'">'+esc(r.message)+'</div>'+
  (r.etat==='ok'?'<button type="button" class="btn xl" id="val" style="width:100%;font-size:1.2rem">'+L.valider+' '+esc(r.nom)+'</button>':'')+
  '<button type="button" class="btn out" id="next" style="width:100%">'+L.suivant+'</button>';
 if(navigator.vibrate)navigator.vibrate(r.etat==='ok'?80:[80,60,80]);
 if($('val'))$('val').onclick=async()=>{const x=await api(code,true);
   res.innerHTML='<div class="big" style="color:'+(x.ok?'#0a7a2a':'#b00020')+'">'+esc(x.message)+'</div><button type="button" class="btn out" id="next" style="width:100%">'+L.suivant+'</button>';
   $('next').onclick=reset};
 $('next').onclick=reset}
function reset(){res.style.display='none';$('c').value='';last='';busy=false}
async function check(raw){const code=norm(raw);if(busy||!code||code===last)return;busy=true;last=code;
 try{show(await api(code,false),code)}catch(e){res.style.display='block';res.textContent=L.reseau;busy=false}}
$('go').onclick=()=>{busy=false;last='';check($('c').value)};
$('c').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();$('go').click()}});
const BD='BarcodeDetector' in window?new BarcodeDetector({formats:['qr_code']}):null;
async function decode(src,w,h){
 if(BD){try{const b=await BD.detect(src);if(b[0])return b[0].rawValue}catch(e){}}
 if(window.jsQR){cv.width=w;cv.height=h;const x=cv.getContext('2d',{willReadFrequently:true});x.drawImage(src,0,0,w,h);
  const q=jsQR(x.getImageData(0,0,w,h).data,w,h);if(q)return q.data}
 return null}
async function loop(){if(stream&&v.videoWidth&&!busy){const t=await decode(v,v.videoWidth,v.videoHeight);if(t)check(t)}
 if(stream)setTimeout(loop,250)}
async function start(){
 try{if(stream)stream.getTracks().forEach(t=>t.stop());
  stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}});
  v.srcObject=stream;await v.play();cam.textContent=L.place;loop()}
 catch(e){stream=null;cam.textContent=L.indispo}}
$('restart').onclick=start;
$('img').onchange=async e=>{const f=e.target.files[0];if(!f)return;
 const im=new Image();im.src=URL.createObjectURL(f);await im.decode();
 let w=im.naturalWidth,h=im.naturalHeight;const k=Math.min(1,1200/Math.max(w,h));w=Math.round(w*k);h=Math.round(h*k);
 const t=await decode(im,w,h);busy=false;last='';
 if(t)check(t);else{res.style.display='block';res.innerHTML='<div class="big" style="color:#b00020">'+L.nonlu+'</div>'}
 e.target.value=''};
start();
</script>""",
        L=dict(valider=str(T("✅ Valider l'entrée de","✅ Confirm entry of")), suivant=str(T("Scanner la personne suivante","Scan the next person")),
               reseau=str(T("Erreur réseau","Network error")), place=str(T("Place le QR code devant la caméra","Point the camera at the QR code")),
               indispo=str(T("Caméra indisponible (HTTPS + autorisation requis) — utilise la photo ou le code.","Camera unavailable (HTTPS + permission required) — use the photo or the code.")),
               nonlu=str(T("QR code non lu — réessaie ou tape le code","QR code not read — try again or type the code")))))


@app.route("/admin/verifier", methods=["POST"])
@admin_required
def verifier():
    d = request.get_json(silent=True) or {}
    code = str(d.get("code", "")).strip().upper()
    p = db().execute("SELECT * FROM participants WHERE code=?", (code,)).fetchone()
    if not p:
        return {"ok": False, "etat": "invalide", "message": T("❌ Billet invalide", "❌ Invalid ticket")}
    if p["entre_le"]:
        return {"ok": False, "etat": "deja", "nom": p["nom"],
                "message": T(f"⚠ Déjà utilisé : {p['nom']} (entré à {p['entre_le'][11:16]})",
                             f"⚠ Already used: {p['nom']} (entered at {p['entre_le'][11:16]})")}
    if not d.get("valider"):
        return {"ok": True, "etat": "ok", "nom": p["nom"], "message": T(f"✔ Billet valide : {p['nom']}", f"✔ Valid ticket: {p['nom']}")}
    db().execute("UPDATE participants SET entre_le=? WHERE id=? AND entre_le IS NULL", (now(), p["id"]))
    db().commit()
    return {"ok": True, "etat": "valide", "nom": p["nom"], "message": T(f"✅ Entrée validée : {p['nom']}", f"✅ Entry confirmed: {p['nom']}")}


@app.route("/admin/export.xlsx")
@admin_required
def export():
    f = request.args.get("f", "")
    f = f if f in ("payes", "cp", "np") else ""
    wb = Workbook(); ws = wb.active; ws.title = {"": "Participants", "payes": "Payés" if lang() == "fr" else "Paid",
        "cp": "Comité payés" if lang() == "fr" else "Paid committee", "np": "Non payés" if lang() == "fr" else "Unpaid"}[f]
    ws.append([T("Réf", "Ref"), T("Nom", "Name"), T("Téléphone", "Phone"), T("Inscrit le", "Registered on"),
               T("Statut", "Status"), T("Catégorie", "Category"), T("Montant (F CFA)", "Amount (F CFA)"), T("Mode", "Method"),
               T("ID transaction", "Transaction ID"), T("Validé le", "Validated on"), T("Validé par", "Validated by"), T("Code billet", "Ticket code"),
               T("Entré le", "Entered on")])
    for r in sorted(filtrer(db().execute("SELECT * FROM participants").fetchall(), f), key=cle_alpha):
        ws.append([r["ref"], r["nom"], r["telephone"], r["cree_le"],
                   str(T("Payé", "Paid") if r["statut"] == "paye" else T("En attente", "Pending")),
                   str(T("Comité", "Committee") if r["categorie"] == "Comité" else "Standard"), r["montant"],
                   str(T("Espèces", "Cash")) if r["mode_paiement"] == "Espèces" else r["mode_paiement"], r["ref_paiement"], r["valide_le"], r["valide_par"], r["code"], r["entre_le"]])
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=participants{'-' + {'payes': 'payes', 'cp': 'comite-payes', 'np': 'non-payes'}[f] if f else ''}-{datetime.now(TZ).strftime('%d%m-%H%M')}.xlsx",
                             "Cache-Control": "no-store, max-age=0"})


@app.route("/admin/export.docx")
@admin_required
def export_word():
    """Liste Word (tableau) des personnes inscrites et payées, ou selon le filtre f."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Pt, Cm
    f = request.args.get("f", "payes")
    f = f if f in ("payes", "cp", "np", "") else "payes"
    titre = {"payes": "Participants inscrits et payés", "cp": "Participants du comité (payés)",
             "np": "Inscrits non payés", "": "Tous les inscrits"}[f]
    rows = sorted(filtrer(db().execute("SELECT * FROM participants").fetchall(), f), key=cle_alpha)
    d = Document()
    sec = d.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = sec.page_height, sec.page_width
    for m in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, m, Cm(1.5))
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(10)
    d.add_heading("Soirée TOUT EN BLANC — " + titre, level=1)
    d.add_paragraph(f"Jeudi 24 décembre 2026 · {len(rows)} personne(s) · Total : {sum(r['montant'] or 0 for r in rows)} F CFA · "
                    f"Liste du {datetime.now(TZ).strftime('%d/%m/%Y à %H:%M')}")
    cols = ["N°", "Nom et prénom", "Téléphone", "Catégorie", "Montant (F)", "Mode", "Réf.", "Code billet", "Inscrit le", "Validé le"]
    t = d.add_table(rows=1, cols=len(cols)); t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, cols):
        c.text = ""; run = c.paragraphs[0].add_run(h); run.bold = True
    for i, r in enumerate(rows, 1):
        vals = [str(i), r["nom"], r["telephone"], "Comité" if r["categorie"] == "Comité" else "Standard", str(r["montant"] or 0),
                r["mode_paiement"] or "", r["ref"], r["code"] or "", date_fr(r["cree_le"]), date_fr(r["valide_le"]) if r["valide_le"] else ""]
        for c, v in zip(t.add_row().cells, vals):
            c.text = str(v or "")
    buf = io.BytesIO(); d.save(buf)
    return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename=participants-{f or 'tous'}-{datetime.now(TZ).strftime('%d%m-%H%M')}.docx",
                             "Cache-Control": "no-store, max-age=0"})


@app.route("/admin/logout")
def logout():
    session.clear()
    return redirect(url_for("accueil"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
