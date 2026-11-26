# Ideenportal Produktinnovation – Prototyp

Python/Flask-Webanwendung zum Einreichen, Reviewen, Bewerten und Umsetzen von Produktideen.
Den Vergleich mit marktüblichen Tools und der Praxis großer Unternehmen enthält [VERGLEICH.md](VERGLEICH.md).

## Windows: fertige .exe
Unter **Releases** `Ideenportal.exe` herunterladen, am besten in einen eigenen Ordner legen und per Doppelklick starten.
Danach öffnet sich der Browser automatisch. Zum Beenden schließt man das Konsolenfenster.
Die Daten (`ideen.db`) liegen neben der .exe. Beim ersten Start warnt Windows SmartScreen, weil die Datei nicht signiert ist.
Dann auf „Weitere Informationen“ und „Trotzdem ausführen“ klicken.

**Neues Release bauen:** einen Versions-Tag pushen, dann baut GitHub Actions die .exe, testet sie und veröffentlicht sie.
```bash
git tag v0.2.0 && git push origin v0.2.0
```

## Starten (Entwicklung)
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py                 # Entwicklung mit Auto-Reload -> http://127.0.0.1:5050
.venv/bin/python app.py --standalone    # wie die .exe: Produktionsserver, Browser öffnet sich
.venv/bin/python tests/test_flow.py     # End-to-End-Test
```
Beim ersten Start wird die SQLite-Datenbank `ideen.db` mit Demo-Benutzern, einer Kampagne, Benutzerkreisen und Beispielideen angelegt.
Zum Zurücksetzen und nach Schemaänderungen löscht man `ideen.db`. Der Prototyp hat keine Migrationen.

## Ablauf
1. **Entwurf**: Einreicher:in beschreibt die Idee mit Problem, Lösung, Nutzen, Risiken, Kategorie, TRL, Aufwand und Horizont. Die Idee kann einer Kampagne zugeordnet werden. Beim Tippen erscheinen ähnliche Ideen (Dublettenhinweis).
2. **Review**: Für eine Freigabe sind alle Prüfpunkte der K.-o.-Checkliste nötig (Vollständigkeit, Dublette, Sicherheit, Exportkontrolle). Mögliche Erfindungen werden für die Patentabteilung markiert. Alternativ fordert das Review eine Überarbeitung an oder lehnt ab. Bis zum Review kann der Einreicher oder die Einreicherin die Idee zurückziehen.
3. **Bewertung**: Mehrere Bewerter:innen geben je Kriterium 1 bis 5 Punkte oder „k. A.“. Daraus entsteht ein gewichteter Score. Es gibt Hinweise auf Uneinigkeit und einen K.-o.-Hinweis bei Sicherheit.
4. **Entscheidung**: Das Innovationsmanagement nimmt an, stellt zurück oder lehnt ab, jeweils mit Begründung.
5. **Umsetzung**: Für die Umsetzung wird eine verantwortliche Person festgelegt. Sie dokumentiert am Ende das Ergebnis und markiert die Idee als umgesetzt.

Kriterien und Gewichte (in `app.py`, Liste `CRITERIA`):

| Kriterium | Gewicht |
|---|---|
| Kunden-/Marktnutzen | 25 % |
| Technische Machbarkeit | 20 % |
| Wirtschaftlichkeit | 20 % |
| Strategischer Fit | 15 % |
| Sicherheit & Zulassung | 10 % |
| Innovationsgrad | 10 % |

## Weitere Funktionen
- **Kampagnen**: zeitlich begrenzte Aufrufe mit Problemstellung, Sponsor:in und Bewertungsschwerpunkt
- **Sichtbarkeit**: Ideen nur für definierte Benutzerkreise und/oder einzelne Personen. Einreicher:in und Innovationsmanagement sehen sie immer. Für alle anderen existiert die Idee nicht (Antwort 404).
- **Diskussion und Unterstützung**: Kommentare und „Unterstützen“. Die Unterstützung wird getrennt vom Experten-Score angezeigt.
- **Bearbeitungsfristen**: Review 14 Tage, Bewertung 21 Tage, Start der Umsetzung 30 Tage, mit Überfällig-Markierung
- **Kennzahlen** (Innovationsmanagement): Ideen nach Bearbeitungsstand, Beteiligung, Durchlaufzeit, Annahmequote, Kategorien, überfällige Ideen
- **Verlauf** jeder Idee als Audit-Trail und **CSV-Export**

## Regeln
- Niemand reviewt oder bewertet die eigene Idee.
- Einzelbewertungen sind erst nach Abgabe der eigenen Bewertung sichtbar. Das verhindert Ankereffekte.
- Das Innovationsmanagement kann jede eingereichte Idee korrigieren, ohne dass sich ihr Status ändert.

## Bewusst nicht im Prototyp
Siehe Abschnitt 4 in [VERGLEICH.md](VERGLEICH.md): Mitbestimmung und Prämienregeln, Exportkontrolle mit Zugriffssperre, SSO, Benachrichtigungen, semantische Dublettenerkennung, konfigurierbare Kriterien je Kampagne. Technisch fehlen außerdem CSRF-Schutz, Postgres statt SQLite und ein Deployment mit gunicorn hinter einem Reverse Proxy.
