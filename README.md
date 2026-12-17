# Momentum-Depot – täglicher Betrieb ohne Kosten

Läuft komplett auf GitHub Actions (kostenlos): Mo–Fr um 22:30 UTC (23:30 MEZ, nach US-Börsenschluss)
lädt `engine.py` die Kurse, prüft die Stopps auf Schlusskursbasis, plant die Orders für die nächste Eröffnung,
speichert den Stand in `state.json`/`live.json` und `report.py` schickt die Tagesmail.

Kosten: 0 €. Ein Lauf dauert ca. 2–3 Minuten, also rund 60 Minuten im Monat. Private Repos haben 2.000 Freiminuten
im Monat, öffentliche unbegrenzt. Es wird kein KI-Modell aufgerufen, also fallen auch keine Token an.

## Einrichtung (einmalig, ca. 10 Minuten)

1. **Repository anlegen** auf github.com, **privat** (dein Depot ist dann nicht öffentlich), und alle Dateien
   aus diesem Ordner hochladen, inklusive `.github/workflows/daily.yml`.
2. **Mailversand einrichten** – zwei Wege, beide kostenlos:
   - **A) Ohne Passwort (einfachster Weg):** nichts weiter tun. Der Bericht wird täglich als Kommentar im Issue
     „Depot-Bericht" gepostet, und GitHub schickt dir dazu eine E-Mail an deine GitHub-Adresse.
     Unter github.com → Settings → Notifications muss „Email" für „Participating, @mentions" aktiv sein.
   - **B) Eigene Mail mit vollem HTML-Bericht:** ein Mailkonto mit SMTP (z. B. Gmail mit App-Passwort, GMX, web.de).
     Unter Repo → Settings → Secrets and variables → Actions → *New repository secret* anlegen:

     | Secret | Beispiel |
     |---|---|
     | `MAIL_SERVER` | `smtp.gmail.com` |
     | `MAIL_PORT` | `465` (SSL) oder `587` (STARTTLS) |
     | `MAIL_USERNAME` | dein Absender-Konto |
     | `MAIL_PASSWORD` | App-Passwort (bei Gmail: Google-Konto → Sicherheit → App-Passwörter) |
     | `MAIL_TO` | Empfängeradresse |

     Sobald `MAIL_PASSWORD` gesetzt ist, entfällt der Issue-Kommentar automatisch.
3. **Test:** Repo → Actions → „Depot täglich" → *Run workflow*. Nach 2–3 Minuten kommt die erste Mail.

Schlägt ein Lauf fehl (z. B. weil Yahoo keine Kurse liefert), bricht die Engine ab, ohne etwas am Depot zu ändern,
und GitHub schickt automatisch eine Fehler-Mail („Run failed").

## Website (optional)

`index.html` zeigt das Depot (Live/Simulation). Kostenlos über GitHub Pages geht das nur bei einem **öffentlichen**
Repo (bei privaten Repos braucht Pages ein kostenpflichtiges Konto). Wenn gewünscht: Settings → Pages → Source
„GitHub Actions", dann unter Settings → Secrets and variables → Actions → *Variables* `PAGES` = `true` und
`PAGE_URL` = Adresse der Seite anlegen. Die Mail enthält dann einen Link dorthin.

## Was die Mail enthält

- Betreff: „▶ … Order(s) zur Eröffnung" wenn etwas zu tun ist, sonst „keine Aktion"
- Orders für die nächste US-Eröffnung (15:30 MEZ) mit Stückzahl und Grund
- Heute ausgeführte Käufe/Verkäufe, alle Positionen mit Stopp und Abstand, Cash, Gold-Topf, Marktfilter, VIX

An Feiertagen ohne neuen Handelstag wird keine Mail verschickt.

## Echte Ausführungskurse eintragen (optional)

Die Engine rechnet mit dem Eröffnungskurs. Weicht dein tatsächlicher Kaufkurs ab:
`python engine.py fill TICKER KURS [STÜCK]` lokal ausführen und `state.json` committen
(oder die Datei direkt auf github.com bearbeiten).
