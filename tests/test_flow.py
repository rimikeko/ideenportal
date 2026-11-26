"""End-to-End-Test des gesamten Ablaufs (Flask-Testclient, temporäre Datenbank).
Ausführen:  python tests/test_flow.py"""
import os, sys, tempfile
os.environ["IDEEN_DB"] = tempfile.mktemp(suffix=".db")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import app as m
CHK = {"check_" + k: "on" for k, _ in m.REVIEW_CHECKS}
m.init_db()
c = m.app.test_client()
def login(uid): c.post("/login", data={"user_id": uid})
def ok(r, code=200): assert r.status_code == code, (r.status_code, r.data[:300])
login(1)
for p in ["/", "/?sort=score", "/ideen/1", "/ideen/2", "/ideen/neu"]: ok(c.get(p))
ok(c.get("/ideen/3"), 404)  # Entwurf eines anderen
r = c.post("/ideen/neu", data=dict(title="Test", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit")); ok(r, 302)
nid = int(r.headers["Location"].rsplit("/",1)[1])
ok(c.post(f"/ideen/{nid}/review", data=dict(decision="freigegeben", comment="x")), 403)  # Einreicher darf nicht reviewen
login(3); ok(c.post(f"/ideen/{nid}/review", data=dict(decision="ueberarbeitung", comment="mehr Zahlen")), 302)
login(1); ok(c.get(f"/ideen/{nid}/bearbeiten"))
ok(c.post(f"/ideen/{nid}/bearbeiten", data=dict(title="Test 2", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit")), 302)
login(3); ok(c.post(f"/ideen/{nid}/review", data=dict(CHK, decision="freigegeben", comment="ok")), 302)
sc = {k: 4 for k in m.CRITERIA_KEYS}
for u in (4, 5): login(u); ok(c.post(f"/ideen/{nid}/bewertung", data=dict(sc, comment="gut")), 302)
login(5); ok(c.post(f"/ideen/{nid}/bewertung", data=dict(sc, kundennutzen=5)), 302)  # Update
login(6); ok(c.get(f"/ideen/{nid}")); ok(c.get("/"))
ok(c.post(f"/ideen/{nid}/entscheidung", data=dict(decision="angenommen", comment="go")), 302)
r = c.get("/export.csv"); ok(r); print(r.data.decode("utf-8-sig").splitlines()[:3])
with m.app.app_context(): print(m.idea_scores(nid)[1:])

# Demo-Benutzer:innen: genau die vorgesehenen Personen
with m.app.app_context():
    names = {r[0] for r in m.get_db().execute("SELECT name FROM users")}
assert names == {"Max Mustermann", "Jonas Weber", "Dr. Miriam Schulz", "Lea Fischer", "Dr. Karl Neumann",
                 "Sabine Wolf", "Paul Becker"}, names
# Zurueckziehen: Idee 2 gehoert Jonas (2), Status eingereicht
login(1); ok(c.post("/ideen/2/zurueckziehen"), 403)          # fremde Idee
login(2); ok(c.post("/ideen/2/zurueckziehen"), 302)
ok(c.get("/ideen/2/bearbeiten"))
ok(c.post("/ideen/2/bearbeiten", data=dict(title="Zwilling v2", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit")), 302)
ok(c.post("/ideen/2/zurueckziehen"), 302)                    # nochmal ok, da wieder eingereicht
ok(c.post("/ideen/2/bearbeiten", data=dict(title="Zwilling v3", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit")), 302)
login(3); ok(c.post("/ideen/2/review", data=dict(CHK, decision="freigegeben", comment="ok")), 302)
login(2); ok(c.post("/ideen/2/zurueckziehen"), 403)          # nach Review nicht mehr
ok(c.get("/ideen/2/bearbeiten"), 403)
# Admin bearbeitet Idee 1 (in Bewertung) – Status bleibt
login(6); r = c.get("/ideen/1"); assert "Bearbeiten (Innovationsmanagement)" in r.data.decode()
r = c.get("/ideen/1/bearbeiten"); ok(r); assert "value=\"submit\"" not in r.data.decode()
ok(c.post("/ideen/1/bearbeiten", data=dict(title="Korrigiert", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit")), 302)
with m.app.app_context():
    row = m.get_db().execute("SELECT title, status FROM ideas WHERE id=1").fetchone()
    assert tuple(row) == ("Korrigiert", "in_bewertung"), tuple(row)
    assert m.get_db().execute("SELECT COUNT(*) FROM evaluations WHERE idea_id=1").fetchone()[0] == 1
login(4); ok(c.get("/ideen/1/bearbeiten"), 403)              # Bewerter:in darf nicht

# --- Sichtbarkeit
login(2)   # Jonas ist nicht im Antriebs-Kernteam
ok(c.get("/ideen/1"), 404)
assert "Einspritzkopf" not in c.get("/").data.decode()
assert "Einspritzkopf" not in c.get("/?sort=score").data.decode()
ok(c.get("/ideen/1/bearbeiten"), 404); ok(c.post("/ideen/1/review", data=dict(decision="freigegeben", comment="x")), 404)
login(5); ok(c.get("/ideen/1"))   # Karl ist im Kreis
# Eingeschraenkt ohne Auswahl -> Fehler
login(2)
r = c.post("/ideen/neu", data=dict(title="Geheim", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit", visibility="eingeschraenkt"))
ok(r); assert "mindestens einen Benutzerkreis" in r.data.decode()
# nur fuer Karl (5) sichtbar
r = c.post("/ideen/neu", data=dict(title="Geheim", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit", visibility="eingeschraenkt", user_ids="5")); ok(r, 302)
gid = int(r.headers["Location"].rsplit("/",1)[1])
login(3); ok(c.get(f"/ideen/{gid}"), 404); assert "Geheim" not in c.get("/").data.decode()   # Reviewerin sieht nichts, keine Aufgabe
login(5); ok(c.get(f"/ideen/{gid}"))
login(6); r = c.get(f"/ideen/{gid}"); ok(r); assert "Karl Neumann" in r.data.decode()
# Kreise verwalten
login(2); ok(c.get("/kreise"))
ok(c.post("/kreise", data=dict(name="Team X", member_ids=["2","3"])), 302)
ok(c.post("/kreise/1", data=dict(name="Hack", member_ids=["2"])), 403)        # fremder Kreis
ok(c.post("/kreise/1/loeschen"), 403)
login(6); r = c.post("/kreise/1/loeschen", follow_redirects=True); assert "noch von 1 Idee" in r.data.decode()
# Sichtbarkeit fuer Kreis "Team X" -> Reviewerin 3 sieht die Idee
login(2); ok(c.post("/ideen/neu", data=dict(title="TeamIdee", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit", visibility="eingeschraenkt", circle_ids="3")), 302)
login(3); assert "TeamIdee" in c.get("/").data.decode()
login(4); assert "TeamIdee" not in c.get("/").data.decode()

# --- Review ohne Checkliste wird nicht freigegeben
login(1); r = c.post("/ideen/neu", data=dict(title="Kryotank Sensorik", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit")); kid = int(r.headers["Location"].rsplit("/",1)[1])
login(3); c.post(f"/ideen/{kid}/review", data=dict(decision="freigegeben", comment="ok"))
with m.app.app_context(): assert m.get_db().execute("SELECT status FROM ideas WHERE id=?", (kid,)).fetchone()[0] == "eingereicht"
ok(c.post(f"/ideen/{kid}/review", data=dict(CHK, decision="freigegeben", comment="ok", ip_flag="on")), 302)
# --- Bewertung mit k.A.; weniger als 4 Kriterien -> abgelehnt
login(4); sc = {k: "na" for k in m.CRITERIA_KEYS}; sc.update(kundennutzen="5", machbarkeit="4", wirtschaftlichkeit="3")
c.post(f"/ideen/{kid}/bewertung", data=sc)
with m.app.app_context(): assert m.get_db().execute("SELECT COUNT(*) FROM evaluations WHERE idea_id=?", (kid,)).fetchone()[0] == 0
sc["strategie"] = "4"; ok(c.post(f"/ideen/{kid}/bewertung", data=sc), 302)
with m.app.app_context():
    _, total, per, spread = m.idea_scores(kid)
    W = {k: w for k, _, w, _ in m.CRITERIA}; given = dict(kundennutzen=5, machbarkeit=4, wirtschaftlichkeit=3, strategie=4)
    expected = sum(v * W[k] for k, v in given.items()) / sum(W[k] for k in given)   # k.A. wird herausgerechnet
    assert per["sicherheit"] is None and abs(total - expected) < 0.01, (total, expected, per)
    assert abs(sum(W.values()) - 1) < 1e-9   # Gewichte summieren sich auf 100 %
login(5); sc2 = {k: "1" for k in m.CRITERIA_KEYS}; ok(c.post(f"/ideen/{kid}/bewertung", data=sc2), 302)
login(6); r = c.get(f"/ideen/{kid}").data.decode(); assert "uneinig" in r and "K.-o.-Hinweis" in r and "Schutzrecht" in r
# --- Entscheidung -> Umsetzung -> umgesetzt
ok(c.post(f"/ideen/{kid}/entscheidung", data=dict(decision="angenommen", comment="go")), 302)
ok(c.post(f"/ideen/{kid}/umsetzung", data=dict(owner_id="2", note="Studie")), 302)
login(2); assert "Umsetzung verantworten" in c.get("/").data.decode()
ok(c.post(f"/ideen/{kid}/umgesetzt", data=dict(result="Sensor qualifiziert")), 302)
login(4); ok(c.post(f"/ideen/{kid}/umgesetzt", data=dict(result="x")), 403)
# --- Kommentare & Unterstuetzung
login(4); ok(c.post("/ideen/2/kommentar", data=dict(text="Gute Idee")), 302); ok(c.post("/ideen/2/unterstuetzen"), 302)
r = c.get("/ideen/2").data.decode(); assert "Gute Idee" in r and "✓ Unterstützt" in r
login(2); ok(c.post("/ideen/2/unterstuetzen"), 403)   # eigene Idee
# --- Dubletten-API respektiert Sichtbarkeit
login(4); hits = c.get("/api/aehnliche?title=Sensorik für Kryotanks").get_json(); assert any(h["id"] == kid for h in hits), hits
login(5); assert any(h["title"] == "Geheim" for h in c.get("/api/aehnliche?title=Geheim").get_json())
login(1); assert not any(h["title"] == "Geheim" for h in c.get("/api/aehnliche?title=Geheim").get_json())
# --- Kampagnen & Kennzahlen
login(2); ok(c.get("/kampagnen")); ok(c.post("/kampagnen", data=dict(title="x", problem="y", sponsor_id="6")), 403)
ok(c.get("/?kampagne=1")); ok(c.get("/ideen/neu?kampagne=1")); ok(c.get("/kennzahlen"), 403)
login(6); ok(c.post("/kampagnen", data=dict(title="Startkosten", problem="y", sponsor_id="6", deadline="2099-01-01")), 302)
r = c.get("/kennzahlen"); ok(r); assert "Beteiligung" in r.data.decode()
ok(c.get("/export.csv"))

# Hinweis "Review ausstehend" mit Benutzerwechsel für Einreicher:in / eigene Idee
login(1)
r = c.post("/ideen/neu", data=dict(title="Hinweis-Test Ventil", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", goals="produkt", action="submit"))
nid = int(r.headers["Location"].rstrip("/").split("/")[-1])
page = c.get(f"/ideen/{nid}").get_data(as_text=True)
assert "Vorprüfung ausstehend" in page and "Vier-Augen-Prinzip" in page and "Als Dr. Miriam Schulz" in page
r = c.post(f"/login?next=/ideen/{nid}", data={"user_id": 3})
assert r.headers["Location"].endswith(f"/ideen/{nid}"), r.headers["Location"]
assert "Vorprüfung speichern" in c.get(f"/ideen/{nid}").get_data(as_text=True)
# Bewertungsphase: Reviewer:in sieht, wer bewerten kann
c.post(f"/ideen/{nid}/review", data=dict(decision="freigegeben", comment="ok", **CHK))
page = c.get(f"/ideen/{nid}").get_data(as_text=True)
assert "Bewertung läuft" in page and "Als Lea Fischer" in page and "Als Dr. Miriam" not in page
# Laufender Score ist für Bewerter:innen vor eigener Abgabe verdeckt
login(4); c.post(f"/ideen/{nid}/bewertung", data=dict(kundennutzen=4, machbarkeit=4, wirtschaftlichkeit=4, strategie=4, sicherheit=4, innovationsgrad=4))
login(5)
assert "nach Abgabe Ihrer eigenen Bewertung" in c.get(f"/ideen/{nid}").get_data(as_text=True)
assert "verdeckt" in c.get("/").get_data(as_text=True)
login(6); assert "4.00" in c.get(f"/ideen/{nid}").get_data(as_text=True)
assert c.post("/login?next=//evil.example", data={"user_id": 3}).headers["Location"].endswith("/")

# --- Produktinnovation statt Vorschlagswesen: mindestens ein gültiges Ziel ist Pflicht
login(1)
base = dict(title="Ergonomische Stühle", summary="s", problem="p", solution="l", benefit="b", category="Sonstiges", action="submit")
r = c.post("/ideen/neu", data=base); ok(r); assert "Ziele der Idee" in r.data.decode() and "rot markiert" in r.data.decode()
r = c.post("/ideen/neu", data=dict(base, goals="komfort")); ok(r)                      # ungültiges Ziel
r = c.post("/ideen/neu", data=dict(base, goals=["kosten", "qualitaet", "komfort"])); ok(r, 302); bid = int(r.headers["Location"].rsplit("/", 1)[1])
with m.app.app_context(): assert m.get_db().execute("SELECT goal FROM ideas WHERE id=?", (bid,)).fetchone()[0] == "kosten,qualitaet"   # mehrere Ziele, ungültige verworfen
d = c.get(f"/ideen/{bid}").get_data(as_text=True); assert "Kosteneinsparung</span>" in d and "Qualität &amp; Zuverlässigkeit</span>" in d
# Vorprüfung: ohne Prüfpunkt "Produktbezug" keine Freigabe
login(3)
no_scope = {k: v for k, v in CHK.items() if k != "check_produktbezug"}
c.post(f"/ideen/{bid}/review", data=dict(no_scope, decision="freigegeben", comment="ok"))
with m.app.app_context(): assert m.get_db().execute("SELECT status FROM ideas WHERE id=?", (bid,)).fetchone()[0] == "eingereicht"
# Weiterleitung an das Vorschlagswesen (keine Ablehnung)
ok(c.post(f"/ideen/{bid}/review", data=dict(decision="vorschlagswesen", comment="Arbeitsplatzthema, bitte im Vorschlagswesen.")), 302)
login(1); page = c.get(f"/ideen/{bid}").get_data(as_text=True)
assert "An das betriebliche Vorschlagswesen weitergeleitet" in page and "nicht abgelehnt" in page and "Arbeitsplatzthema" in page
mine = c.get("/?meine=1").get_data(as_text=True)
assert "Ergonomische Stühle" in mine and "Rückmeldung:" in mine and "Digitaler Zwilling" not in mine   # nur eigene Ideen
login(6); k = c.get("/kennzahlen").get_data(as_text=True); assert "An Vorschlagswesen weitergeleitet" in k and "Ideen nach Ziel" in k
assert ";Ziele;" in c.get("/export.csv").get_data(as_text=True).splitlines()[0]

# --- Neue Benutzer:innen: Begrüßung und Hilfe; erfahrene sehen keine Begrüßung
login(7); assert "Willkommen im Ideenportal, Paul" in c.get("/").get_data(as_text=True)
ok(c.get("/so-gehts")); assert "betrieblichen Vorschlagswesen" in c.get("/ideen/neu").get_data(as_text=True)
login(1); assert "Willkommen im Ideenportal" not in c.get("/").get_data(as_text=True)

# --- Überarbeitung: Rückfragen stehen auf der Detailseite und im Bearbeitungsformular
login(1); r = c.post("/ideen/neu", data=dict(base, title="Leichtere Verkleidung", goals="produkt")); uid_ = int(r.headers["Location"].rsplit("/", 1)[1])
login(3); c.post(f"/ideen/{uid_}/review", data=dict(decision="ueberarbeitung", comment="Bitte Masseneinsparung beziffern."))
login(1)
assert "Rückfragen aus der Vorprüfung" in c.get(f"/ideen/{uid_}").get_data(as_text=True)
assert "Bitte Masseneinsparung beziffern." in c.get(f"/ideen/{uid_}/bearbeiten").get_data(as_text=True)

# --- Kampagnen bearbeiten und beenden (nur Innovationsmanagement)
login(1); ok(c.post("/kampagnen/1", data=dict(action="beenden")), 403)
login(6); ok(c.post("/kampagnen/1", data=dict(title="Herstellkosten Oberstufe -25 %", problem="p", sponsor_id="6", deadline="")), 302)
assert "Herstellkosten Oberstufe -25 %" in c.get("/kampagnen").get_data(as_text=True)
ok(c.post("/kampagnen/1", data=dict(action="beenden")), 302)
assert "-25 %" not in c.get("/ideen/neu").get_data(as_text=True)      # beendete Kampagne nicht mehr wählbar

# --- Nach der eigenen Bewertung: Hinweis, dass das Innovationsmanagement entscheidet; Aufgabe ab 1 Bewertung
login(2); r = c.post("/ideen/neu", data=dict(base, title="Leichtere Stufentrennung", goals="produkt")); eid = int(r.headers["Location"].rsplit("/", 1)[1])
login(3); c.post(f"/ideen/{eid}/review", data=dict(CHK, decision="freigegeben", comment="ok"))
login(5); c.post(f"/ideen/{eid}/bewertung", data={k: "4" for k in m.CRITERIA_KEYS})
page = c.get(f"/ideen/{eid}").get_data(as_text=True)
assert "Ihre Bewertung liegt vor" in page and "Als Sabine Wolf (Innovationsmanagement) entscheiden" in page
assert "Als Dr. Karl Neumann" not in page and "Als Lea Fischer (Bewerter:in) bewerten" in page   # wer schon bewertet hat, fehlt
login(6); assert f"Entscheidung treffen (1 Bewertung liegt vor):</b> <a href=\"/ideen/{eid}\"" in c.get("/").get_data(as_text=True)

# --- Entscheidung: Einzelbewertungen direkt im Entscheidungsformular; Innovationsmanagement bewertet nur optional
login(6); page = c.get(f"/ideen/{eid}").get_data(as_text=True)
i = page.index('id="entscheidung"'); j = page.index("</form>", i)
assert "Bewertungen im Überblick" in page[i:j] and "Dr. Karl Neumann" in page[i:j] and "<form" not in page[i + 5:j]   # keine verschachtelten Formulare
assert 'name="decision" value="angenommen"' in page[i:j] and "Entscheidung speichern" in page[i:j]
assert "Selbst mitbewerten (optional)" in page and page.index('id="entscheidung"') < page.index('id="bewertung"')
assert f"Bewertung abgeben:</b> <a href=\"/ideen/{eid}\"" not in c.get("/").get_data(as_text=True)

print("ALLE TESTS OK")
