"""Ideenportal Produktinnovation – Prototyp.

Workflow:  Entwurf -> Vorprüfung -> Bewertung -> Entscheidung -> Umsetzung
  Vorprüfung: Ist die Idee bewertungsreif? Eine Person, formale K.-o.-Checkliste, Ja/Nein.
              Kann zur Überarbeitung zurückgeben oder aus formalen Gründen ablehnen.
  Bewertung:  Wie gut ist die Idee? Mehrere Fachleute, gewichtete Punkte je Kriterium.
  (Intern heißen Vorprüfung und Vorprüfer:in weiterhin "review"/"reviewer".)

Start (Entwicklung):  python app.py                ->  Port 5050, mit Auto-Reload
Start (wie die .exe): python app.py --standalone   ->  öffnet den Browser automatisch
"""
import csv
import difflib
import io
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import webbrowser
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

FROZEN = getattr(sys, "frozen", False)  # True, wenn als .exe (PyInstaller) gestartet
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Templates/CSS: bei der .exe in einem temporären Entpackordner, sonst neben app.py
RESOURCE_DIR = getattr(sys, "_MEIPASS", BASE_DIR)


def _data_dir():
    """Ordner für Datenbank & Schlüssel: neben der .exe, falls beschreibbar, sonst im Benutzerprofil."""
    if not FROZEN:
        return BASE_DIR
    exe_dir = os.path.dirname(sys.executable)
    if os.access(exe_dir, os.W_OK):
        return exe_dir
    fallback = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Ideenportal")
    os.makedirs(fallback, exist_ok=True)
    return fallback


DATA_DIR = _data_dir()
DB_PATH = os.environ.get("IDEEN_DB", os.path.join(DATA_DIR, "ideen.db"))


def _secret_key():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(DATA_DIR, "ideenportal.key")
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        key = secrets.token_hex(32)
        try:
            with open(path, "w") as f:
                f.write(key)
        except OSError:
            pass  # dann gilt der Schlüssel nur für diesen Start (erneute Anmeldung nötig)
        return key


app = Flask(__name__, template_folder=os.path.join(RESOURCE_DIR, "templates"),
            static_folder=os.path.join(RESOURCE_DIR, "static"))
app.secret_key = _secret_key()

# --------------------------------------------------------------------------
# Stammdaten
# --------------------------------------------------------------------------
ROLES = {
    "einreicher": "Einreicher:in",
    "reviewer": "Vorprüfer:in",
    "bewerter": "Bewerter:in",
    "admin": "Innovationsmanagement",
}

STATUS = {
    "entwurf": ("Entwurf", "grey"),
    "eingereicht": ("Eingereicht – wartet auf Vorprüfung", "blue"),
    "ueberarbeitung": ("Überarbeitung angefordert", "amber"),
    "in_bewertung": ("In Bewertung", "violet"),
    "angenommen": ("Angenommen – Umsetzung offen", "green"),
    "in_umsetzung": ("In Umsetzung", "green"),
    "umgesetzt": ("Umgesetzt", "green"),
    "zurueckgestellt": ("Zurückgestellt", "amber"),
    "abgelehnt": ("Abgelehnt", "red"),
    "weitergeleitet": ("An Vorschlagswesen weitergeleitet", "grey"),
}
CLOSED = ("umgesetzt", "zurueckgestellt", "abgelehnt", "weitergeleitet")

# Das Portal ist für Produktinnovation. Jede Idee muss mindestens ein produktbezogenes Ziel haben (Mehrfachauswahl).
# Vorschläge ohne Produktbezug (Arbeitsplatz, Organisation, allgemeine Abläufe) gehören ins
# betriebliche Vorschlagswesen und werden in der Vorprüfung dorthin weitergeleitet.
GOALS = {
    "produkt": ("Produktverbesserung", "Produktverbesserung – mehr Leistung, Funktion oder Nutzen für Kunden"),
    "neu": ("Neues Produkt", "Neues Produkt oder neue Leistung für Kunden"),
    "kosten": ("Kosteneinsparung", "Kosteneinsparung – geringere Herstell-, Betriebs- oder Lebenszykluskosten des Produkts"),
    "qualitaet": ("Qualität & Zuverlässigkeit", "Höhere Qualität oder Zuverlässigkeit des Produkts"),
    "zeit": ("Kürzere Durchlaufzeit", "Kürzere Durchlauf-, Liefer- oder Turnaround-Zeit des Produkts"),
    "sicherheit": ("Sicherheit & Nachhaltigkeit", "Mehr Sicherheit, einfachere Zulassung oder bessere Nachhaltigkeit des Produkts"),
}

# Bearbeitungsfristen je Status in Tagen (Service-Level gegenüber Einreichenden)
DEADLINES = {"eingereicht": 14, "in_bewertung": 21, "angenommen": 30}

# Technology Readiness Level (NASA/ESA-Skala, Kurzform)
TRL = {
    1: "Grundprinzipien beobachtet",
    2: "Technologiekonzept formuliert",
    3: "Experimenteller Funktionsnachweis",
    4: "Validierung im Labor",
    5: "Validierung in relevanter Umgebung",
    6: "Demonstration in relevanter Umgebung",
    7: "Prototyp im Einsatzumfeld (Flug)",
    8: "System qualifiziert",
    9: "System im Einsatz bewährt",
}

# Vorprüfung: Prüfpunkte, die für eine Freigabe bestätigt sein müssen (formale K.-o.-Prüfung, keine Qualitätsaussage)
REVIEW_CHECKS = [
    ("produktbezug", "Produktbezug: Die Idee verbessert unsere Produkte oder Leistungen (z. B. Kosten, Qualität, "
                     "Leistungsfähigkeit) – kein reines Arbeitsplatz- oder Organisationsthema"),
    ("vollstaendig", "Beschreibung ist vollständig und verständlich"),
    ("keine_dublette", "Keine Dublette – ähnliche Ideen wurden geprüft"),
    ("sicherheit", "Keine offensichtlichen Sicherheits-K.-o.-Kriterien"),
    ("exportkontrolle", "Exportkontrolle geprüft (z. B. ITAR/EAR, Dual-Use)"),
]

CATEGORIES = [
    "Antrieb",
    "Struktur & Werkstoffe",
    "Avionik & Software",
    "Startinfrastruktur & Bodensegment",
    "Fertigung & Prozesse",
    "Nutzlast & Services",
    "Wiederverwendbarkeit",
    "Nachhaltigkeit",
    "Sonstiges",
]

HORIZONS = ["< 1 Jahr", "1–3 Jahre", "3–5 Jahre", "> 5 Jahre"]
EFFORTS = ["gering (< 50 T€)", "mittel (50–500 T€)", "hoch (0,5–5 Mio €)", "sehr hoch (> 5 Mio €)"]

# Bewertungskriterien: key, Bezeichnung, Gewicht, Leitfrage (Skala 1–5, "k. A." möglich)
CRITERIA = [
    # Die Schlüssel bleiben aus Kompatibilitätsgründen gleich; "kundennutzen" bewertet die Wirkung auf die Ziele.
    ("kundennutzen", "Wirkung auf die Ziele", 0.30,
     "Wie stark verbessert die Idee das Produkt bei den angegebenen Zielen (Leistung, Kosten, Qualität, Zeit, "
     "Sicherheit)? Wie viele Produkte oder Kunden profitieren?"),
    ("wirtschaftlichkeit", "Wirtschaftlichkeit", 0.20,
     "Stehen Entwicklungs- und Einführungsaufwand in gutem Verhältnis zum erwarteten Nutzen (Ertrag oder Einsparung)?"),
    ("machbarkeit", "Technische Machbarkeit", 0.20,
     "Ist die Idee mit vertretbarem Entwicklungsrisiko technisch realisierbar?"),
    ("strategie", "Strategischer Fit", 0.10,
     "Passt die Idee zur Produkt- und Technologie-Roadmap und zum künftigen Bedarf unserer Kunden?"),
    ("sicherheit", "Sicherheit & Zulassung", 0.10,
     "Wie gut sind Sicherheits-, Qualifikations- und Zulassungsaspekte beherrschbar? (5 = unkritisch, 1 = K.-o.)"),
    ("innovationsgrad", "Neuheit & Schutzrechte", 0.10,
     "Ist die Lösung neu für uns oder den Markt und verschafft sie einen Vorsprung, z. B. durch ein Patent? "
     "Bewährte Technik aus anderen Branchen ist kein Nachteil."),
]
CRITERIA_KEYS = [c[0] for c in CRITERIA]

# --------------------------------------------------------------------------
# Datenbank
# --------------------------------------------------------------------------
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    department TEXT,
    role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ideas (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    problem TEXT NOT NULL,
    solution TEXT NOT NULL,
    benefit TEXT NOT NULL,
    risks TEXT,
    category TEXT NOT NULL,
    goal TEXT,                                -- Ziele der Idee: Schlüssel aus GOALS, kommagetrennt
    horizon TEXT,
    effort TEXT,
    status TEXT NOT NULL DEFAULT 'entwurf',
    author_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    submitted_at TEXT,
    visibility TEXT NOT NULL DEFAULT 'alle',  -- 'alle' | 'eingeschraenkt'
    trl INTEGER,                              -- Technology Readiness Level 1–9 (Selbsteinschätzung)
    campaign_id INTEGER REFERENCES campaigns(id),
    status_since TEXT,                        -- für Bearbeitungsfristen
    impl_owner_id INTEGER REFERENCES users(id),
    impl_note TEXT
);
CREATE TABLE IF NOT EXISTS campaigns (        -- Ideenkampagnen zu einer konkreten Problemstellung
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    problem TEXT NOT NULL,
    focus TEXT,
    sponsor_id INTEGER NOT NULL REFERENCES users(id),
    deadline TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY,
    idea_id INTEGER NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS supports (         -- "Unterstützen": Signal aus der Belegschaft
    idea_id INTEGER NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (idea_id, user_id)
);
CREATE TABLE IF NOT EXISTS circles (          -- Benutzerkreise
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS circle_members (
    circle_id INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (circle_id, user_id)
);
CREATE TABLE IF NOT EXISTS idea_access (      -- wer eine eingeschränkte Idee sehen darf
    idea_id INTEGER NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
    circle_id INTEGER REFERENCES circles(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id),
    CHECK ((circle_id IS NULL) != (user_id IS NULL))
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    idea_id INTEGER NOT NULL REFERENCES ideas(id),
    reviewer_id INTEGER NOT NULL REFERENCES users(id),
    decision TEXT NOT NULL,
    comment TEXT NOT NULL,
    checks TEXT,                              -- bestätigte Prüfpunkte, kommagetrennt
    ip_flag INTEGER NOT NULL DEFAULT 0,       -- mögliche Erfindung -> Patentabteilung
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY,
    idea_id INTEGER NOT NULL REFERENCES ideas(id),
    evaluator_id INTEGER NOT NULL REFERENCES users(id),
    {", ".join(f"{k} INTEGER" for k in CRITERIA_KEYS)},  -- NULL = "kann ich nicht beurteilen"
    comment TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (idea_id, evaluator_id)
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY,
    idea_id INTEGER NOT NULL REFERENCES ideas(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    action TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
"""


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def log(idea_id, action, note=None):
    get_db().execute(
        "INSERT INTO history (idea_id, user_id, action, note, created_at) VALUES (?,?,?,?,?)",
        (idea_id, g.user["id"], action, note, now()),
    )


def init_db(seed=True):
    db = sqlite3.connect(DB_PATH)
    cols = [r[1] for r in db.execute("PRAGMA table_info(ideas)")]
    if cols and "status_since" not in cols:
        raise SystemExit(f"Die Datenbank {DB_PATH} hat ein veraltetes Schema. "
                         "Bitte die Datei löschen (Prototyp ohne Migrationen) und neu starten.")
    db.executescript(SCHEMA)
    # Kleine Migration: Spalte "goal" (Ziele der Idee) für bestehende Datenbanken ergänzen
    if "goal" not in [r[1] for r in db.execute("PRAGMA table_info(ideas)")]:
        db.execute("ALTER TABLE ideas ADD COLUMN goal TEXT")
    if seed and db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        users = [
            ("Max Mustermann", "Antriebsentwicklung", "einreicher"),
            ("Jonas Weber", "Fertigung", "einreicher"),
            ("Dr. Miriam Schulz", "Systems Engineering", "reviewer"),
            ("Lea Fischer", "Controlling", "bewerter"),
            ("Dr. Karl Neumann", "Qualität & Sicherheit", "bewerter"),
            ("Sabine Wolf", "Innovationsmanagement", "admin"),
            ("Paul Becker", "Montage & Integration", "einreicher"),   # neu im Unternehmen, noch ohne Ideen
        ]
        db.executemany("INSERT INTO users (name, department, role) VALUES (?,?,?)", users)
        _seed_campaigns(db)
        _seed_ideas(db)
        _seed_circles(db)
    db.commit()
    db.close()


def _seed_ideas(db):
    t = now()
    ideas = [
        dict(title="Additiv gefertigte Einspritzkopf-Baugruppe",
             summary="Einspritzkopf der Oberstufe als ein einziges 3D-gedrucktes Metallbauteil statt 40 Einzelteilen.",
             problem="Der heutige Einspritzkopf besteht aus ca. 40 Einzelteilen mit 120 Lötstellen. "
                     "Fertigung dauert 9 Wochen, Ausschussquote ca. 12 %.",
             solution="Integrales Design für Laser-Pulverbettschmelzen (Inconel 718), "
                      "inkl. konformer Kühlkanäle. Qualifikation über Heißgasprüfstand.",
             benefit="Durchlaufzeit -70 %, Kosten -35 %, weniger Fehlerquellen, bessere Kühlung.",
             risks="Qualifikation additiver Bauteile für flugkritische Anwendungen; Pulverqualität.",
             category="Antrieb", goal="kosten,zeit,qualitaet", horizon="1–3 Jahre", effort="hoch (0,5–5 Mio €)",
             status="in_bewertung", author=1, trl=4, campaign=1),
        dict(title="Digitaler Zwilling für Startvorbereitung",
             summary="Echtzeit-Simulation des Bodensegments zur Vorhersage von Countdown-Abbrüchen.",
             problem="Ca. 30 % der Countdown-Holds entstehen durch Bodensystem-Anomalien, "
                     "die sich vorher in Telemetrie andeuten.",
             solution="Telemetrie der Betankungs- und Versorgungsanlagen in ein Simulationsmodell "
                      "einspeisen, Abweichungen per ML-Modell frühzeitig melden.",
             benefit="Weniger Holds und Scrubs, höhere Startverfügbarkeit für Kunden.",
             risks="Datenqualität der Bestandsanlagen; IT-Sicherheit der Anbindung.",
             category="Startinfrastruktur & Bodensegment", goal="qualitaet", horizon="1–3 Jahre",
             effort="mittel (50–500 T€)", status="eingereicht", author=2, trl=3, campaign=None),
        dict(title="Mehrweg-Transportgestelle für Stufen",
             summary="Modulare, wiederverwendbare Transportgestelle statt Einweg-Holzkonstruktionen.",
             problem="Jede Stufe wird in Einzelanfertigungen aus Holz/Stahl transportiert.",
             solution="Standardisiertes, verstellbares Aluminium-Gestell mit Schock-Datenlogger.",
             benefit="Einsparung ca. 80 T€ pro Jahr, weniger Abfall, Transportüberwachung.",
             risks="Gering.",
             category="Nachhaltigkeit", goal="kosten,sicherheit", horizon="< 1 Jahr", effort="gering (< 50 T€)",
             status="entwurf", author=2, trl=None, campaign=None),
    ]
    for i in ideas:
        cur = db.execute(
            """INSERT INTO ideas (title, summary, problem, solution, benefit, risks, category, goal,
               horizon, effort, status, author_id, created_at, updated_at, submitted_at,
               trl, campaign_id, status_since)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (i["title"], i["summary"], i["problem"], i["solution"], i["benefit"], i["risks"],
             i["category"], i["goal"], i["horizon"], i["effort"], i["status"], i["author"], t, t,
             None if i["status"] == "entwurf" else t, i["trl"], i["campaign"], t))
        iid = cur.lastrowid
        db.execute("INSERT INTO history (idea_id,user_id,action,created_at) VALUES (?,?,?,?)",
                   (iid, i["author"], "Idee angelegt", t))
        if i["status"] != "entwurf":
            db.execute("INSERT INTO history (idea_id,user_id,action,created_at) VALUES (?,?,?,?)",
                       (iid, i["author"], "Idee eingereicht", t))
        if i["status"] == "in_bewertung":
            db.execute("""INSERT INTO reviews (idea_id, reviewer_id, decision, comment, checks, ip_flag,
                          created_at) VALUES (?,?,?,?,?,?,?)""",
                       (iid, 3, "freigegeben",
                        "Vollständig beschrieben, technisch plausibel. Zur Bewertung freigegeben.",
                        ",".join(k for k, _ in REVIEW_CHECKS), 1, t))
            db.execute("INSERT INTO comments (idea_id, user_id, text, created_at) VALUES (?,?,?,?)",
                       (iid, 5, "Für die Qualifikation sollten wir früh die CT-Prüfung der Bauteile einplanen.", t))
            db.executemany("INSERT INTO supports VALUES (?,?,?)", [(iid, 3, t), (iid, 5, t)])
            db.execute("INSERT INTO history (idea_id,user_id,action,created_at) VALUES (?,?,?,?)",
                       (iid, 3, "Vorprüfung: zur Bewertung freigegeben", t))
            db.execute(f"""INSERT INTO evaluations (idea_id, evaluator_id, {", ".join(CRITERIA_KEYS)},
                           comment, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       [iid, 4] + [dict(kundennutzen=4, machbarkeit=4, wirtschaftlichkeit=5, strategie=5,
                                        sicherheit=3, innovationsgrad=4)[k] for k in CRITERIA_KEYS]
                       + ["Hoher Hebel auf Kosten und Lieferzeit.", t])
            db.execute("INSERT INTO history (idea_id,user_id,action,created_at) VALUES (?,?,?,?)",
                       (iid, 4, "Bewertung abgegeben", t))


def _seed_campaigns(db):
    deadline = (datetime.now() + timedelta(days=60)).strftime("%Y-%m-%d")
    db.execute("""INSERT INTO campaigns (title, problem, focus, sponsor_id, deadline, created_at)
                  VALUES (?,?,?,?,?,?)""",
               ("Herstellkosten Oberstufe -20 %",
                "Die Herstellkosten der Oberstufe müssen bis 2028 um 20 % sinken, um gegenüber "
                "wiederverwendbaren Wettbewerbssystemen konkurrenzfähig zu bleiben.",
                "Besonders gefragt: Fertigungsverfahren, Teilereduktion, Zukaufteile. "
                "Bewertungsschwerpunkt liegt auf Wirtschaftlichkeit und Machbarkeit.",
                6, deadline, now()))


def _seed_circles(db):
    t = now()
    db.execute("INSERT INTO circles (name, description, created_by, created_at) VALUES (?,?,?,?)",
               ("Antriebs-Kernteam", "Vertrauliche Antriebsthemen", 6, t))
    db.executemany("INSERT INTO circle_members VALUES (1, ?)", [(1,), (3,), (4,), (5,)])
    db.execute("INSERT INTO circles (name, description, created_by, created_at) VALUES (?,?,?,?)",
               ("Fertigung & Logistik", None, 2, t))
    db.executemany("INSERT INTO circle_members VALUES (2, ?)", [(2,), (5,)])
    # Beispiel: Idee 1 ist nur für das Antriebs-Kernteam sichtbar
    db.execute("UPDATE ideas SET visibility='eingeschraenkt' WHERE id=1")
    db.execute("INSERT INTO idea_access (idea_id, circle_id) VALUES (1, 1)")


# --------------------------------------------------------------------------
# Hilfsfunktionen
# --------------------------------------------------------------------------
def visible_sql(alias="i"):
    """SQL-Bedingung + Parameter: darf der angemeldete Benutzer die Idee sehen?
    Entwürfe sieht nur die Autorin/der Autor; eingeschränkte Ideen nur der definierte Kreis,
    die Autorin/der Autor und das Innovationsmanagement."""
    uid = g.user["id"]
    admin = 1 if is_admin() else 0
    sql = f"""(({alias}.status != 'entwurf' OR {alias}.author_id = ?) AND (
        {alias}.visibility = 'alle' OR {alias}.author_id = ? OR ? = 1 OR EXISTS (
            SELECT 1 FROM idea_access a WHERE a.idea_id = {alias}.id AND (a.user_id = ?
            OR a.circle_id IN (SELECT circle_id FROM circle_members WHERE user_id = ?)))))"""
    return sql, [uid, uid, admin, uid, uid]


def can_view(idea_id):
    cond, params = visible_sql()
    return get_db().execute(f"SELECT 1 FROM ideas i WHERE i.id = ? AND {cond}",
                            [idea_id] + params).fetchone() is not None


def idea_access(idea_id):
    """Liefert (Kreise, Personen) mit Zugriff auf eine eingeschränkte Idee."""
    db = get_db()
    circles = db.execute("""SELECT c.* FROM idea_access a JOIN circles c ON c.id = a.circle_id
                            WHERE a.idea_id = ? ORDER BY c.name""", (idea_id,)).fetchall()
    users = db.execute("""SELECT u.* FROM idea_access a JOIN users u ON u.id = a.user_id
                          WHERE a.idea_id = ? ORDER BY u.name""", (idea_id,)).fetchall()
    return circles, users


def audience(idea_id):
    """Alle Benutzer, die eine Idee sehen dürfen (ohne Innovationsmanagement-Sonderrecht)."""
    return get_db().execute("""
        SELECT * FROM users WHERE id IN (
            SELECT user_id FROM idea_access WHERE idea_id = ? AND user_id IS NOT NULL
            UNION SELECT m.user_id FROM idea_access a JOIN circle_members m ON m.circle_id = a.circle_id
                  WHERE a.idea_id = ?
            UNION SELECT author_id FROM ideas WHERE id = ?)""", (idea_id, idea_id, idea_id)).fetchall()


def read_access_form():
    if "visibility" not in request.form:   # Feld nicht mitgeschickt -> bestehende Sichtbarkeit behalten
        return None, None
    vis = "eingeschraenkt" if request.form.get("visibility") == "eingeschraenkt" else "alle"
    circle_ids = sorted({int(x) for x in request.form.getlist("circle_ids") if x.isdigit()})
    user_ids = sorted({int(x) for x in request.form.getlist("user_ids") if x.isdigit()})
    if vis == "alle":
        circle_ids, user_ids = [], []
    error = None
    if vis == "eingeschraenkt" and not circle_ids and not user_ids:
        error = "Bei eingeschränkter Sichtbarkeit bitte mindestens einen Benutzerkreis oder eine Person wählen."
    return dict(visibility=vis, circle_ids=circle_ids, user_ids=user_ids), error


def save_access(idea_id, access):
    if access is None:
        return
    db = get_db()
    old = db.execute("SELECT visibility FROM ideas WHERE id=?", (idea_id,)).fetchone()["visibility"]
    old_c = [r[0] for r in db.execute("SELECT circle_id FROM idea_access WHERE idea_id=? AND circle_id IS NOT NULL ORDER BY 1", (idea_id,))]
    old_u = [r[0] for r in db.execute("SELECT user_id FROM idea_access WHERE idea_id=? AND user_id IS NOT NULL ORDER BY 1", (idea_id,))]
    db.execute("UPDATE ideas SET visibility=? WHERE id=?", (access["visibility"], idea_id))
    db.execute("DELETE FROM idea_access WHERE idea_id=?", (idea_id,))
    db.executemany("INSERT INTO idea_access (idea_id, circle_id) VALUES (?,?)",
                   [(idea_id, c) for c in access["circle_ids"]])
    db.executemany("INSERT INTO idea_access (idea_id, user_id) VALUES (?,?)",
                   [(idea_id, u) for u in access["user_ids"]])
    changed = (old, old_c, old_u) != (access["visibility"], access["circle_ids"], access["user_ids"])
    if changed:
        circles, users = idea_access(idea_id)
        note = ("Alle Mitarbeitenden" if access["visibility"] == "alle" else
                "Eingeschränkt auf: " + ", ".join([c["name"] for c in circles] + [u["name"] for u in users]))
        log(idea_id, "Sichtbarkeit festgelegt", note)
    # Hinweis, falls im Kreis niemand reviewen/bewerten kann (Innovationsmanagement kann immer)
    if access["visibility"] == "eingeschraenkt":
        roles = {u["role"] for u in audience(idea_id) if u["id"] != g.user["id"]}
        if not roles & {"reviewer", "bewerter"}:
            flash("Hinweis: Im gewählten Kreis ist keine Person mit Vorprüfer- oder Bewerter-Rolle. "
                  "Vorprüfung und Bewertung kann dann nur das Innovationsmanagement übernehmen.", "warn")


def form_context(idea_id=None, access=None, missing=None):
    db = get_db()
    if access is None:
        if idea_id:
            vis = db.execute("SELECT visibility FROM ideas WHERE id=?", (idea_id,)).fetchone()["visibility"]
            circles, users = idea_access(idea_id)
            access = dict(visibility=vis, circle_ids=[c["id"] for c in circles],
                          user_ids=[u["id"] for u in users])
        else:
            access = dict(visibility="alle", circle_ids=[], user_ids=[])
    all_circles = db.execute("""SELECT c.*, (SELECT COUNT(*) FROM circle_members m WHERE m.circle_id=c.id) AS n
                                FROM circles c ORDER BY c.name""").fetchall()
    all_users = db.execute("SELECT * FROM users WHERE id != ? ORDER BY name", (g.user["id"],)).fetchall()
    campaigns = db.execute("""SELECT * FROM campaigns WHERE deadline IS NULL OR deadline >= date('now')
                              ORDER BY deadline""").fetchall()
    labels_to_keys = {label: key for key, label in REQUIRED_FIELDS.items()}
    feedback = latest_feedback(idea_id) if idea_id else None
    return dict(access=access, all_circles=all_circles, all_users=all_users, campaigns=campaigns,
                missing_keys=[labels_to_keys[m] for m in (missing or []) if m in labels_to_keys],
                feedback=feedback if feedback and feedback["action"].startswith("Vorprüfung: Überarbeitung") else None)


def _weighted(values):
    """Gewichteter Mittelwert; Kriterien ohne Wert ("k. A.") werden herausgerechnet."""
    pairs = [(values[k], w) for k, _, w, _ in CRITERIA if values.get(k) is not None]
    if not pairs:
        return None
    return round(sum(v * w for v, w in pairs) / sum(w for _, w in pairs), 2)


def weighted_score(row):
    return _weighted({k: row[k] for k in CRITERIA_KEYS})


def idea_scores(idea_id):
    """Liefert (Einzelbewertungen, Score, Mittel je Kriterium, Streuung je Kriterium)."""
    evals = get_db().execute(
        """SELECT e.*, u.name AS evaluator_name, u.department AS evaluator_department
           FROM evaluations e JOIN users u ON u.id = e.evaluator_id
           WHERE idea_id = ? ORDER BY e.created_at""", (idea_id,)).fetchall()
    if not evals:
        return evals, None, {}, {}
    per_criterion, spread = {}, {}
    for k in CRITERIA_KEYS:
        vals = [e[k] for e in evals if e[k] is not None]
        per_criterion[k] = round(sum(vals) / len(vals), 2) if vals else None
        spread[k] = (max(vals) - min(vals)) if len(vals) > 1 else 0
    return evals, _weighted(per_criterion), per_criterion, spread


def days_since(ts):
    if not ts:
        return 0
    return (datetime.now() - datetime.strptime(ts[:16], "%Y-%m-%d %H:%M")).days


def overdue_days(idea):
    """Tage über der Bearbeitungsfrist (0 = im Plan)."""
    limit = DEADLINES.get(idea["status"])
    if limit is None:
        return 0
    return max(0, days_since(idea["status_since"]) - limit)


def set_status(idea_id, status):
    get_db().execute("UPDATE ideas SET status=?, status_since=?, updated_at=? WHERE id=?",
                     (status, now(), now(), idea_id))


STOPWORDS = set("""der die das und oder für fur mit von zu zur zum im in ein eine einer eines den dem des
auf aus als bei statt durch über uber nach vor wie wir ist sind wird werden nicht auch so sich an es""".split())


def _tokens(text):
    words = re.findall(r"[a-zäöüß0-9]{3,}", (text or "").lower())
    # sehr einfache Normalisierung: Plural-/Flexionsendungen abschneiden
    return {re.sub(r"(en|er|es|e|n|s)$", "", w) for w in words if w not in STOPWORDS}


def similar_ideas(title, summary="", exclude_id=None, limit=3):
    """Einfache Dublettenerkennung (Wortüberlappung + Titelähnlichkeit) über sichtbare Ideen.
    Im Produktivbetrieb würde man hier semantische Suche (Embeddings) einsetzen."""
    probe = _tokens(title) | _tokens(summary)
    if not probe:
        return []
    cond, params = visible_sql()
    rows = get_db().execute(f"""SELECT i.id, i.title, i.summary, i.status FROM ideas i
                               WHERE i.status != 'entwurf' AND {cond}""", params).fetchall()
    hits = []
    for r in rows:
        if r["id"] == exclude_id:
            continue
        other = _tokens(r["title"]) | _tokens(r["summary"])
        jacc = len(probe & other) / len(probe | other) if other else 0
        ratio = difflib.SequenceMatcher(None, (title or "").lower(), r["title"].lower()).ratio()
        score = max(jacc, ratio * 0.8)
        if score >= 0.25:
            hits.append((score, r))
    hits.sort(key=lambda h: -h[0])
    return [dict(r, similarity=round(sc * 100)) for sc, r in hits[:limit]]



def get_idea_or_404(idea_id):
    idea = get_db().execute(
        """SELECT i.*, u.name AS author_name, u.department AS author_department
           FROM ideas i JOIN users u ON u.id = i.author_id WHERE i.id = ?""",
        (idea_id,)).fetchone()
    if idea is None:
        abort(404)
    if not can_view(idea_id):
        abort(404)  # bewusst 404: die Existenz vertraulicher Ideen wird nicht verraten
    return idea


def is_admin():
    return g.user is not None and g.user["role"] == "admin"


def has_role(*roles):
    return g.user is not None and (g.user["role"] in roles or g.user["role"] == "admin")


# Offener Schritt je Status: Titel, Rollen, die handeln dürfen, ob die Autorin/der Autor ausgeschlossen ist
NEXT_STEPS = {
    "eingereicht": ("Vorprüfung ausstehend", "Die Vorprüfung übernehmen Vorprüfer:innen oder das Innovationsmanagement.",
                    ("reviewer", "admin"), True, "vorprüfen"),
    "in_bewertung": ("Bewertung läuft", "Bewerten können Bewerter:innen; die Entscheidung trifft danach das "
                     "Innovationsmanagement.", ("bewerter", "admin"), True, {"bewerter": "bewerten", "admin": "entscheiden"}),
    "angenommen": ("Umsetzung noch nicht gestartet", "Die Umsetzung startet das Innovationsmanagement und legt "
                   "dabei eine verantwortliche Person fest.", ("admin",), False, "Umsetzung starten"),
    "in_umsetzung": ("Umsetzung läuft", "Abschließen können die verantwortliche Person und das "
                     "Innovationsmanagement.", ("admin",), False, "abschließen"),
}


def next_step_hint(idea, can, own, evaluated=False):
    """Hinweis für alle, die im aktuellen Schritt selbst nichts (mehr) tun können: wer ist dran?
    Liefert None, wenn kein Schritt offen ist oder ich selbst handeln kann. Wer schon bewertet hat,
    sieht den Hinweis trotzdem, damit klar ist, dass als Nächstes das Innovationsmanagement entscheidet."""
    step = NEXT_STEPS.get(idea["status"])
    if not step or can["review"] or (can["evaluate"] and not evaluated) or can["decide"] or can["implement"] \
            or can["complete"]:
        return None
    title, text, roles, exclude_author, verb = step
    db = get_db()
    marks = ",".join("?" * len(roles))
    users = db.execute(f"SELECT * FROM users WHERE role IN ({marks}) OR id = ? ORDER BY role DESC, name",
                       list(roles) + [idea["impl_owner_id"] or 0]).fetchall()
    seen = {u["id"] for u in audience(idea["id"])}
    users = [u for u in users if not (exclude_author and u["id"] == idea["author_id"]) and u["id"] != g.user["id"]
             and (idea["visibility"] == "alle" or u["role"] == "admin" or u["id"] in seen)]
    if idea["status"] == "in_bewertung":
        # Wer schon bewertet hat, muss nicht mehr angeboten werden – außer dem Innovationsmanagement (entscheidet)
        done = {r[0] for r in db.execute("SELECT evaluator_id FROM evaluations WHERE idea_id = ?", (idea["id"],))}
        users = [u for u in users if u["role"] == "admin" or u["id"] not in done]
    if own and exclude_author:
        reason = "Eigene Ideen kann man nicht selbst " + ("vorprüfen" if idea["status"] == "eingereicht"
                                                          else "bewerten") + " (Vier-Augen-Prinzip)."
    elif evaluated:
        title = "Ihre Bewertung liegt vor"
        reason = ("Weitere Bewerter:innen können noch bewerten. Danach entscheidet das Innovationsmanagement "
                  "über die Idee. Ihre Bewertung können Sie unten weiterhin ändern.")
    else:
        reason = text
    users = [(u, verb.get(u["role"], "bewerten") if isinstance(verb, dict) else verb) for u in users]
    return dict(title=title, reason=reason, users=users)


def score_hidden(idea, evaluated):
    """Laufenden Score verbergen, solange ich die Idee noch selbst bewerten soll (gegen Ankereffekte)."""
    return (idea["status"] == "in_bewertung" and not is_admin() and g.user["role"] == "bewerter"
            and idea["author_id"] != g.user["id"] and not evaluated)


def latest_feedback(idea_id):
    """Letzte begründete Rückmeldung an die Einreicher:in (Vorprüfung oder Entscheidung)."""
    return get_db().execute(
        """SELECT h.action, h.note, h.created_at, u.name AS user_name FROM history h
           JOIN users u ON u.id = h.user_id WHERE h.idea_id = ? AND h.note IS NOT NULL AND h.note != ''
           AND (h.action LIKE 'Vorprüfung:%' OR h.action LIKE 'Entscheidung:%')
           ORDER BY h.id DESC LIMIT 1""", (idea_id,)).fetchone()


def author_can_edit(idea):
    return idea["author_id"] == g.user["id"] and idea["status"] in ("entwurf", "ueberarbeitung")


def author_can_withdraw(idea):
    return idea["author_id"] == g.user["id"] and idea["status"] == "eingereicht"


def admin_can_edit(idea):
    """Innovationsmanagement darf jede eingereichte Idee jederzeit korrigieren (ohne Statuswechsel)."""
    return is_admin() and idea["status"] != "entwurf" and not author_can_edit(idea)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.before_request
def load_user():
    uid = session.get("user_id")
    g.user = None
    if uid:
        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def goals_of(value):
    """Ziele einer Idee als Liste von Schlüsseln (gespeichert kommagetrennt, Reihenfolge wie in GOALS)."""
    keys = set((value or "").split(","))
    return [k for k in GOALS if k in keys]


def anzahl(n, einzahl, mehrzahl):
    """Deutsche Mengenangabe statt „Idee(n)“: anzahl(1, "Idee", "Ideen") -> "1 Idee"."""
    return f"{n} {einzahl if n == 1 else mehrzahl}"


@app.context_processor
def inject_globals():
    return dict(ROLES=ROLES, STATUS=STATUS, CATEGORIES=CATEGORIES, CRITERIA=CRITERIA,
                HORIZONS=HORIZONS, EFFORTS=EFFORTS, TRL=TRL, REVIEW_CHECKS=REVIEW_CHECKS, GOALS=GOALS, goals_of=goals_of,
                DEADLINES=DEADLINES, has_role=has_role, is_admin=is_admin,
                overdue_days=overdue_days, days_since=days_since, anzahl=anzahl)


IDEA_FIELDS = ["title", "summary", "problem", "solution", "benefit", "risks",
               "category", "goal", "horizon", "effort", "trl", "campaign_id"]
REQUIRED_FIELDS = {"title": "Titel", "summary": "Kurzbeschreibung", "goal": "Ziele der Idee",  # Reihenfolge wie im Formular
                   "category": "Kategorie",
                   "problem": "Problem / Ausgangslage", "solution": "Lösungsidee", "benefit": "Nutzen"}


def read_idea_form():
    data = {f: (request.form.get(f) or "").strip() for f in IDEA_FIELDS}
    data["trl"] = int(data["trl"]) if data["trl"].isdigit() and int(data["trl"]) in TRL else None
    cid = int(data["campaign_id"]) if data["campaign_id"].isdigit() else None
    data["campaign_id"] = cid if cid and get_db().execute(
        "SELECT 1 FROM campaigns WHERE id=?", (cid,)).fetchone() else None
    if data["category"] not in CATEGORIES:
        data["category"] = ""
    # Ziele: Mehrfachauswahl (Checkboxen "goals"), nur gültige Schlüssel, kommagetrennt gespeichert
    data["goal"] = ",".join(goals_of(",".join(request.form.getlist("goals"))))
    missing = [label for f, label in REQUIRED_FIELDS.items() if not data[f]]
    return data, missing


# --------------------------------------------------------------------------
# Routen: Anmeldung (Prototyp: Benutzerauswahl statt echter Anmeldung)
# --------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        session["user_id"] = int(request.form["user_id"])
        nxt = request.args.get("next") or ""
        return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("index"))
    order = {"einreicher": 0, "reviewer": 1, "bewerter": 2, "admin": 3}
    users = sorted(get_db().execute("SELECT * FROM users").fetchall(), key=lambda u: (order[u["role"]], u["name"]))
    active = {r[0] for r in get_db().execute("SELECT DISTINCT user_id FROM history")}
    return render_template("login.html", users=users, active=active)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# --------------------------------------------------------------------------
# Routen: Übersicht
# --------------------------------------------------------------------------
def my_tasks():
    """Offene Aufgaben des angemeldeten Benutzers: Liste von (Was ist zu tun, Idee)."""
    db = get_db()
    vis_sql, vis_params = visible_sql()
    tasks = []
    if has_role("reviewer"):
        for r in db.execute(f"""SELECT i.id, i.title FROM ideas i WHERE i.status='eingereicht'
                                AND i.author_id != ? AND {vis_sql}""", [g.user["id"]] + vis_params):
            tasks.append(("Vorprüfung durchführen", r))
    if has_role("bewerter") and not is_admin():   # das Innovationsmanagement entscheidet, bewertet nur optional
        for r in db.execute(f"""SELECT i.id, i.title FROM ideas i WHERE i.status='in_bewertung'
                                AND i.author_id != ? AND {vis_sql}
                                AND i.id NOT IN (SELECT idea_id FROM evaluations WHERE evaluator_id = ?)""",
                            [g.user["id"]] + vis_params + [g.user["id"]]):
            tasks.append(("Bewertung abgeben", r))
    for r in db.execute("SELECT id, title FROM ideas WHERE status='ueberarbeitung' AND author_id = ?",
                        (g.user["id"],)):
        tasks.append(("Idee überarbeiten", r))
    if is_admin():
        for r in db.execute("""SELECT id, title, (SELECT COUNT(*) FROM evaluations e WHERE e.idea_id = ideas.id) AS n
                               FROM ideas WHERE status='in_bewertung' AND
                               (SELECT COUNT(*) FROM evaluations e WHERE e.idea_id = ideas.id) >= 1"""):
            tasks.append((f"Entscheidung treffen ({anzahl(r['n'], 'Bewertung', 'Bewertungen')} liegen vor)"
                          if r["n"] != 1 else "Entscheidung treffen (1 Bewertung liegt vor)", r))
        for r in db.execute("SELECT id, title FROM ideas WHERE status='angenommen'"):
            tasks.append(("Umsetzung starten (Verantwortliche:n festlegen)", r))
    for r in db.execute("SELECT id, title FROM ideas WHERE status='in_umsetzung' AND impl_owner_id = ?",
                        (g.user["id"],)):
        tasks.append(("Umsetzung verantworten / abschließen", r))

    return tasks


@app.route("/")
@login_required
def index():
    db = get_db()
    status_f = request.args.get("status", "")
    cat_f = request.args.get("category", "")
    q = request.args.get("q", "").strip()
    sort = request.args.get("sort", "neu")
    camp_f = request.args.get("kampagne", "")
    mine_f = request.args.get("meine") == "1"
    vis_sql, vis_params = visible_sql()

    sql = """SELECT i.*, u.name AS author_name,
                    (SELECT COUNT(*) FROM evaluations e WHERE e.idea_id = i.id) AS n_evals,
                    (SELECT COUNT(*) FROM supports s WHERE s.idea_id = i.id) AS n_supports,
                    (SELECT COUNT(*) FROM comments c WHERE c.idea_id = i.id) AS n_comments
             FROM ideas i JOIN users u ON u.id = i.author_id
             WHERE """ + vis_sql
    params = list(vis_params)
    campaign = None
    if camp_f.isdigit():
        campaign = db.execute("""SELECT c.*, u.name AS sponsor_name FROM campaigns c
                                 JOIN users u ON u.id = c.sponsor_id WHERE c.id = ?""", (int(camp_f),)).fetchone()
        sql += " AND i.campaign_id = ?"
        params.append(int(camp_f))
    if mine_f:
        sql += " AND i.author_id = ?"
        params.append(g.user["id"])
    if status_f:
        sql += " AND i.status = ?"
        params.append(status_f)
    if cat_f:
        sql += " AND i.category = ?"
        params.append(cat_f)
    if q:
        sql += " AND (i.title LIKE ? OR i.summary LIKE ? OR i.solution LIKE ?)"
        params += [f"%{q}%"] * 3
    sql += " ORDER BY i.updated_at DESC"
    rows = db.execute(sql, params).fetchall()

    mine = {x[0] for x in db.execute("SELECT idea_id FROM evaluations WHERE evaluator_id = ?", (g.user["id"],))}
    ideas = []
    for r in rows:
        hidden = score_hidden(r, r["id"] in mine)
        total = None if hidden else idea_scores(r["id"])[1]
        ideas.append(dict(r, score=total, score_hidden=hidden, overdue=overdue_days(r),
                          feedback=latest_feedback(r["id"]) if mine_f else None))
    if sort == "score":
        ideas.sort(key=lambda i: (i["score"] is None, -(i["score"] or 0)))
    elif sort == "unterstuetzung":
        ideas.sort(key=lambda i: -i["n_supports"])

    counts = {k: 0 for k in STATUS}
    mine_sql = " AND i.author_id = ?" if mine_f else ""
    for r in db.execute(f"SELECT i.status, COUNT(*) c FROM ideas i WHERE {vis_sql}{mine_sql} GROUP BY i.status",
                        vis_params + ([g.user["id"]] if mine_f else [])):
        counts[r["status"]] = r["c"]

    tasks = my_tasks()

    campaigns = db.execute("SELECT id, title FROM campaigns ORDER BY created_at DESC").fetchall()
    # Erstbesuch: noch nichts im Portal getan -> Willkommen und Kurzanleitung zeigen
    is_new = db.execute("SELECT 1 FROM history WHERE user_id = ? LIMIT 1", (g.user["id"],)).fetchone() is None
    open_campaigns = db.execute(f"""SELECT c.*, (SELECT COUNT(*) FROM ideas i WHERE i.campaign_id = c.id
                                    AND {vis_sql}) AS n_ideas FROM campaigns c
                                    WHERE c.deadline IS NULL OR c.deadline >= date('now')
                                    ORDER BY c.deadline IS NULL, c.deadline""", vis_params).fetchall()
    return render_template("index.html", ideas=ideas, counts=counts, tasks=tasks, campaign=campaign,
                           campaigns=campaigns, camp_f=camp_f, mine_f=mine_f, is_new=is_new,
                           open_campaigns=open_campaigns,
                           status_f=status_f, cat_f=cat_f, q=q, sort=sort)


# --------------------------------------------------------------------------
# Routen: Idee anlegen / bearbeiten / einreichen
# --------------------------------------------------------------------------
@app.route("/ideen/neu", methods=["GET", "POST"])
@login_required
def idea_new():
    if request.method == "POST":
        data, missing = read_idea_form()
        access, access_error = read_access_form()
        submit = request.form.get("action") == "submit"
        if (missing and (submit or not data["title"])) or access_error:
            if missing:
                flash("Bitte ausfüllen: " + ", ".join(missing) + ". Die Felder sind unten rot markiert.", "error")
            if access_error:
                flash(access_error, "error")
            return render_template("idea_form.html", idea=data, new=True, **form_context(access=access, missing=missing))
        t = now()
        db = get_db()
        cur = db.execute(
            f"""INSERT INTO ideas ({", ".join(IDEA_FIELDS)}, status, author_id, created_at, updated_at,
                submitted_at, status_since) VALUES ({", ".join("?" * len(IDEA_FIELDS))},?,?,?,?,?,?)""",
            [data[f] for f in IDEA_FIELDS] + ["eingereicht" if submit else "entwurf",
                                              g.user["id"], t, t, t if submit else None, t])
        iid = cur.lastrowid
        log(iid, "Idee angelegt")
        save_access(iid, access)
        if submit:
            log(iid, "Idee eingereicht")
        db.commit()
        flash(f"Danke! Ihre Idee ist eingereicht. Als Nächstes prüft eine Vorprüfer:in, ob sie bewertungsreif ist – "
              f"in der Regel innerhalb von {DEADLINES['eingereicht']} Tagen. Den Stand sehen Sie jederzeit unter „Meine Ideen“."
              if submit else "Entwurf gespeichert. Sie finden ihn unter „Meine Ideen“.", "ok")
        return redirect(url_for("idea_detail", idea_id=iid))
    return render_template("idea_form.html", idea={}, new=True, **form_context())


@app.route("/ideen/<int:idea_id>/bearbeiten", methods=["GET", "POST"])
@login_required
def idea_edit(idea_id):
    idea = get_idea_or_404(idea_id)
    author_mode = author_can_edit(idea)
    if not (author_mode or admin_can_edit(idea)):
        abort(403)
    if request.method == "POST":
        data, missing = read_idea_form()
        access, access_error = read_access_form()
        if access_error:
            flash(access_error, "error")
            return render_template("idea_form.html", idea=dict(data, id=idea_id), new=False,
                                   author_mode=author_mode, **form_context(idea_id, access=access, missing=missing))
        if not author_mode:
            # Innovationsmanagement korrigiert eine eingereichte Idee: Status bleibt, alles Pflicht.
            if missing:
                flash("Bitte ausfüllen: " + ", ".join(missing) + ". Die Felder sind unten rot markiert.", "error")
                return render_template("idea_form.html", idea=dict(data, id=idea_id), new=False,
                                       author_mode=False, **form_context(idea_id, access=access, missing=missing))
            db = get_db()
            db.execute(f"""UPDATE ideas SET {", ".join(f + "=?" for f in IDEA_FIELDS)}, updated_at=?
                           WHERE id=?""", [data[f] for f in IDEA_FIELDS] + [now(), idea_id])
            log(idea_id, "Idee bearbeitet (Innovationsmanagement)")
            save_access(idea_id, access)
            db.commit()
            flash("Änderungen gespeichert. Der Status der Idee bleibt unverändert.", "ok")
            return redirect(url_for("idea_detail", idea_id=idea_id))
        submit = request.form.get("action") == "submit"
        if missing and (submit or not data["title"]):
            flash("Bitte ausfüllen: " + ", ".join(missing) + ". Die Felder sind unten rot markiert.", "error")
            return render_template("idea_form.html", idea=dict(data, id=idea_id), new=False,
                                   author_mode=True, **form_context(idea_id, access=access, missing=missing))
        t = now()
        new_status = "eingereicht" if submit else idea["status"]
        db = get_db()
        db.execute(
            f"""UPDATE ideas SET {", ".join(f + "=?" for f in IDEA_FIELDS)}, status=?, updated_at=?,
                submitted_at=COALESCE(?, submitted_at) WHERE id=?""",
            [data[f] for f in IDEA_FIELDS] + [new_status, t, t if submit else None, idea_id])
        if submit:
            set_status(idea_id, "eingereicht")
        log(idea_id, "Idee erneut eingereicht" if submit and idea["status"] == "ueberarbeitung"
            else "Idee eingereicht" if submit else "Idee bearbeitet")
        save_access(idea_id, access)
        db.commit()
        flash("Idee erneut eingereicht – sie geht wieder in die Vorprüfung." if submit else "Änderungen gespeichert.", "ok")
        return redirect(url_for("idea_detail", idea_id=idea_id))
    return render_template("idea_form.html", idea=idea, new=False, author_mode=author_mode,
                           **form_context(idea_id))


@app.route("/ideen/<int:idea_id>/zurueckziehen", methods=["POST"])
@login_required
def idea_withdraw(idea_id):
    """Einreicher:in holt eine eingereichte Idee zurück in den Entwurf, solange noch keine Vorprüfung lief."""
    idea = get_idea_or_404(idea_id)
    if not author_can_withdraw(idea):
        abort(403)
    db = get_db()
    set_status(idea_id, "entwurf")
    log(idea_id, "Einreichung zurückgezogen – wieder Entwurf")
    db.commit()
    flash("Die Idee ist wieder ein Entwurf. Sie können sie bearbeiten und erneut einreichen.", "ok")
    return redirect(url_for("idea_edit", idea_id=idea_id))


@app.route("/ideen/<int:idea_id>/loeschen", methods=["POST"])
@login_required
def idea_delete(idea_id):
    idea = get_idea_or_404(idea_id)
    if idea["status"] != "entwurf" or idea["author_id"] != g.user["id"]:
        abort(403)
    db = get_db()
    db.execute("DELETE FROM history WHERE idea_id = ?", (idea_id,))
    db.execute("DELETE FROM idea_access WHERE idea_id = ?", (idea_id,))
    db.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
    db.commit()
    flash("Entwurf gelöscht.", "ok")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------
# Routen: Detail, Review, Bewertung, Entscheidung
# --------------------------------------------------------------------------
@app.route("/ideen/<int:idea_id>")
@login_required
def idea_detail(idea_id):
    idea = get_idea_or_404(idea_id)
    db = get_db()
    reviews = db.execute(
        """SELECT r.*, u.name AS reviewer_name FROM reviews r JOIN users u ON u.id = r.reviewer_id
           WHERE idea_id = ? ORDER BY r.created_at DESC, r.id DESC""", (idea_id,)).fetchall()
    evals, total, per_criterion, spread = idea_scores(idea_id)
    history = db.execute(
        """SELECT h.*, u.name AS user_name FROM history h JOIN users u ON u.id = h.user_id
           WHERE idea_id = ? ORDER BY h.id DESC""", (idea_id,)).fetchall()
    own = idea["author_id"] == g.user["id"]
    my_eval = next((e for e in evals if e["evaluator_id"] == g.user["id"]), None)

    can = dict(
        edit=author_can_edit(idea),
        withdraw=author_can_withdraw(idea),
        admin_edit=admin_can_edit(idea),
        review=has_role("reviewer") and not own and idea["status"] == "eingereicht",
        evaluate=has_role("bewerter") and not own and idea["status"] == "in_bewertung",
        decide=is_admin() and idea["status"] == "in_bewertung",
        implement=is_admin() and idea["status"] == "angenommen",
        complete=idea["status"] == "in_umsetzung" and (is_admin() or idea["impl_owner_id"] == g.user["id"]),
        support=not own and idea["status"] not in ("entwurf",) + CLOSED,
        comment=idea["status"] != "entwurf",
    )
    # Einzelbewertungen sehen nur Bewerter:innen (nach eigener Abgabe) und das Innovationsmanagement,
    # um Ankereffekte zu vermeiden.
    show_eval_details = is_admin() or my_eval is not None or idea["status"] in (
        "angenommen", "in_umsetzung") + CLOSED
    acc_circles, acc_users = idea_access(idea_id)
    comments = db.execute("""SELECT c.*, u.name AS user_name, u.department FROM comments c
                             JOIN users u ON u.id = c.user_id WHERE idea_id = ? ORDER BY c.id""",
                          (idea_id,)).fetchall()
    supporters = db.execute("""SELECT u.name FROM supports s JOIN users u ON u.id = s.user_id
                               WHERE idea_id = ? ORDER BY s.created_at""", (idea_id,)).fetchall()
    i_support = any(True for _ in db.execute("SELECT 1 FROM supports WHERE idea_id=? AND user_id=?",
                                             (idea_id, g.user["id"])))
    campaign = db.execute("SELECT * FROM campaigns WHERE id = ?", (idea["campaign_id"],)).fetchone() \
        if idea["campaign_id"] else None
    impl_owner = db.execute("SELECT * FROM users WHERE id = ?", (idea["impl_owner_id"],)).fetchone() \
        if idea["impl_owner_id"] else None
    similar = similar_ideas(idea["title"], idea["summary"], exclude_id=idea_id) \
        if idea["status"] != "entwurf" else []
    ko_flag = any(e["sicherheit"] == 1 for e in evals)
    users = db.execute("SELECT * FROM users ORDER BY name").fetchall() if can["implement"] else []
    pending = next_step_hint(idea, can, own, evaluated=my_eval is not None)
    feedback = latest_feedback(idea_id) if idea["status"] in (
        "ueberarbeitung", "abgelehnt", "zurueckgestellt", "angenommen", "in_umsetzung", "weitergeleitet") else None
    # In der Vorprüfung beendet (abgelehnt ohne Bewertungen oder weitergeleitet)? Dann endet der Ablauf bei Schritt 2.
    stopped_at_precheck = idea["status"] == "weitergeleitet" or (idea["status"] == "abgelehnt" and not evals)
    next_task = next((t for t in my_tasks() if t[1]["id"] != idea_id), None)
    if any(t[1]["id"] == idea_id for t in my_tasks()):
        next_task = None   # erst die Aufgabe auf dieser Seite erledigen
    return render_template("idea_detail.html", idea=idea, reviews=reviews, evals=evals,
                           pending=pending, feedback=feedback, stopped_at_precheck=stopped_at_precheck, own=own,
                           next_task=next_task, score_hidden=score_hidden(idea, my_eval is not None),
                           acc_circles=acc_circles, acc_users=acc_users, spread=spread,
                           comments=comments, supporters=supporters, i_support=i_support,
                           campaign=campaign, impl_owner=impl_owner, similar=similar,
                           ko_flag=ko_flag, users=users,
                           total=total, per_criterion=per_criterion, history=history,
                           can=can, my_eval=my_eval, show_eval_details=show_eval_details,
                           weighted_score=weighted_score)


@app.route("/ideen/<int:idea_id>/review", methods=["POST"])
@login_required
def idea_review(idea_id):
    idea = get_idea_or_404(idea_id)
    if not has_role("reviewer") or idea["author_id"] == g.user["id"] or idea["status"] != "eingereicht":
        abort(403)
    decision = request.form.get("decision")
    comment = (request.form.get("comment") or "").strip()
    mapping = {"freigegeben": ("in_bewertung", "Vorprüfung: zur Bewertung freigegeben"),
               "ueberarbeitung": ("ueberarbeitung", "Vorprüfung: Überarbeitung angefordert"),
               "abgelehnt": ("abgelehnt", "Vorprüfung: abgelehnt"),
               "vorschlagswesen": ("weitergeleitet", "Vorprüfung: an das betriebliche Vorschlagswesen weitergeleitet")}
    checks = [k for k, _ in REVIEW_CHECKS if request.form.get("check_" + k)]
    ip_flag = 1 if request.form.get("ip_flag") else 0
    if decision not in mapping or not comment:
        flash("Bitte Entscheidung wählen und eine Begründung angeben.", "error")
        return redirect(url_for("idea_detail", idea_id=idea_id) + "#review")
    if decision == "freigegeben" and len(checks) < len(REVIEW_CHECKS):
        flash("Für eine Freigabe müssen alle Prüfpunkte bestätigt sein. Andernfalls bitte "
              "Überarbeitung anfordern oder ablehnen.", "error")
        return redirect(url_for("idea_detail", idea_id=idea_id) + "#review")
    db = get_db()
    db.execute("INSERT INTO reviews (idea_id, reviewer_id, decision, comment, checks, ip_flag, created_at) "
               "VALUES (?,?,?,?,?,?,?)", (idea_id, g.user["id"], decision, comment, ",".join(checks),
                                          ip_flag, now()))
    new_status, action = mapping[decision]
    set_status(idea_id, new_status)
    log(idea_id, action, comment)
    if ip_flag:
        log(idea_id, "Mögliche Erfindung – Meldung an Patentabteilung empfohlen")
    db.commit()
    flash("Vorprüfung gespeichert.", "ok")
    return redirect(url_for("idea_detail", idea_id=idea_id))


@app.route("/ideen/<int:idea_id>/bewertung", methods=["POST"])
@login_required
def idea_evaluate(idea_id):
    idea = get_idea_or_404(idea_id)
    if not has_role("bewerter") or idea["author_id"] == g.user["id"] or idea["status"] != "in_bewertung":
        abort(403)
    try:
        scores = {}
        for k in CRITERIA_KEYS:
            v = request.form[k]
            scores[k] = None if v == "na" else int(v)
            if scores[k] is not None and not 1 <= scores[k] <= 5:
                raise ValueError
    except (KeyError, ValueError):
        flash("Bitte jedes Kriterium mit 1 bis 5 Punkten oder „k. A.“ bewerten.", "error")
        return redirect(url_for("idea_detail", idea_id=idea_id) + "#bewertung")
    if sum(v is not None for v in scores.values()) < 4:
        flash("Bitte mindestens 4 der 6 Kriterien bewerten – sonst ist die Bewertung nicht aussagekräftig.", "error")
        return redirect(url_for("idea_detail", idea_id=idea_id) + "#bewertung")
    comment = (request.form.get("comment") or "").strip()
    db = get_db()
    existed = db.execute("SELECT 1 FROM evaluations WHERE idea_id=? AND evaluator_id=?",
                         (idea_id, g.user["id"])).fetchone()
    db.execute(
        f"""INSERT INTO evaluations (idea_id, evaluator_id, {", ".join(CRITERIA_KEYS)}, comment, created_at)
            VALUES (?,?,{", ".join("?" * len(CRITERIA_KEYS))},?,?)
            ON CONFLICT(idea_id, evaluator_id) DO UPDATE SET
            {", ".join(f"{k}=excluded.{k}" for k in CRITERIA_KEYS)},
            comment=excluded.comment, created_at=excluded.created_at""",
        [idea_id, g.user["id"]] + [scores[k] for k in CRITERIA_KEYS] + [comment, now()])
    db.execute("UPDATE ideas SET updated_at=? WHERE id=?", (now(), idea_id))
    log(idea_id, "Bewertung aktualisiert" if existed else "Bewertung abgegeben")
    db.commit()
    flash("Bewertung gespeichert.", "ok")
    return redirect(url_for("idea_detail", idea_id=idea_id))


@app.route("/ideen/<int:idea_id>/entscheidung", methods=["POST"])
@login_required
def idea_decide(idea_id):
    idea = get_idea_or_404(idea_id)
    if not is_admin() or idea["status"] != "in_bewertung":
        abort(403)
    decision = request.form.get("decision")
    comment = (request.form.get("comment") or "").strip()
    labels = {"angenommen": "angenommen", "zurueckgestellt": "zurückgestellt", "abgelehnt": "abgelehnt"}
    if decision not in labels or not comment:
        flash("Bitte Entscheidung wählen und begründen.", "error")
        return redirect(url_for("idea_detail", idea_id=idea_id) + "#entscheidung")
    db = get_db()
    set_status(idea_id, decision)
    log(idea_id, f"Entscheidung: {labels[decision]}", comment)
    db.commit()
    flash("Entscheidung gespeichert.", "ok")
    return redirect(url_for("idea_detail", idea_id=idea_id))


@app.route("/ideen/<int:idea_id>/umsetzung", methods=["POST"])
@login_required
def idea_implement(idea_id):
    """Angenommene Idee in die Umsetzung überführen – mit verantwortlicher Person."""
    idea = get_idea_or_404(idea_id)
    if not is_admin() or idea["status"] != "angenommen":
        abort(403)
    owner = request.form.get("owner_id", "")
    note = (request.form.get("note") or "").strip()
    owner_row = get_db().execute("SELECT * FROM users WHERE id = ?", (int(owner),)).fetchone() \
        if owner.isdigit() else None
    if owner_row is None:
        flash("Bitte eine verantwortliche Person wählen.", "error")
        return redirect(url_for("idea_detail", idea_id=idea_id) + "#umsetzung")
    db = get_db()
    db.execute("UPDATE ideas SET impl_owner_id=?, impl_note=? WHERE id=?", (owner_row["id"], note, idea_id))
    set_status(idea_id, "in_umsetzung")
    log(idea_id, f"Umsetzung gestartet – verantwortlich: {owner_row['name']}", note or None)
    db.commit()
    flash("Umsetzung gestartet.", "ok")
    return redirect(url_for("idea_detail", idea_id=idea_id))


@app.route("/ideen/<int:idea_id>/umgesetzt", methods=["POST"])
@login_required
def idea_complete(idea_id):
    idea = get_idea_or_404(idea_id)
    if idea["status"] != "in_umsetzung" or not (is_admin() or idea["impl_owner_id"] == g.user["id"]):
        abort(403)
    result = (request.form.get("result") or "").strip()
    if not result:
        flash("Bitte das Ergebnis der Umsetzung kurz beschreiben.", "error")
        return redirect(url_for("idea_detail", idea_id=idea_id) + "#umsetzung")
    set_status(idea_id, "umgesetzt")
    log(idea_id, "Umsetzung abgeschlossen", result)
    get_db().commit()
    flash("Die Idee ist jetzt als umgesetzt markiert.", "ok")
    return redirect(url_for("idea_detail", idea_id=idea_id))


@app.route("/ideen/<int:idea_id>/kommentar", methods=["POST"])
@login_required
def idea_comment(idea_id):
    idea = get_idea_or_404(idea_id)
    text = (request.form.get("text") or "").strip()
    if idea["status"] == "entwurf":
        abort(403)
    if text:
        db = get_db()
        db.execute("INSERT INTO comments (idea_id, user_id, text, created_at) VALUES (?,?,?,?)",
                   (idea_id, g.user["id"], text[:2000], now()))
        db.commit()
    return redirect(url_for("idea_detail", idea_id=idea_id) + "#diskussion")


@app.route("/ideen/<int:idea_id>/unterstuetzen", methods=["POST"])
@login_required
def idea_support(idea_id):
    idea = get_idea_or_404(idea_id)
    if idea["author_id"] == g.user["id"] or idea["status"] in ("entwurf",) + CLOSED:
        abort(403)
    db = get_db()
    if db.execute("SELECT 1 FROM supports WHERE idea_id=? AND user_id=?", (idea_id, g.user["id"])).fetchone():
        db.execute("DELETE FROM supports WHERE idea_id=? AND user_id=?", (idea_id, g.user["id"]))
    else:
        db.execute("INSERT INTO supports VALUES (?,?,?)", (idea_id, g.user["id"], now()))
    db.commit()
    return redirect(url_for("idea_detail", idea_id=idea_id))


@app.route("/api/aehnliche")
@login_required
def api_similar():
    exclude = request.args.get("exclude", "")
    hits = similar_ideas(request.args.get("title", ""), request.args.get("summary", ""),
                         exclude_id=int(exclude) if exclude.isdigit() else None)
    return jsonify([dict(id=h["id"], title=h["title"], status=STATUS[h["status"]][0],
                         similarity=h["similarity"], url=url_for("idea_detail", idea_id=h["id"]))
                    for h in hits])


# --------------------------------------------------------------------------
# Kampagnen (Challenges) – Innovationsmanagement legt an, alle reichen ein
# --------------------------------------------------------------------------
@app.route("/kampagnen", methods=["GET", "POST"])
@login_required
def campaigns():
    db = get_db()
    if request.method == "POST":
        if not is_admin():
            abort(403)
        f = {k: (request.form.get(k) or "").strip() for k in ("title", "problem", "focus", "sponsor_id", "deadline")}
        if not f["title"] or not f["problem"] or not f["sponsor_id"].isdigit():
            flash("Bitte Titel, Problemstellung und Sponsor:in angeben.", "error")
        else:
            db.execute("""INSERT INTO campaigns (title, problem, focus, sponsor_id, deadline, created_at)
                          VALUES (?,?,?,?,?,?)""", (f["title"], f["problem"], f["focus"],
                                                    int(f["sponsor_id"]), f["deadline"] or None, now()))
            db.commit()
            flash("Kampagne angelegt.", "ok")
            return redirect(url_for("campaigns"))
    vis_sql, vis_params = visible_sql()
    rows = db.execute(f"""SELECT c.*, u.name AS sponsor_name,
                          (SELECT COUNT(*) FROM ideas i WHERE i.campaign_id = c.id AND {vis_sql}) AS n_ideas
                          FROM campaigns c JOIN users u ON u.id = c.sponsor_id
                          ORDER BY c.deadline IS NULL, c.deadline""", vis_params).fetchall()
    users = db.execute("SELECT * FROM users ORDER BY name").fetchall()
    return render_template("campaigns.html", campaigns=rows, users=users,
                           today=datetime.now().strftime("%Y-%m-%d"))


@app.route("/kampagnen/<int:cid>", methods=["POST"])
@login_required
def campaign_edit(cid):
    """Innovationsmanagement: Kampagne korrigieren oder vorzeitig beenden."""
    if not is_admin():
        abort(403)
    db = get_db()
    if db.execute("SELECT 1 FROM campaigns WHERE id = ?", (cid,)).fetchone() is None:
        abort(404)
    if request.form.get("action") == "beenden":
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        db.execute("UPDATE campaigns SET deadline = ? WHERE id = ?", (yesterday, cid))
        flash("Kampagne beendet. Neue Ideen können ihr nicht mehr zugeordnet werden.", "ok")
    else:
        f = {k: (request.form.get(k) or "").strip() for k in ("title", "problem", "focus", "sponsor_id", "deadline")}
        if not f["title"] or not f["problem"] or not f["sponsor_id"].isdigit():
            flash("Bitte Titel, Problemstellung und Sponsor:in angeben.", "error")
            return redirect(url_for("campaigns"))
        db.execute("UPDATE campaigns SET title=?, problem=?, focus=?, sponsor_id=?, deadline=? WHERE id=?",
                   (f["title"], f["problem"], f["focus"], int(f["sponsor_id"]), f["deadline"] or None, cid))
        flash("Kampagne gespeichert.", "ok")
    db.commit()
    return redirect(url_for("campaigns"))


# --------------------------------------------------------------------------
# Hilfe für neue Benutzer:innen
# --------------------------------------------------------------------------
@app.route("/so-gehts")
@login_required
def help_page():
    return render_template("help.html")


# --------------------------------------------------------------------------
# Kennzahlen für das Innovationsmanagement
# --------------------------------------------------------------------------
@app.route("/kennzahlen")
@login_required
def kpis():
    if not is_admin():
        abort(403)
    db = get_db()
    ideas = db.execute("""SELECT i.*, u.name AS author_name FROM ideas i JOIN users u ON u.id = i.author_id
                          WHERE i.status != 'entwurf'""").fetchall()
    n_users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    authors = {i["author_id"] for i in ideas}
    by_status = {k: sum(1 for i in ideas if i["status"] == k) for k in STATUS if k != "entwurf"}
    by_cat = {c: sum(1 for i in ideas if i["category"] == c) for c in CATEGORIES}
    by_goal = {k: sum(1 for i in ideas if k in goals_of(i["goal"])) for k in GOALS}   # Mehrfachnennung möglich
    # Weitergeleitete Ideen sind keine Entscheidung über Produktinnovation -> nicht in die Annahmequote
    decided = [i for i in ideas if i["status"] in ("angenommen", "in_umsetzung", "umgesetzt", "zurueckgestellt", "abgelehnt")]
    accepted = [i for i in decided if i["status"] in ("angenommen", "in_umsetzung", "umgesetzt")]
    # Durchlaufzeit Einreichung -> erstes Review
    review_days = []
    for r in db.execute("""SELECT i.submitted_at, MIN(r.created_at) AS first_review FROM ideas i
                           JOIN reviews r ON r.idea_id = i.id GROUP BY i.id"""):
        if r["submitted_at"]:
            review_days.append(max(0, (datetime.strptime(r["first_review"][:16], "%Y-%m-%d %H:%M") -
                                       datetime.strptime(r["submitted_at"][:16], "%Y-%m-%d %H:%M")).days))
    overdue = sorted([dict(i, overdue=overdue_days(i)) for i in ideas if overdue_days(i) > 0],
                     key=lambda i: -i["overdue"])
    ip_count = db.execute("SELECT COUNT(DISTINCT idea_id) FROM reviews WHERE ip_flag = 1").fetchone()[0]
    stats = dict(
        submitted=len(ideas),
        participation=round(100 * len(authors) / n_users) if n_users else 0,
        authors=len(authors), users=n_users,
        acceptance=round(100 * len(accepted) / len(decided)) if decided else None,
        implemented=by_status.get("umgesetzt", 0),
        avg_review_days=round(sum(review_days) / len(review_days), 1) if review_days else None,
        ip=ip_count,
        forwarded=by_status.get("weitergeleitet", 0),
        forwarded_pct=round(100 * by_status.get("weitergeleitet", 0) / len(ideas)) if ideas else 0,
    )
    return render_template("kpis.html", stats=stats, by_status=by_status, by_cat=by_cat, by_goal=by_goal,
                           overdue=overdue)


# --------------------------------------------------------------------------
# Benutzerkreise: jede:r darf anlegen; ändern/löschen dürfen Ersteller:in und Innovationsmanagement
# --------------------------------------------------------------------------
def can_manage_circle(circle):
    return is_admin() or circle["created_by"] == g.user["id"]


def read_circle_form():
    name = (request.form.get("name") or "").strip()
    desc = (request.form.get("description") or "").strip()
    members = sorted({int(x) for x in request.form.getlist("member_ids") if x.isdigit()})
    return name, desc, members


@app.route("/kreise", methods=["GET", "POST"])
@login_required
def circles():
    db = get_db()
    if request.method == "POST":
        name, desc, members = read_circle_form()
        if not name or not members:
            flash("Bitte Namen und mindestens ein Mitglied angeben.", "error")
        elif db.execute("SELECT 1 FROM circles WHERE name = ?", (name,)).fetchone():
            flash("Ein Benutzerkreis mit diesem Namen existiert bereits.", "error")
        else:
            cid = db.execute("INSERT INTO circles (name, description, created_by, created_at) VALUES (?,?,?,?)",
                             (name, desc, g.user["id"], now())).lastrowid
            db.executemany("INSERT INTO circle_members VALUES (?,?)", [(cid, m) for m in members])
            db.commit()
            flash(f"Benutzerkreis „{name}“ angelegt.", "ok")
            return redirect(url_for("circles"))
    rows = db.execute("""SELECT c.*, u.name AS creator_name FROM circles c
                         JOIN users u ON u.id = c.created_by ORDER BY c.name""").fetchall()
    members = {}
    for r in db.execute("""SELECT m.circle_id, u.id, u.name FROM circle_members m
                           JOIN users u ON u.id = m.user_id ORDER BY u.name"""):
        members.setdefault(r["circle_id"], []).append(r)
    users = db.execute("SELECT * FROM users ORDER BY name").fetchall()
    return render_template("circles.html", circles=rows, members=members, users=users,
                           can_manage=can_manage_circle)


@app.route("/kreise/<int:circle_id>", methods=["POST"])
@login_required
def circle_update(circle_id):
    db = get_db()
    circle = db.execute("SELECT * FROM circles WHERE id = ?", (circle_id,)).fetchone()
    if circle is None:
        abort(404)
    if not can_manage_circle(circle):
        abort(403)
    name, desc, members = read_circle_form()
    if not name or not members:
        flash("Bitte Namen und mindestens ein Mitglied angeben.", "error")
        return redirect(url_for("circles"))
    if db.execute("SELECT 1 FROM circles WHERE name = ? AND id != ?", (name, circle_id)).fetchone():
        flash("Ein Benutzerkreis mit diesem Namen existiert bereits.", "error")
        return redirect(url_for("circles"))
    db.execute("UPDATE circles SET name=?, description=? WHERE id=?", (name, desc, circle_id))
    db.execute("DELETE FROM circle_members WHERE circle_id=?", (circle_id,))
    db.executemany("INSERT INTO circle_members VALUES (?,?)", [(circle_id, m) for m in members])
    db.commit()
    flash(f"Benutzerkreis „{name}“ gespeichert.", "ok")
    return redirect(url_for("circles"))


@app.route("/kreise/<int:circle_id>/loeschen", methods=["POST"])
@login_required
def circle_delete(circle_id):
    db = get_db()
    circle = db.execute("SELECT * FROM circles WHERE id = ?", (circle_id,)).fetchone()
    if circle is None:
        abort(404)
    if not can_manage_circle(circle):
        abort(403)
    used = db.execute("SELECT COUNT(*) FROM idea_access WHERE circle_id=?", (circle_id,)).fetchone()[0]
    if used:
        flash(f"„{circle['name']}“ wird noch von {anzahl(used, 'Idee', 'Ideen')} zur Sichtbarkeit verwendet und kann "
              "nicht gelöscht werden. Bitte zuerst die Sichtbarkeit dieser Ideen ändern.", "error")
        return redirect(url_for("circles"))
    db.execute("DELETE FROM circle_members WHERE circle_id=?", (circle_id,))
    db.execute("DELETE FROM circles WHERE id=?", (circle_id,))
    db.commit()
    flash("Benutzerkreis gelöscht.", "ok")
    return redirect(url_for("circles"))


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------
@app.route("/export.csv")
@login_required
def export_csv():
    if not is_admin():
        abort(403)
    rows = get_db().execute(
        """SELECT i.*, u.name AS author_name, u.department AS author_department
           FROM ideas i JOIN users u ON u.id = i.author_id WHERE i.status != 'entwurf'
           ORDER BY i.id""").fetchall()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["ID", "Titel", "Kategorie", "Ziele", "Status", "Einreicher", "Abteilung", "Eingereicht",
                "Sichtbarkeit", "TRL", "Unterstützungen", "Anzahl Bewertungen", "Score"] + [c[1] for c in CRITERIA])
    for r in rows:
        evals, total, per, _ = idea_scores(r["id"])
        w.writerow([r["id"], r["title"], r["category"], ", ".join(GOALS[k][0] for k in goals_of(r["goal"])),
                    STATUS[r["status"]][0], r["author_name"],
                    r["author_department"], r["submitted_at"],
                    "alle" if r["visibility"] == "alle" else "eingeschränkt", r["trl"] or "",
                    get_db().execute("SELECT COUNT(*) FROM supports WHERE idea_id=?", (r["id"],)).fetchone()[0],
                    len(evals),
                    str(total).replace(".", ",") if total else ""] +
                   [str(per[k]).replace(".", ",") if per and per[k] is not None else "" for k in CRITERIA_KEYS])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=ideen_export.csv"})


@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403, msg="Keine Berechtigung für diese Aktion."), 403


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404, msg="Seite nicht gefunden."), 404


def _free_port(preferred):
    """Bevorzugten Port nehmen, sonst einen freien vom Betriebssystem holen."""
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return sock.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Kein freier Port gefunden")


def run_standalone():
    """Start wie bei der Windows-.exe: Produktions-Webserver, Browser öffnet sich automatisch."""
    from waitress import serve

    try:
        sys.stdout.reconfigure(line_buffering=True)  # Startmeldung sofort anzeigen
    except (AttributeError, ValueError):
        pass
    init_db()
    port = _free_port(int(os.environ.get("PORT", 5050)))
    url = f"http://127.0.0.1:{port}"
    print("=" * 64)
    print("  Ideenportal Produktinnovation")
    print(f"  Läuft unter:  {url}")
    print(f"  Daten:        {DB_PATH}")
    print("  Zum Beenden dieses Fenster schließen (oder Strg+C).")
    print("=" * 64)
    if not os.environ.get("IDEEN_NO_BROWSER"):
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    serve(app, host="127.0.0.1", port=port, threads=8)


if __name__ == "__main__":
    if FROZEN or "--standalone" in sys.argv:
        try:
            run_standalone()
        except Exception as exc:  # Fenster nicht sofort schließen, damit die Meldung lesbar bleibt
            print(f"\nFEHLER: {exc}")
            if FROZEN:
                input("Enter drücken zum Beenden …")
            raise
    else:
        init_db()
        app.run(debug=True, port=int(os.environ.get("PORT", 5050)))
