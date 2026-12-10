/**
 * PowerPoint of the RICHAMP check graphs (Google Apps Script, its own project).
 *
 * gmail_slurm_relay.gs (the relay with the STOP button) saves the attachments of every
 * "RICHAMP Check Graphs" email to Google Drive, in "RICHAMP Check Graphs/<run folder>/".
 * This script is separate from it: every few minutes it looks in those run folders and, for each
 * one that has graphs but no up-to-date deck, builds "<run>_check_graphs.pptx" in the same folder.
 * It reads no email; it emails a new deck only if DECK_RECIPIENTS is set (step 4). Stopping it
 * never affects the relay.
 *
 * Setup (once):
 *   1. Either add it as a second file in the relay project (Files -> + -> Script, name
 *      check_graphs_deck; no names clash, and it uses its own lock), or make a new project at
 *      https://script.google.com named "RICHAMP Check Deck". Paste this whole file, Save.
 *   2. Choose function "makeLatestDeck" -> Run. Approve the permissions (Drive, Slides, and
 *      "connect to an external service", used to download the .pptx). It builds the deck for the
 *      newest run folder; check it in Drive.
 *   3. Choose function "installDeck" -> Run. From then on it checks every DECK_CONFIG.minutes.
 *   4. (Optional) Email each new deck: set Script property DECK_RECIPIENTS = a@x.edu, b@y.edu.
 *      Project Settings is read-only once a project has over 50 properties; then paste a short
 *      function that calls PropertiesService.getScriptProperties().setProperty('DECK_RECIPIENTS',
 *      '...'), run it once and delete it. Delete the property to stop the emails.
 *   To stop: run "uninstallDeck".
 *
 * Deck: title slide, peak-surge table (surge_peaks.csv), maximum water level map, station map,
 * one slide per station water level graph, one per station wind graph. A plain version of the
 * SHM house style: left side band with rotated text, footer bar with a page box, "• Title" bold
 * and underlined, dark teal accents.
 */

const DECK_CONFIG = {
  checkFolder: 'RICHAMP Check Graphs',   // same as CONFIG.checkFolder in gmail_slurm_relay.gs
  minutes: 1,          // how often the trigger runs (1, 5, 10, 15 or 30)
  // A deck is (re)built when the newest graph in the folder is older than this many minutes
  // (so all the graphs of one email are saved first) and newer than the folder's deck.
  settleMinutes: 1,
  maxAgeDays: 3,       // folders whose newest graph is older than this are left alone
  keepSlides: false,   // also keep the Google Slides copy in the folder
  // Email each new deck (as an attachment) to the list in Script property DECK_RECIPIENTS
  // (comma-separated; kept out of this file because it is on GitHub). Not set = no email.
  // Only real-time runs (GFS_/NHC_... folders dated within maxAgeDays); never a hand-run deck.
  senderName: 'RICHAMP Unity notifier',
  signature: 'Sincerely,\nArash Rafiee',
};

// page and look
const DECK = {
  W: 720, H: 405,                // Google Slides 16:9 page in points
  band: 34, footer: 24, teal: '#0b5563', light: '#e6f0f2', font: 'Arial',
};

/** Trigger entry point: build the deck for every run folder whose graphs are newer than its deck. */
function makeNewDecks() {
  // User lock, not the script lock: in the same project as the relay this never holds the relay up.
  const lock = LockService.getUserLock();
  if (!lock.tryLock(10000)) return;   // the previous run is still building
  try {
    const now = Date.now();
    const root = deckRoot();
    for (const it = root.getFolders(); it.hasNext();) {
      const folder = it.next();
      const files = newestFiles(folder);
      const graphs = Object.keys(files).filter(n => /\.png$/i.test(n)).map(n => files[n]);
      if (!graphs.length) continue;
      const newestGraph = Math.max.apply(null, graphs.map(f => f.getDateCreated().getTime()));
      if (now - newestGraph > DECK_CONFIG.maxAgeDays * 864e5) continue;        // old run
      if (now - newestGraph < DECK_CONFIG.settleMinutes * 60000) continue;   // still being saved
      const deck = files[deckName(folder.getName())];
      if (deck && deck.getDateCreated().getTime() > newestGraph) continue;   // up to date
      try {
        const pptx = makeCheckDeck(folder, folder.getName());
        if (pptx) mailDeck(folder, pptx, newestGraph);
      } catch (e) {
        console.error('makeCheckDeck ' + folder.getName() + ': ' + e);
      }
    }
  } finally {
    lock.releaseLock();
  }
}

/**
 * Run by hand to see why a deck is (not) being built: logs every "RICHAMP Check Graphs" folder in
 * My Drive and, for each run folder in it, the graphs, their age, the deck and the decision.
 */
function deckStatus() {
  const now = Date.now();
  const roots = DriveApp.getRootFolder().getFoldersByName(DECK_CONFIG.checkFolder);
  let n = 0;
  while (roots.hasNext()) {
    const root = roots.next();
    console.log(`Folder #${++n} "${DECK_CONFIG.checkFolder}" id=${root.getId()}` + (n === 1 ? ' (the one used)' : ''));
    for (const it = root.getFolders(); it.hasNext();) {
      const folder = it.next();
      const files = newestFiles(folder);
      const graphs = Object.keys(files).filter(k => /\.png$/i.test(k)).map(k => files[k]);
      const deck = files[deckName(folder.getName())];
      if (!graphs.length) { console.log(`  ${folder.getName()}: ${Object.keys(files).length} files, no .png -> skip`); continue; }
      const newest = Math.max.apply(null, graphs.map(f => f.getDateCreated().getTime()));
      const ageMin = (now - newest) / 60000;
      const why = ageMin > DECK_CONFIG.maxAgeDays * 1440 ? 'older than maxAgeDays -> skip'
                : ageMin < DECK_CONFIG.settleMinutes ? 'still being saved -> wait'
                : deck && deck.getDateCreated().getTime() > newest ? 'deck up to date -> skip'
                : 'WOULD BUILD';
      console.log(`  ${folder.getName()}: ${graphs.length} png, newest ${ageMin.toFixed(0)} min old, ` +
                  `deck: ${deck ? deck.getDateCreated() : 'none'} -> ${why}`);
    }
  }
  if (!n) console.log(`No "${DECK_CONFIG.checkFolder}" folder in My Drive`);
}

/** Run by hand: build the deck for the most recently changed run folder. */
function makeLatestDeck() {
  let latest = null;
  for (const it = deckRoot().getFolders(); it.hasNext();) {
    const f = it.next();
    if (!latest || f.getLastUpdated() > latest.getLastUpdated()) latest = f;
  }
  if (!latest) throw new Error('No run folder in ' + DECK_CONFIG.checkFolder);
  // same lock as makeNewDecks, so a manual run and the trigger never build the same deck twice
  const lock = LockService.getUserLock();
  if (!lock.tryLock(120000)) throw new Error('The trigger is building a deck; try again in a minute');
  try {
    makeCheckDeck(latest, latest.getName());
  } finally {
    lock.releaseLock();
  }
}

function installDeck() {
  uninstallDeck();
  ScriptApp.newTrigger('makeNewDecks').timeBased().everyMinutes(DECK_CONFIG.minutes).create();
}

function uninstallDeck() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'makeNewDecks')
    .forEach(t => ScriptApp.deleteTrigger(t));
}

function deckRoot() {
  const it = DriveApp.getRootFolder().getFoldersByName(DECK_CONFIG.checkFolder);
  if (!it.hasNext()) throw new Error('No folder "' + DECK_CONFIG.checkFolder + '" in My Drive');
  return it.next();
}

function deckName(runName) {
  return runName + '_check_graphs.pptx';
}

/** {file name: newest file of that name} (a run's graphs can be saved twice, e.g. after a rerun). */
function newestFiles(folder) {
  const files = {};
  for (const it = folder.getFiles(); it.hasNext();) {
    const f = it.next();
    const n = f.getName();
    if (!files[n] || f.getDateCreated() > files[n].getDateCreated()) files[n] = f;
  }
  return files;
}

/**
 * Build <run>_check_graphs.pptx in the run folder. Google Slides makes the deck; it is exported
 * to .pptx, an older deck of the same name is moved to the trash, and the Slides copy is trashed
 * unless DECK_CONFIG.keepSlides.
 */
function makeCheckDeck(folder, runName) {
  const files = newestFiles(folder);
  const pngs = Object.keys(files).filter(n => /\.png$/i.test(n)).sort();
  if (!pngs.length) { console.log('makeCheckDeck: no graphs in ' + runName); return; }

  const run = runWords(runName);
  const footerText = 'RICHAMP Check Graphs  |  ' + run;
  const pres = SlidesApp.create('RICHAMP check graphs ' + runName);
  const first = pres.getSlides()[0];
  let page = 0;

  titleSlide(pres, run);
  if (files['surge_peaks.csv']) {
    tableSlide(pres, ++page, 'Peak surge at the NOAA tide gauges', files['surge_peaks.csv'], footerText);
  }
  const order = [
    {test: n => n === 'RICHAMP_max_inundation.png', title: () => 'Maximum water level', section: 'Maps'},
    {test: n => n === 'closest_points.png', title: () => 'Stations and closest model nodes', section: 'Maps'},
    {test: n => /_water\.png$/i.test(n), title: n => 'Water level: ' + n.replace(/_water\.png$/i, ''),
     section: 'Water level'},
    {test: n => /_wind\.png$/i.test(n), title: n => 'Wind: ' + n.replace(/_wind\.png$/i, ''), section: 'Wind'},
  ];
  const used = {};
  order.forEach(o => pngs.filter(n => !used[n] && o.test(n)).forEach(n => {
    used[n] = true;
    imageSlide(pres, ++page, o.title(n), o.section, files[n].getBlob(), footerText);
  }));
  first.remove();
  pres.saveAndClose();

  const id = pres.getId();
  const blob = UrlFetchApp.fetch('https://docs.google.com/presentation/d/' + id + '/export/pptx',
    {headers: {Authorization: 'Bearer ' + ScriptApp.getOAuthToken()}}).getBlob();
  const name = deckName(runName);
  for (const it = folder.getFilesByName(name); it.hasNext();) it.next().setTrashed(true);
  const pptx = folder.createFile(blob.setName(name));
  const slidesFile = DriveApp.getFileById(id);
  if (DECK_CONFIG.keepSlides) slidesFile.moveTo(folder); else slidesFile.setTrashed(true);
  console.log('Saved deck: ' + DECK_CONFIG.checkFolder + '/' + runName + '/' + name);
  return pptx;
}

/** DECK_RECIPIENTS script property as a list ([] when not set). */
function deckRecipients() {
  const list = PropertiesService.getScriptProperties().getProperty('DECK_RECIPIENTS') || '';
  return list.split(/[,;\s]+/).filter(s => s.includes('@'));
}

/**
 * Email the new deck to DECK_RECIPIENTS, once per set of graphs, for real-time runs only
 * (folder GFS_/NHC_YYYYMMDD_... dated within maxAgeDays; tests and old storms are skipped).
 */
function mailDeck(folder, pptx, newestGraph) {
  const to = deckRecipients();
  const runName = folder.getName();
  if (!to.length) return;
  const m = runName.match(/^(?:GFS|NHC|NAM|GDAS)_(\d{4})(\d{2})(\d{2})_/);
  if (!m || (Date.now() - Date.UTC(+m[1], +m[2] - 1, +m[3])) / 864e5 > DECK_CONFIG.maxAgeDays) {
    console.log('mailDeck: ' + runName + ' is not a current real-time run; not emailed');
    return;
  }
  const props = PropertiesService.getScriptProperties();
  const key = 'deckmail_' + runName + '_' + newestGraph;
  if (props.getProperty(key)) return;   // these graphs were already emailed
  props.setProperty(key, String(Date.now()));
  const run = runWords(runName);
  const body = ['Hello,', '',
    `Attached are the check graphs for ${run} as a PowerPoint (peak surge table, maximum water ` +
    'level map, and the water level and wind graphs at the NOAA stations).', '',
    'They are also in Google Drive: ' + folder.getUrl(), '',
    'These are for internal review by the modeling team.', '',
    DECK_CONFIG.signature, '', '(This message was sent automatically when the graphs were ready.)'].join('\n');
  GmailApp.sendEmail(to.join(','), 'RICHAMP Check Graphs (PowerPoint) - ' + run, body,
                     {name: DECK_CONFIG.senderName, attachments: [pptx.getBlob()]});
  console.log('Emailed deck for ' + runName + ' to ' + to.length + ' recipient(s)');
  // forget keys older than 14 days
  const all = props.getProperties();
  Object.keys(all).filter(k => k.startsWith('deckmail_') && Date.now() - Number(all[k]) > 14 * 864e5)
    .forEach(k => props.deleteProperty(k));
}

/**
 * Words for a run folder name (same wording as describeRun in gmail_slurm_relay.gs):
 *   GFS_20261209_18Z -> December 9 2026 18Z GFS Cycle;  NHC_20210821_Advisory23 -> NHC Advisory 23 August 21 2021
 */
function runWords(name) {
  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                  'September', 'October', 'November', 'December'];
  let rerun = '';
  const v = name.match(/_V(\d+)$/);
  if (v) { rerun = ` (rerun ${Number(v[1])})`; name = name.slice(0, v.index); }
  const date = s => `${MONTHS[Number(s.slice(4, 6)) - 1]} ${Number(s.slice(6, 8))} ${s.slice(0, 4)}`;
  let m = name.match(/^NHC_(\d{8})_Advisory(\w+)$/);
  if (m) return `NHC Advisory ${m[2]} ${date(m[1])}${rerun}`;
  m = name.match(/^([A-Z]+)_(\d{8})_(\d{2})Z$/);
  if (m) return `${date(m[2])} ${m[3]}Z ${m[1]} Cycle${rerun}`;
  return name + rerun;
}

/** Text box with one style; returns the shape. */
function deckText(slide, text, left, top, width, height, opt) {
  opt = opt || {};
  const box = slide.insertShape(SlidesApp.ShapeType.RECTANGLE, left, top, width, height);
  if (opt.fill) box.getFill().setSolidFill(opt.fill); else box.getFill().setTransparent();
  if (opt.border) box.getBorder().setWeight(1).getLineFill().setSolidFill(opt.border);
  else box.getBorder().setTransparent();
  const t = box.getText();
  t.setText(text);
  t.getTextStyle().setFontFamily(DECK.font).setFontSize(opt.size || 14)
    .setForegroundColor(opt.color || '#222222').setBold(!!opt.bold).setUnderline(!!opt.underline);
  t.getParagraphStyle().setParagraphAlignment(opt.align || SlidesApp.ParagraphAlignment.START);
  box.setContentAlignment(opt.valign || SlidesApp.ContentAlignment.MIDDLE);
  return box;
}

/** Side band, footer bar and "• Title" of a content slide. */
function deckFrame(slide, page, title, section, footerText) {
  const B = DECK.band, F = DECK.footer, W = DECK.W, H = DECK.H;
  const C = SlidesApp.ParagraphAlignment.CENTER;
  // left band: two framed cells with rotated text (project, section)
  const split = H * 0.42;
  [[0, split, 'RICHAMP'], [split, H - split, section]].forEach(([y, h, label]) => {
    const cellBox = slide.insertShape(SlidesApp.ShapeType.RECTANGLE, 0, y, B, h);
    cellBox.getFill().setSolidFill(DECK.teal);
    cellBox.getBorder().setWeight(1).getLineFill().setSolidFill('#ffffff');
    deckText(slide, label, B / 2 - h / 2, y + h / 2 - B / 2, h, B,
             {size: 12, bold: true, color: '#ffffff', align: C}).setRotation(270);
  });
  // footer bar and page-number box
  deckText(slide, footerText, B + 8, H - F - 4, W - B - 8 - F - 14, F,
           {size: 10, color: DECK.teal, fill: DECK.light, border: DECK.teal});
  deckText(slide, String(page), W - F - 6, H - F - 4, F, F,
           {size: 11, bold: true, color: '#ffffff', fill: DECK.teal, align: C});
  deckText(slide, '• ' + title, B + 14, 6, W - B - 28, 34,
           {size: 20, bold: true, underline: true, color: DECK.teal});
}

function titleSlide(pres, run) {
  const s = pres.appendSlide(SlidesApp.PredefinedLayout.BLANK);
  const C = SlidesApp.ParagraphAlignment.CENTER;
  const left = DECK.band + 30, width = DECK.W - DECK.band - 60;
  s.insertShape(SlidesApp.ShapeType.RECTANGLE, 0, 0, DECK.band, DECK.H).getFill().setSolidFill(DECK.teal);
  deckText(s, 'RICHAMP Forecast Check Graphs', left, 112, width, 60,
           {size: 30, bold: true, color: DECK.teal, align: C});
  s.insertShape(SlidesApp.ShapeType.RECTANGLE, left, 176, width, 2).getFill().setSolidFill(DECK.teal);
  deckText(s, run, left, 184, width, 36, {size: 20, align: C});
  const made = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'MMMM d, yyyy HH:mm z');
  deckText(s, 'Made automatically from the Unity check graphs, ' + made +
              '\nFor internal review by the modeling team',
           left, 240, width, 44, {size: 12, color: '#555555', align: C});
}

/** One graph, scaled to fit under the title and above the footer. */
function imageSlide(pres, page, title, section, blob, footerText) {
  const s = pres.appendSlide(SlidesApp.PredefinedLayout.BLANK);
  deckFrame(s, page, title, section, footerText);
  const left = DECK.band + 14, top = 44;
  const maxW = DECK.W - left - 14, maxH = DECK.H - DECK.footer - 10 - top;
  const img = s.insertImage(blob);
  const k = Math.min(maxW / img.getWidth(), maxH / img.getHeight());
  const w = img.getWidth() * k, h = img.getHeight() * k;
  img.setWidth(w).setHeight(h).setLeft(left + (maxW - w) / 2).setTop(top + (maxH - h) / 2);
}

/** Table of surge_peaks.csv: station, model, peak surge (m and ft), time (UTC). */
function tableSlide(pres, page, title, file, footerText) {
  const rows = Utilities.parseCsv(file.getBlob().getDataAsString());
  const head = rows.shift() || [];
  const col = name => head.indexOf(name);
  const data = rows.filter(r => r.length >= head.length).map(r => {
    const m = Number(r[col('highest_surge_m')]);
    return [r[col('station')], r[col('model')], isFinite(m) ? m.toFixed(2) : '',
            isFinite(m) ? (m * 3.28084).toFixed(1) : '', r[col('time_utc')]];
  });
  if (!data.length) return;
  const s = pres.appendSlide(SlidesApp.PredefinedLayout.BLANK);
  deckFrame(s, page, title, 'Surge', footerText);
  const all = [['Station', 'Model', 'Peak surge (m)', 'Peak surge (ft)', 'Time (UTC)']].concat(data);
  const left = DECK.band + 24, width = DECK.W - left - 24;
  const rowH = Math.min(24, (DECK.H - DECK.footer - 70) / all.length);
  const table = s.insertTable(all.length, 5, left, 52, width, rowH * all.length);
  all.forEach((r, i) => r.forEach((v, j) => {
    const cell = table.getCell(i, j);
    cell.getText().setText(String(v));
    cell.getText().getTextStyle().setFontFamily(DECK.font).setFontSize(11).setBold(i === 0)
      .setForegroundColor(i === 0 ? '#ffffff' : '#222222');
    if (i === 0) cell.getFill().setSolidFill(DECK.teal);
    else if (i % 2 === 0) cell.getFill().setSolidFill(DECK.light);
  }));
}
