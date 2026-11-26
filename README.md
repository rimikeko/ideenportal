# Ideenportal Produktinnovation – Prototyp

Python/Flask-Webanwendung zum Einreichen, Vorprüfen, Bewerten und Umsetzen von Ideen zur **Produktinnovation**.
Den Vergleich mit marktüblichen Werkzeugen und der Praxis großer Unternehmen enthält [VERGLEICH.md](VERGLEICH.md).

## Wofür das Portal gedacht ist
Das Portal ist für **Produktinnovation**, nicht für das betriebliche Vorschlagswesen. Jede Idee muss ein produktbezogenes
**Hauptziel** haben:

- Produktverbesserung (mehr Leistung, Funktion oder Nutzen für Kunden)
- neues Produkt oder neue Leistung
- Kosteneinsparung (Herstell-, Betriebs- oder Lebenszykluskosten des Produkts)
- höhere Qualität oder Zuverlässigkeit
- kürzere Durchlauf-, Liefer- oder Wiederaufbereitungszeit
- mehr Sicherheit, einfachere Zulassung oder bessere Nachhaltigkeit

Vorschläge ohne Produktbezug, etwa zu Arbeitsplatz, Organisation oder Gebäuden, gehören ins betriebliche
Vorschlagswesen. Das wird an drei Stellen geprüft:

1. **Beim Einreichen**: Das Formular erklärt die Abgrenzung. Das Hauptziel ist ein Pflichtfeld, und zur Auswahl stehen nur produktbezogene Ziele.
2. **In der Vorprüfung**: Der Prüfpunkt „Produktbezug“ ist Voraussetzung für die Freigabe.
3. **Weiterleitung statt Ablehnung**: Ideen ohne Produktbezug leitet die Vorprüfung an das Vorschlagswesen weiter (Status „An Vorschlagswesen weitergeleitet“). Sie gelten damit nicht als abgelehnt und zählen nicht in die Annahmequote. Die Kennzahlen zeigen ihren Anteil. Steigt er, muss der Zweck des Portals besser erklärt werden.

Im Prototyp ist die Weiterleitung nur ein Status. Die Übergabe an das System des Vorschlagswesens fehlt noch.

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
.venv/bin/python app.py                 # Entwicklung mit automatischem Neuladen, Port 5050
.venv/bin/python app.py --standalone    # wie die .exe: Produktionsserver, Browser öffnet sich
.venv/bin/python tests/test_flow.py     # Ende-zu-Ende-Test
```
Beim ersten Start wird die SQLite-Datenbank `ideen.db` mit Demo-Benutzer:innen, einer Kampagne, Benutzerkreisen und
Beispielideen angelegt. Paul Becker ist dabei bewusst „neu“ und hat noch nichts eingereicht. Mit ihm lässt sich der
erste Besuch ausprobieren. Zum Zurücksetzen löscht man `ideen.db`.

## Ablauf
1. **Entwurf**: Die Einreicher:in beschreibt die Idee mit Hauptziel, Problem, Lösung, Nutzen und Risiken, dazu Kategorie, Reifegrad (TRL), Aufwand und Zeithorizont. Die Idee kann einer Kampagne zugeordnet werden. Beim Tippen erscheinen ähnliche Ideen als Dublettenhinweis.
2. **Vorprüfung**: Klärt nur, ob die Idee **bewertungsreif** ist, nicht ob sie gut ist. Eine Vorprüfer:in hakt die formale Checkliste ab: Produktbezug, Vollständigkeit, keine Dublette, kein Sicherheits-K.-o., Exportkontrolle. Danach gibt sie frei, fordert eine Überarbeitung an, leitet an das Vorschlagswesen weiter oder lehnt aus formalen Gründen ab. Mögliche Erfindungen werden für die Patentabteilung markiert. Bis zur Vorprüfung kann die Einreicher:in die Idee zurückziehen.
3. **Bewertung**: Beurteilt, **wie gut** die Idee ist. Mehrere Bewerter:innen geben unabhängig voneinander je Kriterium 1 bis 5 Punkte oder „k. A.“. Daraus entsteht ein gewichteter Gesamtwert. Es gibt Hinweise auf Uneinigkeit und einen K.-o.-Hinweis bei Sicherheit.
4. **Entscheidung**: Das Innovationsmanagement nimmt an, stellt zurück oder lehnt ab, jeweils mit Begründung.
5. **Umsetzung**: Für die Umsetzung wird eine verantwortliche Person festgelegt. Sie dokumentiert am Ende das Ergebnis und markiert die Idee als umgesetzt.

**Warum Vorprüfung und Bewertung getrennt sind:** Bei 5.000 Mitarbeitenden ist ein Teil der Einreichungen unvollständig,
doppelt, ohne Produktbezug oder scheitert an Sicherheit oder Exportkontrolle. Die Vorprüfung sortiert solche Ideen mit
wenigen Minuten Aufwand aus. Die aufwendige Bewertung durch mehrere Fachleute bekommen dann nur bewertungsreife Ideen.
So arbeiten auch die gängigen Werkzeuge für Ideenmanagement (erste Prüfstufe vor dem Fachgremium).

## Bewertungskriterien
Kriterien und Gewichte stehen in `app.py` in der Liste `CRITERIA`:

| Kriterium | Gewicht | Leitfrage |
|---|---|---|
| Wirkung auf das Hauptziel | 30 % | Wie stark verbessert die Idee das Produkt beim angegebenen Hauptziel? Wie viele Produkte oder Kunden profitieren? |
| Wirtschaftlichkeit | 20 % | Stehen Entwicklungs- und Einführungsaufwand in gutem Verhältnis zum erwarteten Nutzen? |
| Technische Machbarkeit | 20 % | Ist die Idee mit vertretbarem Entwicklungsrisiko realisierbar? |
| Strategische Passung | 10 % | Passt die Idee zur Produkt- und Technologieplanung und zum künftigen Kundenbedarf? |
| Sicherheit & Zulassung | 10 % | Sind Sicherheit, Qualifikation und Zulassung beherrschbar? (1 = K.-o.) |
| Neuheit & Schutzrechte | 10 % | Ist die Lösung neu für uns oder den Markt, entsteht ein Vorsprung, z. B. ein Patent? |

Die Begründung für diese Kriterien steht in [VERGLEICH.md](VERGLEICH.md), Abschnitt 3.

## Weitere Funktionen
- **Für neue Benutzer:innen**: Begrüßung mit Kurzanleitung beim ersten Besuch, Seite „So funktioniert's“, Tipps im Formular, Rollenerklärung bei der Anmeldung, fehlende Pflichtfelder werden markiert
- **Für erfahrene Benutzer:innen**: „Meine Ideen“ mit Status und letzter Rückmeldung, „Meine Aufgaben“, Link zur nächsten Aufgabe nach dem Prüfen oder Bewerten, Filter wirken sofort
- **Rückmeldungen gut sichtbar**: Rückfragen der Vorprüfung und Begründungen stehen oben auf der Idee und beim Überarbeiten direkt im Formular
- **Kampagnen**: zeitlich begrenzte Aufrufe mit Problemstellung, Auftraggeber:in und Bewertungsschwerpunkt. Das Innovationsmanagement kann sie bearbeiten und vorzeitig beenden.
- **Sichtbarkeit**: Ideen nur für festgelegte Benutzerkreise oder einzelne Personen. Einreicher:in und Innovationsmanagement sehen sie immer. Für alle anderen existiert die Idee nicht (Antwort 404).
- **Diskussion und Unterstützung**: Kommentare und „Unterstützen“. Die Unterstützung fließt nicht in die Bewertung der Fachleute ein.
- **Bearbeitungsfristen**: Vorprüfung 14 Tage, Bewertung 21 Tage, Start der Umsetzung 30 Tage, mit Überfällig-Markierung
- **Kennzahlen** (Innovationsmanagement): Bearbeitungsstand, Beteiligung, Durchlaufzeit, Annahmequote, Kategorien, Hauptziele, Weiterleitungen an das Vorschlagswesen, überfällige Ideen
- **Verlauf** jeder Idee als lückenloses Protokoll und **CSV-Export**

## Regeln
- Niemand prüft oder bewertet die eigene Idee.
- Gesamtwert und Einzelbewertungen sind für Bewerter:innen erst nach Abgabe der eigenen Bewertung sichtbar. Das verhindert Ankereffekte.
- Das Innovationsmanagement kann jede eingereichte Idee korrigieren, ohne dass sich ihr Status ändert.

## Bewusst nicht im Prototyp
Siehe Abschnitt 4 in [VERGLEICH.md](VERGLEICH.md): Abstimmung mit dem Betriebsrat, Anerkennung und Prämien,
Exportkontrolle mit Zugriffssperre, Single Sign-on, Benachrichtigungen, Übergabe an das Vorschlagswesen, semantische
Dublettenerkennung und konfigurierbare Kriterien je Kampagne. Technisch fehlen außerdem CSRF-Schutz, PostgreSQL statt
SQLite und der Betrieb auf einem zentralen Server.
