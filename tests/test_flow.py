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
r = c.post("/ideen/neu", data=dict(title="Test", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit")); ok(r, 302)
nid = int(r.headers["Location"].rsplit("/",1)[1])
ok(c.post(f"/ideen/{nid}/review", data=dict(decision="freigegeben", comment="x")), 403)  # Einreicher darf nicht reviewen
login(3); ok(c.post(f"/ideen/{nid}/review", data=dict(decision="ueberarbeitung", comment="mehr Zahlen")), 302)
login(1); ok(c.get(f"/ideen/{nid}/bearbeiten"))
ok(c.post(f"/ideen/{nid}/bearbeiten", data=dict(title="Test 2", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit")), 302)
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
                 "Sabine Wolf"}, names
# Zurueckziehen: Idee 2 gehoert Jonas (2), Status eingereicht
login(1); ok(c.post("/ideen/2/zurueckziehen"), 403)          # fremde Idee
login(2); ok(c.post("/ideen/2/zurueckziehen"), 302)
ok(c.get("/ideen/2/bearbeiten"))
ok(c.post("/ideen/2/bearbeiten", data=dict(title="Zwilling v2", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit")), 302)
ok(c.post("/ideen/2/zurueckziehen"), 302)                    # nochmal ok, da wieder eingereicht
ok(c.post("/ideen/2/bearbeiten", data=dict(title="Zwilling v3", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit")), 302)
login(3); ok(c.post("/ideen/2/review", data=dict(CHK, decision="freigegeben", comment="ok")), 302)
login(2); ok(c.post("/ideen/2/zurueckziehen"), 403)          # nach Review nicht mehr
ok(c.get("/ideen/2/bearbeiten"), 403)
# Admin bearbeitet Idee 1 (in Bewertung) – Status bleibt
login(6); r = c.get("/ideen/1"); assert "Bearbeiten (Innovationsmanagement)" in r.data.decode()
r = c.get("/ideen/1/bearbeiten"); ok(r); assert "Zur Prüfung einreichen" not in r.data.decode()
ok(c.post("/ideen/1/bearbeiten", data=dict(title="Korrigiert", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit")), 302)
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
r = c.post("/ideen/neu", data=dict(title="Geheim", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit", visibility="eingeschraenkt"))
ok(r); assert "mindestens einen Benutzerkreis" in r.data.decode()
# nur fuer Karl (5) sichtbar
r = c.post("/ideen/neu", data=dict(title="Geheim", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit", visibility="eingeschraenkt", user_ids="5")); ok(r, 302)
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
login(2); ok(c.post("/ideen/neu", data=dict(title="TeamIdee", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit", visibility="eingeschraenkt", circle_ids="3")), 302)
login(3); assert "TeamIdee" in c.get("/").data.decode()
login(4); assert "TeamIdee" not in c.get("/").data.decode()

# --- Review ohne Checkliste wird nicht freigegeben
login(1); r = c.post("/ideen/neu", data=dict(title="Kryotank Sensorik", summary="s", problem="p", solution="l", benefit="b", category="Antrieb", action="submit")); kid = int(r.headers["Location"].rsplit("/",1)[1])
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
    assert per["sicherheit"] is None and abs(total - (5*.25+4*.2+3*.2+4*.15)/.8) < 0.01, (total, per)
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
print("ALLE TESTS OK")
