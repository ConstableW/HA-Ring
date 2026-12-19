# Ring-Fork für Home Assistant 2026.12.2

Die Custom Component **`ring`** in Version **`2026.12.2.7`** basiert auf Home Assistant Core 2026.12.2. Sie ergänzt die Binärsensoren für Klingeln und Bewegung und einen nativen Ring-Alarm-Client mit Alarm-Panel und Sensoren. Unter **Ring → Konfigurieren** lassen sich die gewünschten Entitätsarten auswählen.

Beim nächsten Setup löst Ring die Verweise auf eigene künstliche Gruppen und entfernt diese, sofern keine fremden Verweise, Entitäten oder echten HA-Untergeräte betroffen sind. Bestehende Verbindungen zu echten Hubs bleiben erhalten. Pro vorhandener Geräteklasse legt Ring automatisch einen HA-Untereintrag an. Die Zeilen mit Geräten sind im HA-Frontend aufklappbar. Kamerabewegung, Klingeln und Rücksetzregler bleiben bei der Kamera. Geräte mit echten HA-Untergeräten behalten ihre bisherige Zuordnung, auch wenn sie dadurch außerhalb eines Klassenabschnitts bleiben. HA bietet Umbenennen und Löschen weiterhin an. Löschen kann zugehörige Geräte und Entitäten entfernen.


## Installation über HACS

Voraussetzungen sind HACS und Home Assistant ab **2026.12.2**. Diese Mindestversion entspricht der in `upstream.lock.json` festgelegten Core-Basis. Ältere Versionen wurden nicht geprüft.

1. In HACS oben rechts **⋮ → Benutzerdefinierte Repositories** öffnen.
2. `https://github.com/ConstableW/HA-Ring` eintragen, als Typ **Integration** wählen und auf **Hinzufügen** klicken.
3. In HACS **HA-Ring** öffnen und **Herunterladen** wählen. Ohne GitHub-Releases verwendet HACS den Standardbranch `main`. Falls eine Auswahl erscheint, `main` wählen.
4. Home Assistant vollständig neu starten. Unter **Einstellungen → Geräte & Dienste** den bestehenden Ring-Eintrag weiterverwenden. Nur bei einer Ersteinrichtung **Integration hinzufügen → Ring** wählen.

Der Fork in `custom_components/ring/` ersetzt beim Laden die gesamte Core-Integration mit der Domain `ring`. Den bestehenden Eintrag nicht löschen oder neu einrichten. Eine manuell installierte Kopie im selben Ordner kann beim Download überschrieben werden.

**Updates** folgen ohne Releases den Commits auf `main`. Die Versionsnummer im Manifest kann dabei gleich bleiben. Das angebotene Update in HACS herunterladen und Home Assistant neu starten.

**Zurück zu Core** – In HACS den Download von HA-Ring entfernen und Home Assistant neu starten. Bei manueller Installation den Ordner `ring` vor dem Neustart ganz aus `custom_components/` verschieben. Der Ring-Konfigurationseintrag bleibt bestehen. Funktionen des Forks wie Alarm-Panel und Rücksetzregler entfallen. Automationen mit diesen Entitäten prüfen.

## Gerätenamen und Rücksetzzeit

Unter **Ring → Konfigurieren** erscheint für jede vorhandene Geräteklasse ein optionales Präfix. Das Feld ist anfangs leer. Trennzeichen und Leerzeichen selbst mit eingeben. Aus `kontakt_` und `Küche` wird `kontakt_Küche`. Zum Entfernen das Feld leeren und speichern. Beim erneuten Einrichten nach einer Optionsänderung verwendet Ring immer den ursprünglichen Ring-Namen. Ein in HA selbst vergebener Gerätename hat weiterhin Vorrang.

HA bildet die ID einer neuen Entität aus dem Gerätenamen und gegebenenfalls dem Entitätsnamen, normalisiert die Zeichen und löst Namenskollisionen auf. Bestehende Entitäts-IDs und `unique_id` bleiben beim Ändern oder Entfernen des Präfixes erhalten.

**Bestehende ID manuell ändern** – Unter **Einstellungen → Geräte & Dienste → Entitäten** die Entität öffnen, über das Zahnrad die **Entitäts-ID** bearbeiten und speichern. Die Domain vor dem Punkt beibehalten. Vorher die alte ID notieren. Verweise in Automationen, Skripten, Szenen, Dashboards, YAML, Templates und externen Diensten wie Node-RED prüfen, verbliebene alte IDs ersetzen und die betroffenen Abläufe testen. Fest eingetragene Verweise können sonst ins Leere laufen.

Für Klingeln und Bewegung zeigt der Regler denselben Wert an, den der nächste neue Alert nutzt. Ein gespeicherter Gerätewert hat Vorrang vor der globalen Rücksetzzeit. Ohne beide Werte gelten 180 Sekunden.

**Prüfliste für die Oberfläche**

1. Klassenfelder und Domänen prüfen. Präfix setzen, ändern und leeren. Nach jedem Speichern auf unveränderte Bestands-IDs, eigene Gerätenamen und doppelte Einträge achten.
2. Bei einer neu hinzukommenden Entität die normalisierte ID prüfen. Kamerabewegung und Rücksetzregler gehören zur Kameraklasse.
3. Globalen Wert ändern und bei einem Gerät ohne Einzelwert Anzeige und Zeit bis zum Rücksetzen vergleichen. Für ein Gerät mit Einzelwert prüfen, dass dieser weiter gilt.

## Quellen und Entfernung

| Gegenstand | Unveränderliche Quelle |
| --- | --- |
| Core-Basis, Tag 2026.12.2 | [`9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd`, Ring-Verzeichnis](https://github.com/home-assistant/core/tree/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/homeassistant/components/ring) |
| Historischer Binary-Sensor | [Direkter Parent `681d2cd35bca21850fa240de4ec084aeff090116`, `binary_sensor.py`](https://github.com/home-assistant/core/blob/681d2cd35bca21850fa240de4ec084aeff090116/homeassistant/components/ring/binary_sensor.py) |
| Historischer Registry-Filter | [`entity.py` im selben Parent](https://github.com/home-assistant/core/blob/681d2cd35bca21850fa240de4ec084aeff090116/homeassistant/components/ring/entity.py) |
| Entfernung | [Commit `01b8fb7fe9e956873e9f18e3b4ef11e2a7a46997`](https://github.com/home-assistant/core/commit/01b8fb7fe9e956873e9f18e3b4ef11e2a7a46997), [PR #187596](https://github.com/home-assistant/core/pull/187596) |
| Parent-Beziehung | [Git-Commit-Metadaten der Entfernung](https://api.github.com/repos/home-assistant/core/git/commits/01b8fb7fe9e956873e9f18e3b4ef11e2a7a46997) |
| Bibliothek damals / heute | [Manifest im Parent](https://github.com/home-assistant/core/blob/681d2cd35bca21850fa240de4ec084aeff090116/homeassistant/components/ring/manifest.json), [Manifest 2026.12.2](https://github.com/home-assistant/core/blob/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/homeassistant/components/ring/manifest.json): beide `ring-doorbell==0.9.14` |
| Python-Voraussetzung | [Core `pyproject.toml`](https://github.com/home-assistant/core/blob/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/pyproject.toml): Python ≥3.14.2 |

PR #187596 entfernte die bereits für 2025.4 zur Entfernung vorgesehenen Binary-Sensoren samt Registrierung, Ding-Übersetzung und Tests. Die PR-Begründung ging davon aus, dass keine solchen Entitäten mehr übrig seien. Der Fork stellt diese Funktion für die tatsächlich noch vorhandenen Registry-Einträge wieder her. Eine Änderung der Ring-Bibliotheksversion ist dafür nicht nötig.

`upstream.lock.json` enthält Commit und Git-Blob-Hashes aller 18 Upstream-Dateien, der zur Übersetzung benötigten Quellen sowie der historischen Quelldateien. Upstream-Code stammt von den Home Assistant Authors; Apache-2.0-Lizenz siehe `LICENSE.md`.

## Wiederhergestelltes Verhalten

- Ein Push aktualisiert den vorhandenen Coordinator-Alert-Index. Der Sensor liest ausschließlich den Schlüssel **`(device.device_api_id, kind)`**.
- Nur ein neuer Alert mit geändertem Paar aus ID und Zeitstempel startet die Rücksetzzeit neu. Der Sensor verwendet den Gerätewert aus `device_reset_seconds` oder die globale Rücksetzzeit. `RingResetNumber` in `number.py` bleibt pro Gerät verfügbar.
- Das Setup legt auch fehlende Binärsensoren an. Die Auswahl der Plattformen erfolgt unter Ring → Konfigurieren.


## Abgegrenzter Patch und Übersetzung

`patches/restore-binary-sensors.patch` umfasst die 22 in `scripts/check.py` aufgeführten Dateien. 15 Basisdateien sind geändert, darunter `entity.py` und `number.py`. Sieben Dateien kommen hinzu, darunter `subentries.py` für die Klassen und `groups.py` für die Bereinigung.

Zusätzlich wird **`translations/en.json`** aus den vollständigen aktuellen Strings erzeugt. Core-Git enthält diese Runtime-Dateien nicht. Das Update-Skript löst die Verweise auf gemeinsame, Ring-, Event-, Licht- und Sirenen-Texte am selben Core-Commit auf. Damit bleiben auch Anmeldeformulare und die übrigen Namen verfügbar. Weitere Sprachen verwenden den englischen Fallback; es wird kein vollständiges deutsches Übersetzungspaket mitgeliefert. [HA-Übersetzungsloader und Fallback](https://github.com/home-assistant/core/blob/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/homeassistant/helpers/translation.py).

## Prüfen und Updates vorbereiten

**Statische Prüfung (offline, ohne HA-Pakete, beliebiges Python ≥3.10)**, aus dem Projektroot (Ordner über `ring-fork/`) unter Windows:

```text
python -B ring-fork\scripts\static_check.py
```

Die statische Prüfung kontrolliert Lieferumfang, Syntax, Manifest, Plattformen und Übersetzungen. Sie vergleicht die drei unveränderten Dateien direkt mit den Git-Blob-Hashes in `upstream.lock.json`, rekonstruiert die übrigen Basisdateien aus dem Patch und prüft die neuen Dateien vollständig.

**Verhaltenstests und Updates** brauchen Python ≥3.14.2 (separat bereitgestellt, z. B. `<pfad-zu-python3.14>\python.exe`; keine globale Installation vorausgesetzt) und Git; Befehle im Verzeichnis `ring-fork/`:

```text
<python3.14> -B scripts/check.py
<python3.14> -B scripts/update.py
<python3.14> -B scripts/update.py --ref latest
```

Temporäre Daten entstehen nie im Fork: `check.py` und die Tests nutzen eigene Ordner im System-Temp, die bei Erfolg und Fehler entfernt werden. `update.py` legt seine Reports ohne `--output` in einem neuen Ordner im System-Temp ab (Pfad wird ausgegeben) und lehnt jedes Ziel innerhalb des Projektordners (der Ordner, der `ring-fork/` enthält, z. B. `--output ../pruefausgabe`) vor dem Anlegen ab; liegt das System-Temp selbst im Projektordner, `--output` außerhalb angeben oder TEMP/TMP umsetzen; jedes Ausgabeverzeichnis muss neu sein. Diese Reports bleiben bewusst zur Durchsicht liegen. Der erste Update-Befehl reproduziert den gepinnten Stand und prüft ihn bytegenau gegen den gelieferten Fork. `latest` löst die neueste stabile Core-Veröffentlichung auf einen Commit auf; alternativ akzeptiert `--ref` einen Tag, Branch oder Commit. Heruntergeladen wird nur das Ring-Verzeichnis mit benötigten Übersetzungsquellen, kein Core-Klon.

Ergebnisse unter dem Ausgabeordner:

- `report.json`: Status, tatsächlich geprüfter Ref/Commit und Quell-Hashes.
- `patch-check.txt`: Ergebnis von `git apply --check` einschließlich Konfliktdiagnose.
- `checks.txt`: Syntax-/Manifest-Prüfung, gezielte Tests und Hinweis zum echten Import.
- `candidate.diff`: Änderungen des Kandidaten gegenüber dem gelieferten Fork.
- `upstream/custom_components/ring/` und `candidate/custom_components/ring/`: Vergleichsbasis und gebauter Kandidat. Dessen eigenes temporäres Git dient nur der isolierten Patch-Anwendung.

Das Skript verändert weder den gelieferten Fork noch die Lockdatei oder eine HA-Installation. Quell-Hashfehler, Patch-Konflikte, zusätzliche Änderungen außerhalb des erlaubten Umfangs, geänderte Ring-Abhängigkeiten oder fehlgeschlagene Checks beenden den Lauf mit Fehlerstatus. Auch ein Fehlerlauf speichert einen Report. Für eine Offline-Reproduktion kann `--source-dir <quellordner>` verwendet werden; erwartet wird die in der Lockdatei gehashte `homeassistant/...`-Verzeichnisstruktur, ohne `--ref`.

Nach einem geprüften Update können der Kandidat übernommen, die Custom-Version erhöht und Tag/Commit/Datei-/Übersetzungs-Hashes in `upstream.lock.json` aus dem Report aktualisiert werden. Anschließend den Patch gegen die zugehörige neue Basis regenerieren und die neue Pin-Reproduktion prüfen:

```text
<python3.14> -B scripts/make_patch.py --upstream <update-ausgabe>/upstream/custom_components/ring
<python3.14> -B scripts/update.py
```

Die Übernahme neuer Upstream-Stände bleibt eine bewusste Änderung. Bei Konflikten den Patch anpassen und die Verhaltenstests beibehalten.

## Regelmäßiger Lauf

`.github/workflows/upstream-ring.yml` ist für ein später separat freizugebendes **eigenes Ring-Fork-Repository** vorbereitet. Dort laufen montags um **07:23 UTC** sowie bei manuellem Dispatch die Prüfung des gelieferten Stands, die Pin-Reproduktion und ein Update gegen `latest` beziehungsweise den gewählten Ref. Der Workflow ist im Projektunterordner allein noch nicht aktiv; dafür müsste der Owner später die Veröffentlichung auf dem Default-Branch und GitHub Actions freigeben.

Der Workflow verwendet nur `contents: read`, erzeugt keine Commits, Pushes, Issues oder PRs und persistiert keine Git-Zugangsdaten. Fehler erscheinen als fehlgeschlagener Workflow; Reports, Konfliktausgabe, Diff und verfügbarer Kandidat werden auch dann für 30 Tage als Artifact aufbewahrt. Alle verwendeten Actions sind auf Commit-SHAs gepinnt.

## Nachgewiesene Prüfungen und Grenzen

Die Offline-Tests für Alarm und Binärsensoren wurden erfolgreich ausgeführt. Präfixanzeige, HA-ID-Vergabe und Timer erfordern zusätzlich eine Prüfung in einer laufenden HA-Instanz.

Historischer Stand 18.12.2026, Core-Commit wie oben, Python **3.14.2**:

- **15 gezielte Tests grün**: zwölf Push-/Timer-/Registry-/Event-Verträge mit echten Fork-Modulen und gefakten HA-/Ring-Grenzen; drei negative Update-Prüfungen für manipulierte Quellen, Patch-Konflikte samt Report und unveränderte Auslieferungsdateien.
- Syntax, JSON, Manifest, Plattformregistrierung und vollständig aufgelöste englische Runtime-Texte geprüft; keine Bytecode-Dateien im Paket erzeugt.
- Ruff 0.17.8: Fehler-/Importprüfung für neue Skripte, Tests und Binary-Sensor mit HA-Importsortierung grün; neue Skripte und Tests formatiert. Workflow-YAML sowie Trigger und reine Leserechte lokal geparst und geprüft.
- Git-Blob-Hashes aller 18 Basisdateien und vier Übersetzungsquellen verifiziert; Patch auf frischer Basis angewendet und gegen den Fork verglichen. 15 nicht gepatchte Basisdateien sind bytegleich.
- Offline-Pin-Reproduktion und öffentlicher Online-Update-Lauf mit `--ref latest` erfolgreich. Zum Prüfzeitpunkt löste `latest` auf **2026.12.2** auf; Kandidaten-Diff leer. Damit wurde keine Kompatibilität mit einer späteren Core-Version nachgewiesen.
- Echter HA-Import **nicht geprüft**, weil keine HA-/Ring-Abhängigkeiten installiert sind. `check.py` meldet das ausdrücklich; in einer passenden vorhandenen HA-Umgebung erzwingt `--require-ha-import` echte Imports aller Integrationsmodule. Die isolierten Tests ersetzen keine laufende HA-Instanz oder echten Ring-Push.
- GitHub-gehostete Ausführung/Artifact-Upload und Installation auf dem Gerät wurden nicht ausgeführt. Eine volle HA-Testsuite war nicht Teil dieser gezielten Prüfung.

Drei absichtliche Mutationen in temporären Kopien (Timer ab Alert-Zeitstempel, fehlender Timerabbruch, Lookup mit falscher Geräte-ID) ließen jeweils den passenden Regressionstest fehlschlagen. Der ausgelieferte Code wurde dafür nicht verändert.
