// de.js — the builder's fixed labels in German, for its owner.
// An overlay, not a rewrite of the pages: it swaps text nodes and the placeholder/title/aria-label attributes whose WHOLE text is one of the
// labels below (exact match, case-insensitive; an all-capitals label stays in capitals). Anything else — names, numbers, the agents'
// words, the owner's own text — is never touched. serve.py adds this script to every page it serves (VIBE_LANG=de).
(() => {
  'use strict';
  const D = {
    'Time estimate': 'Zeit schätzen', 'Approval queue': 'Freigaben', 'Read the brief': 'Liest die Anforderungen', 'Look at a reference': 'Sieht sich eine Vorlage an', 'Read a web page': 'Liest eine Webseite', 'Read a supplier guide': 'Liest beim Hersteller nach', 'Find shops': 'Sucht Läden', 'Read a product document': 'Liest ein Datenblatt', 'Set the destination': 'Legt das Ziel fest', 'Read the playbook': 'Liest die Werkstattregeln', 'Web search': 'Sucht im Netz', 'Concepts': 'Konzepte', 'Read the CAD model': 'Sieht sich das Modell an', 'Read a component': 'Sieht sich ein Teil an', 'CAD change': 'Ändert das Modell', 'Design step': 'Konstruiert', 'Check': 'Prüft', 'Calculation': 'Rechnet', 'Assembly and BOM review': 'Prüft Zusammenbau und Stückliste', 'Stress study': 'Prüft die Belastung', 'Inspect an export': 'Prüft eine Datei', 'Plan print beds': 'Plant das Druckbett', 'Definition of done': 'Prüft, ob alles fertig ist', 'Design from the brief': 'Entwerfen', 'or describe a change and attach photos.': 'oder schreib, was anders werden soll',
    'Projects': 'Projekte', 'New project': 'Neues Projekt', 'Workshop settings': 'Werkstatt-Einstellungen', 'Workshop': 'Fertigung',
    'Settings': 'Einstellungen', 'What are you building?': 'Was baust du?', 'References': 'Referenzen', 'Project description': 'Projektbeschreibung',
    'Open project': 'Projekt öffnen', 'Measurements': 'Maße', 'All measurements': 'Alle Maße', 'Devices': 'Verbunden',
    'Connect this phone': 'Dieses Handy verbinden', 'Cancel': 'Abbrechen', 'Brief': 'Anforderungen', 'Save brief': 'Anforderungen sichern',
    'Add photos or videos': 'Fotos oder Videos hinzufügen', 'Choose from your library': 'Aus der Mediathek wählen',
    'Drop files here or choose files': 'Dateien hier ablegen oder auswählen', 'Choose files, or drop them here': 'Dateien auswählen oder hier ablegen',
    'Or type this code:': 'Oder diesen Code eintippen:', 'Design': 'Konstruktion', 'Components': 'Bauteile', 'Inspector': 'Eigenschaften',
    'Add component': 'Bauteil hinzufügen', 'Timeline': 'Zeitleiste', 'Close timeline': 'Zeitleiste schließen', 'Activity': 'Aktivität',
    'Find a part': 'Teil suchen', 'Analysis': 'Analyse', 'Manufacturing': 'Fertigung',
    'Assembly': 'Montage', 'Needs you': 'Braucht dich', 'Running': 'Läuft', 'Done': 'Erledigt', 'History': 'Verlauf', 'Close': 'Schließen',
    'Retry': 'Nochmal', 'Try again': 'Nochmal versuchen', 'Remove': 'Entfernen', 'Edit': 'Bearbeiten', 'Open': 'Öffnen', 'Resume': 'Weiter',
    'Stop': 'Stopp', 'Send': 'Senden', 'Save': 'Sichern', 'Delete': 'Löschen', 'Archive': 'Archivieren', 'Restore': 'Zurückholen',
    'Rename': 'Umbenennen', 'Download': 'Herunterladen', 'Tools': 'Werkzeuge', 'Status': 'Stand', 'Source': 'Quelle', 'Ready': 'Bereit',
    'Progress': 'Fortschritt', 'Print beds': 'Druckbetten', 'Slicing': 'Slicen', 'Slicing settings': 'Slicer-Einstellungen', 'Notes': 'Notizen',
    'Optional': 'optional', 'Delivery': 'Lieferung', 'Country': 'Land', 'Agents': 'Agenten', 'Features': 'Merkmale', 'Feature': 'Merkmal',
    'Display': 'Anzeige', 'Projection': 'Projektion', 'Orthographic projection': 'Parallelprojektion', 'Clear selection': 'Auswahl aufheben',
    'All components': 'Alle Bauteile', 'Assembly steps': 'Montageschritte', 'Download assembly PDF': 'Montageanleitung als PDF',
    'Assembly guide': 'Montageanleitung', 'Add a method': 'Fertigungsart hinzufügen', 'Manufacturing methods': 'Fertigungsarten',
    'Fabrication rules': 'Fertigungsregeln', 'Design rules': 'Konstruktionsregeln', 'Cut list': 'Zuschnittliste', 'Cut plan': 'Zuschnittplan',
    'Owner measurements': 'Meine Maße', 'Enter measurement': 'Maß eingeben', 'All questions answered.': 'Alle Fragen beantwortet.',
    'Answer first.': 'Erst beantworten.', 'Change the deadline': 'Frist ändern', 'None yet': 'Noch keine', 'Saved.': 'Gesichert.',
    'New session': 'Neue Sitzung', 'Loads': 'Lasten', 'Engineering analysis': 'Technische Analyse', 'Engineering issues': 'Technische Probleme',
    'Undo and redo': 'Rückgängig und wiederholen', 'Your machines': 'Deine Maschinen', 'Machines': 'Maschinen', 'Suppliers': 'Dienstleister',
    'Providers': 'Anbieter', 'Your printers': 'Deine Drucker', '3D printing': '3D-Druck', 'Laser cutting': 'Laserschneiden', 'Bending': 'Biegen',
    'CNC milling': 'CNC-Fräsen (Dienstleister)', 'PCB': 'Platine', 'Overview': 'Übersicht', 'Bill of materials': 'Stückliste', 'Parts': 'Teile',
    'Configurations': 'Varianten', 'Mechanisms': 'Mechanik', 'Copy': 'Kopieren', 'Pair this device': 'Dieses Gerät koppeln',
    'Not paired': 'Nicht gekoppelt', 'Paired': 'Gekoppelt', 'Link not valid': 'Link ungültig', 'Model': 'Modell', 'Usage': 'Nutzung',
    'Compute': 'Rechnen', 'Calculations': 'Berechnungen', 'Requirements': 'Anforderungen', 'Questions': 'Fragen', 'Concept': 'Konzept',
    'Drawing': 'Zeichnung', 'Drawings': 'Zeichnungen', 'Guide': 'Anleitung', 'Order': 'Bestellen', 'Buy': 'Kaufen', 'Make': 'Herstellen',
    'Print': 'Drucken', 'Approve': 'Freigeben', 'Decline': 'Ablehnen', 'Approve all': 'Alle freigeben', 'Files': 'Dateien',
    'Earlier results': 'Frühere Ergebnisse', 'Layers shown': 'Sichtbare Ebenen', 'Component options': 'Bauteil-Optionen',
    'Component colour': 'Farbe des Bauteils', 'Matching components': 'Passende Bauteile', 'Remove components': 'Bauteile entfernen',
    'Select all of them': 'Alle auswählen', 'Add a feature': 'Merkmal hinzufügen', 'Back to BOM': 'Zurück zur Stückliste',
    'Components on the bed': 'Bauteile auf dem Bett', 'Planning bed': 'Planungsbett', 'Bed calibration': 'Bett kalibrieren',
    'Print progress': 'Druckfortschritt', 'Slicer and printer': 'Slicer und Drucker', 'Picture or video': 'Bild oder Video',
    'Add pictures or videos from this device': 'Bilder oder Videos von diesem Gerät', 'Add pictures and videos from your phone': 'Bilder und Videos vom Handy',
    'Project name': 'Projektname', 'Measurement unit': 'Einheit', 'Region code': 'Region', 'Logins': 'Logins', 'Theme': 'Farbschema',
    'Light': 'Hell', 'Dark': 'Dunkel', 'Loading…': 'Lädt …', 'Opening…': 'Öffnet …', 'Sending…': 'Sendet …', 'Archived': 'Archiviert',
    'Questions for you': 'Fragen an dich', 'Waiting for you': 'Wartet auf dich', 'Answer': 'Antworten', 'Skip': 'Überspringen',
    'Show all': 'Alle zeigen', 'Hide': 'Ausblenden', 'Show': 'Zeigen', 'Full screen': 'Vollbild', 'Undo': 'Rückgängig', 'Redo': 'Wiederholen',
    'Project': 'Projekt', 'Component': 'Bauteil', 'Qty': 'Anz.', 'Total': 'Summe', 'Bought': 'Kaufteil', 'Needed': 'Benötigt',
    'Cost': 'Kosten', 'one unit': 'ein Stück', 'Ordered': 'Bestellt', 'Received': 'Erhalten', 'In stock': 'Vorrätig',
    'Printing': 'Druckt', 'Printed': 'Gedruckt', 'Fitted': 'Eingebaut', 'Quoted': 'Angebot da', 'Making': 'In Arbeit', 'Made': 'Gemacht',
    'Group by': 'Gruppieren', 'Supplier': 'Lieferant', 'Material': 'Material', 'Process': 'Verfahren', 'Price': 'Preis', 'Lead time': 'Lieferzeit',
    'Delivery time': 'Lieferzeit', 'Shops': 'Shops', 'Catalog shops': 'Katalog-Shops', 'Not set': 'Nicht gesetzt', 'Unknown': 'Unbekannt',
    'Section': 'Abschnitt', 'Step': 'Schritt', 'Section overview': 'Abschnitt im Überblick', 'Assembled section': 'Fertiger Abschnitt',
    'Play section': 'Abschnitt abspielen', 'Replay section': 'Nochmal abspielen', 'Resume section': 'Weiter abspielen', 'View': 'Ansicht',
    'Parts for this chapter': 'Teile für dieses Kapitel', 'Assembly so far': 'Bisher montiert', 'Tasks': 'Aufgaben',
    'Description': 'Beschreibung', 'Add note': 'Notiz dazu', 'Pictures and videos': 'Bilder und Videos', 'Working brief': 'Aktueller Stand', 'Message': 'Nachricht',
    'Add': 'Dazu', 'Photo': 'Foto', 'Current': 'Aktuell', 'Nothing runs.': 'Gerade läuft nichts.', 'parametric': 'parametrisch', 'Drawing PDF': 'Zeichnung (PDF)',
    'Checking component paths and tool access…': 'Prüft, ob sich alles einbauen lässt …', 'Assembly check queued…': 'Prüfung kommt gleich dran',
    'Design this project from the brief.': 'Bau das Projekt nach der Beschreibung.', 'Stopped by you. Nothing was saved in this turn.': 'Von Dir angehalten. Es wurde nichts gespeichert.', 'Stopped: the builder was closed. Nothing was saved in this turn.': 'Beim Neustart angehalten. Es wurde nichts gespeichert.', 'Not run: you stopped the project.': 'Nicht begonnen: Du hast das Projekt angehalten.', 'Stopped by you': 'Von Dir angehalten', 'Stopped: the builder was closed': 'Beim Neustart angehalten', 'Dark mode': 'Dunkel', 'Light mode': 'Hell',
    'Saved': 'Gemerkt', 'Approvals': 'Freigaben', 'Always allow quote uploads': 'Dateien für Angebote immer hochladen', 'never orders, payments or personal data': 'nie Bestellungen, Zahlungen oder persönliche Daten', 'Tokens today': 'Tokens heute', '7 days': '7 Tage',
    'Markers': 'Markierungen', 'Shown': 'Sichtbar', 'Hidden': 'Versteckt', 'Choose a country': 'Land wählen', 'State / region': 'Bundesland', 'Postcode': 'Postleitzahl', 'Buying as': 'Du kaufst', 'Individual': 'Privat', 'Business': 'Als Firma', 'Buyer not set': 'Noch offen', 'Optional, e.g. US-GA': 'Nur wenn nötig',
    'This computer': 'Dieser Rechner', 'Default': 'Standard', 'Add a server': 'Server hinzufügen', 'reading…': 'Liest …', 'Connected now': 'Verbunden', 'Another Cura server': 'Anderer Cura-Server',
    'Claude project console': 'Claude', 'then the agent goes on with assumed values': 'danach nimmt der Agent selbst einen Wert an', 'Shaded': 'Schattiert', 'Lines': 'Linien', 'X-ray': 'Röntgen', 'Transparent': 'Durchsichtig', 'Stress': 'Belastung', 'Work markers': 'Markierungen', 'Work markers: show or hide': 'Markierungen', 'Display options': 'Ansicht',
    'Specifications': 'Daten', 'Assembly and clearance': 'Einbau und Abstand', 'Shortcuts': 'Tastenkürzel', 'Home view': 'Ganze Ansicht', 'pending': 'offen',
    'Queued': 'Wartet', 'working': 'arbeitet', 'reading what you sent': 'liest, was Du geschickt hast', 'Open this revision': 'Diesen Stand öffnen',
    'Cura · this computer': 'Cura auf diesem Rechner', "How to create your printer's profile": 'So entsteht das Druckerprofil', 'Add a printer': 'Drucker dazu',
    'No load case for this design yet.': 'Noch nicht gerechnet.', 'Select a part to see its loads.': 'Tipp ein Teil an, dann siehst Du seine Lasten.', 'No prices yet': 'Noch keine Preise',
    'Prices in EUR.': 'Preise in Euro.', 'Your workshop': 'Deine Werkstatt', 'Total · one unit': 'Summe · ein Stück', 'Hide the list': 'Liste einklappen', 'Fold the list': 'Liste einklappen',
    'Open the list': 'Liste öffnen', 'Reference': 'Referenz', 'Changed': 'Geändert', 'New': 'Neu', 'Camera': 'Kamera', 'Library': 'Mediathek', 'Record': 'Aufnehmen',
    'Choose a workshop printer': 'Drucker wählen', 'Expand': 'Aufklappen', 'Collapse': 'Zuklappen', 'Take a photo': 'Foto machen', 'Allow camera': 'Kamera erlauben',
    'Remove printer': 'Drucker entfernen', 'Add printer': 'Drucker hinzufügen', 'From its .3mf': 'Aus seinem Profil', 'Layer height': 'Schichthöhe', 'Filaments': 'Filamente', 'Supports': 'Stützen',
    'Adhesion': 'Haftung', 'Speed': 'Tempo', 'Nozzle': 'Düse', 'Infill': 'Füllung', 'Walls': 'Wände', "Chosen in each project's Manufacturing": 'Wählst Du im Projekt',
    'Scan this code with your phone’s camera, on the same Wi-Fi, to connect it.': 'Mit der Handykamera scannen, im selben WLAN.', 'Add your own': 'Eigene dazu', 'Add a machine': 'Maschine dazu', 'Add a provider': 'Anbieter dazu',
    'iPhone: Share > Add to Home Screen, then type the code in the app. Android: Chrome menu > Add to Home screen.': 'Als App: im Browsermenü „Zum Startbildschirm“, dann den Code dort eintippen.',
    'This Mac is not on the Wi-Fi now: phones can connect once it is.': 'Gerade kein Netz. Gleich nochmal versuchen.', 'Printer name': 'Name des Druckers', 'Slicer project (.3mf)': 'Projektdatei (.3mf)', 'auto_brim': 'automatisch', 'off': 'aus', 'on': 'an',
    'CHAT': 'Chat', 'CLAUDE': 'Claude', 'Message Claude': 'Was soll anders werden?', 'Inputs': 'Eingaben', 'Missing from the brief': 'Fehlt noch', 'AI brief · Claude · Used by Claude': 'Von Claude zusammengefasst', 'Added': 'Neu', 'Removed': 'Weg', 'Answered': 'Beantwortet', 'Mark reviewed': 'Gesehen', 'Zoom to joint': 'Näher ran', 'Subtotal': 'Zwischensumme', 'Connect': 'Verbinden',
    'YOU': 'Du', 'ask': 'Frage', 'research': 'Suche', 'checks': 'Prüfen', 'review': 'Durchsicht',
    'Back': 'Zurück', 'Next': 'Weiter', 'Previous': 'Zurück', 'Yes': 'Ja', 'No': 'Nein', 'OK': 'OK', 'Search': 'Suchen', 'Filter': 'Filter',
  };
  // labels with a number or a name in them: [pattern, German]
  const MON = { jan: 'Jan', feb: 'Feb', mar: 'März', apr: 'Apr', may: 'Mai', jun: 'Juni', jul: 'Juli', aug: 'Aug', sep: 'Sep', oct: 'Okt', nov: 'Nov', dec: 'Dez' }, tagMon = (_, vor, m, t, rest) => (vor || '').replace(/^you/i, 'Du') + t + '. ' + MON[m.toLowerCase()] + (rest || '');
  const P = [
    [/^((?:you|du|claude|codex) · )?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec) (\d{1,2})((?:,? \d\d:\d\d)?(?: ·)?)$/i, tagMon], [/^brief (v\d+)$/i, 'Auftrag $1'], [/^files · r(\d+)$/i, 'Dateien · Stand $1'], [/^earlier results \((\d+) revisions?\)$/i, 'Frühere Ergebnisse ($1)'],
    [/^drawing · (.+)$/i, 'Zeichnung · $1'], [/^print bed (\d+)(.*)$/i, 'Druckplatte $1$2'], [/^assembly guide · r(\d+)$/i, 'Montageanleitung · Stand $1'],
    [/^(\d+) · (\d+) to price$/i, '$1 · $2 ohne Preis'], [/^(\d+) lines · (\d+) to price$/i, '$1 Zeilen · $2 ohne Preis'], [/^of (\d+)$/i, 'von $1'],
    [/^(\d+\.\s*)?prepare (.+)$/i, '$1$2 vorbereiten'], [/^(\d+\.\s*)?fit to (.+)$/i, '$1An $2 anbauen'], [/^(\d+\.\s*)?assemble (.+)$/i, '$1$2 zusammenbauen'], [/^prepared (.+)$/i, '$1, vorbereitet'],
    [/^(\d+) cores · ([\d.]+) GB · idle$/i, '$1 Kerne · $2 GB · frei'], [/^(\d+) cores · ([\d.]+) GB · (\d+) running$/i, '$1 Kerne · $2 GB · $3 laufen'], [/^(\d+) cores · ([\d.]+) GB$/i, '$1 Kerne · $2 GB'], [/^([\d.,]+ ?[kM]?) in · ([\d.,]+ ?[kM]?) out$/i, '$1 rein · $2 raus'], [/^last read · (.+)$/i, 'Zuletzt gelesen · $1'], [/^connected now · (.+)$/i, 'Verbunden · $1'],
    [/^about (\d+) days?$/i, 'etwa $1 Tage'], [/^Checking (.+) · (\d+) paths tested$/, 'Prüft $1 · $2 Wege'], [/^(.*)CNC milling on the Carvera \(vibemill\)(.*)$/i, '$1CNC-Fräsen auf der Carvera$2'], [/^answer within (\d+) min$/i, 'Antwort in $1 min'], [/^answer within 1 hour$/i, 'Antwort in 1 Stunde'], [/^answer within (\d+) hours$/i, 'Antwort in $1 Stunden'], [/^checking (.+) · (\d+) paths tested$/i, 'Prüft $1'], [/^\+(\d+) steps$/i, '+$1 Schritte'], [/^nothing finished in the last (\d+) hours\.?$/i, 'In den letzten $1 Stunden nichts fertig'],
    [/^Stopped by you\. The revisions? saved before the stop stays?: (.+)\.$/, 'Von Dir angehalten. Schon gespeichert ist: $1.'], [/^Stopped: the builder was closed\. The revisions? saved before the stop stays?: (.+)\.$/, 'Beim Neustart angehalten. Schon gespeichert ist: $1.'],
    [/^(\d+) fit checks open$/i, '$1 Passungen offen'], [/^open fit checks \((\d+)\)$/i, 'Offene Passungen ($1)'], [/^parametric · (.+)$/i, 'parametrisch · $1'],
    [/^(\d+) min · (\d+) revisions? (r\d+)$/i, '$1 min · Stand $3'], [/^(\d+) min · (\d+) revisions? (r\d+.*)$/i, '$1 min · Stand $3'], [/^revisions this turn · (\d+)$/i, 'Neue Stände: $1'],
    [/^(claude|codex) · reading what you sent$/i, '$1 liest, was Du geschickt hast'], [/^(claude|codex) working$/i, '$1 arbeitet'], [/^you · (.+)$/i, 'Du · $1'], [/^first message (.+)$/i, 'Erste Nachricht $1'], [/^current · (v\d+)$/i, 'Aktuell · $1'], [/^since your review on (.+)$/i, 'Seit Du zuletzt geschaut hast: $1'], [/^concepts · (.+)$/i, 'Konzepte · $1'], [/^chosen: (.+)$/i, 'Gewählt: $1'], [/^seen (\d+) days? ago$/i, 'vor $1 Tagen da'], [/^seen (\d+) (min|h) ago$/i, 'vor $1 $2 da'], [/^seen (now|just now)$/i, 'gerade da'], [/^one use, until (.+)$/i, 'Gilt einmal, bis $1'], [/^remove (.+)$/i, '$1 entfernen'], [/^build volume · (.+)$/i, 'Bauraum · $1'], [/^nozzle · (.+)$/i, 'Düse · $1'], [/^changed · shape$/i, 'geändert: Form'], [/^changed · (.+)$/i, 'geändert: $1'], [/^components · 3d printing$/i, 'Teile · 3D-Druck'],
    [/^components · laser cutting$/i, 'Teile · Laserschneiden'], [/^components · bending$/i, 'Teile · Biegen'], [/^hide (.+)$/i, '$1 ausblenden'], [/^show (.+)$/i, '$1 zeigen'], [/^rename (.+)$/i, '$1 umbenennen'],
  ];
  const M = new Map(Object.entries(D).map(([k, v]) => [k.toLowerCase(), v]));
  const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE', 'PRE', 'INPUT']);
  const ATTRS = ['placeholder', 'title', 'aria-label'];
  function word(text) {
    const t = (text || '').trim();
    if (!t || t.length > 260) return null;
    const v = M.get(t.toLowerCase());
    if (v) return v;          // (vibeFab writes nothing in capitals: vibe-schale.css; a label that is German already only loses them: CHAT -> Chat)
    if (t.length > 90) return null;
    for (const [re, de] of P) if (re.test(t)) return t.replace(re, de);
    return null;
  }
  function textNode(n) {
    const p = n.parentElement;
    if (!p || SKIP.has(p.tagName) || p.isContentEditable) return;
    if (/^\s*STEP\s*$/.test(n.nodeValue)) return;          // (the file format)
    const v = word(n.nodeValue);
    if (v && v !== n.nodeValue.trim()) { const m = n.nodeValue.match(/^(\s*)[\s\S]*?(\s*)$/); n.nodeValue = m[1] + v + m[2]; }          // (equal: no write, so no new mutation)
  }
  function attrs(el) {
    for (const a of ATTRS) { const v = el.getAttribute && el.getAttribute(a); const t = v && word(v); if (t && t !== v.trim()) el.setAttribute(a, t); }
  }
  function walk(root) {
    if (root.nodeType === 3) return textNode(root);
    if (root.nodeType !== 1 || SKIP.has(root.tagName)) return;
    attrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) n.nodeType === 3 ? textNode(n) : attrs(n);
  }
  function start() {
    document.documentElement.lang = 'de';
    walk(document.body);
    new MutationObserver(list => {
      for (const r of list) {
        if (r.type === 'characterData') textNode(r.target);
        else if (r.type === 'attributes') attrs(r.target);
        else r.addedNodes.forEach(walk);
      }
    }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
