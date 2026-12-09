/**
 * Gmail -> custom email relay for Unity Slurm notifications (Google Apps Script).
 *
 * Every few minutes it looks for new Slurm emails from jobs@unity.rc.umass.edu
 * in this Gmail account, reads the job details from the body, and sends a
 * customised email to the recipients below. It runs on Google's servers, so it
 * works even when Unity cannot send mail, and the mail goes out from your own
 * account (signed by Google). "Forecast Ready" is held for CONFIG.delayMinutes:
 * you get a private "[HOLD]" email with a STOP button first.
 *
 * Stop button setup (once): Deploy -> New deployment -> type "Web app",
 *   Execute as: Me, Who has access: Only myself -> Deploy, approve. Put the group list in
 *   Project Settings -> Script properties: RECIPIENTS = a@x.edu, b@y.edu
 *   On Unity, mail_recipients.txt lists only you, so the group gets the email only
 *   from here, after the hold.
 *   The other script properties (check_..., done_..., held_...) are the relay's memory of
 *   emails it has handled; leave them alone, they are removed after 7 days.
 *
 * Setup (once):
 *   1. Go to https://script.google.com while signed in as arash_rafiee@uri.edu
 *      -> New project, paste this whole file, Save.
 *   2. Edit CONFIG below (recipients, which states to relay).
 *   3. Choose function "testWithLatest" -> Run. Approve the Gmail permissions.
 *      It sends the latest Slurm email's summary to YOU only, as a check.
 *   4. Choose function "install" -> Run. From then on it checks every minute (CONFIG.minutes).
 *   To stop: run "uninstall".
 *   After adding saveCheckGraphs (Google Drive): choose "saveCheckGraphs" -> Run once and approve
 *   the new Drive permission; then run "install" again (it remakes the trigger at CONFIG.minutes); the trigger then saves check graphs on its own.
 *
 * Jobs must have Slurm mail turned on, e.g. in the run script:
 *   #SBATCH --mail-type=END,FAIL
 *   #SBATCH --mail-user=arash_rafiee@uri.edu
 */

const CONFIG = {
  // "Forecast Ready" email. The group list is NOT kept here (this file is on GitHub): put it in
  // Apps Script -> Project Settings -> Script properties, name RECIPIENTS, comma-separated.
  // This list is used only when RECIPIENTS is not set.
  recipients: ['arash_rafiee@uri.edu'],
  failureRecipients: ['arash_rafiee@uri.edu'], // "Forecast Delayed" email (job failed / no files)
  testRecipient: 'arash_rafiee@uri.edu',       // used by testWithLatest()
  senderName: 'RICHAMP Unity notifier',
  signature: 'Sincerely,\nArash Rafiee',
  // Relay only these final states; [] relays everything (including "Began" mails).
  states: ['COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED', 'OUT_OF_MEMORY', 'NODE_FAIL'],
  // Relay only jobs whose name contains one of these (case-insensitive); [] = all jobs.
  // 'pst_init' = the pipeline's post-processing job (richamp_scale_and_subset_post_init.scr).
  nameContains: ['pst_init'],
  searchQuery: 'from:jobs@unity.rc.umass.edu newer_than:2d',
  minutes: 1,   // how often the trigger runs; Apps Script allows 1, 5, 10, 15 or 30 (rerun install after a change)
  // "Forecast Ready" is held this long after Gmail receives the Slurm email (0 = send at once).
  // At once, testRecipient gets a "[HOLD]" email with a preview and STOP / SEND NOW buttons.
  // It goes out on the first trigger run after the wait, i.e. within delayMinutes + minutes.
  // "Forecast Delayed" (failures) goes to failureRecipients at once, never held.
  delayMinutes: 10,
  // Group email only for a real-time run: run folder GFS_YYYYMMDD_HHZ / NHC_YYYYMMDD_AdvisoryNN
  // dated within this many days of today. Older or unrecognised runs (reruns of past storms such
  // as Sandy 2012 or Henri 2021, tests) go to testRecipient only.
  maxAgeDays: 3,
  // URL of this script deployed as a web app (Deploy -> New deployment -> Web app, Execute as: Me,
  // Who has access: Only myself). Empty = use the current deployment's URL.
  webAppUrl: '',
  // "RICHAMP Check Graphs" emails from Unity: their attachments are saved to Google Drive in
  // <checkFolder>/<run folder name>/.
  checkQuery: 'from:arash_rafiee_uri_edu@unity.rc.umass.edu subject:"RICHAMP Check Graphs" ' +
              'has:attachment newer_than:2d in:anywhere',
  checkFolder: 'RICHAMP Check Graphs',
};

// Place of the review sentence in the "Forecast Complete" body; filled in when the email is sent
// (reviewLine): SEND NOW = reviewed by the modeling team, otherwise released after the hold.
const REVIEW_MARK = '%%REVIEW%%';

function reviewLine(mail, pressedSendNow) {
  const text = pressedSendNow
    ? 'The modeling team reviewed these results before this email was released.'
    : `These results were released automatically after a ${CONFIG.delayMinutes}-minute review window.`;
  return mail.body.replace(REVIEW_MARK, text);
}

const FIELDS = ['ID', 'Name', 'Partition', 'Nodes', 'Start', 'End', 'Elapsed',
                'Exit Code', 'Exit state', 'Node List', 'Work dir', 'Std out',
                'Maximum memory usage per node', 'Comment'];

/** Main entry point, run by the time trigger (and by the SEND NOW button). */
function relaySlurmEmails() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) return;   // another run is busy; the next trigger run catches up
  try {
    const props = PropertiesService.getScriptProperties();
    const waitMs = (CONFIG.delayMinutes || 0) * 60 * 1000;
    GmailApp.search(CONFIG.searchQuery, 0, 50).forEach(thread => {
      thread.getMessages().forEach(msg => {
        const id = msg.getId();
        const key = 'done_' + id;
        if (props.getProperty(key)) return;
        const now = String(Date.now());
        const job = parseSlurm(msg);
        if (!wanted(job)) { props.setProperty(key, now); return; }
        const mail = compose(job);
        if (!mail.ready && job.state === 'COMPLETED' && !mail.runDir) {
          // finished fine but never reported a RICHAMP run folder: a pst_init job of another
          // Floodwater project, not RICHAMP. Nothing to send.
          props.setProperty(key, now);
          return;
        }
        const who = audience(job, mail);
        if (mail.ready || who.tag === '[TEST] ') mail.subject = who.tag + mail.subject;
        const readyTo = who.to;
        if (!mail.ready || !waitMs) {   // failures, or no hold: send at once
          props.setProperty(key, now);   // mark first: never send twice
          const to = mail.ready ? readyTo : CONFIG.failureRecipients;
          GmailApp.sendEmail(to.join(','), mail.subject, reviewLine(mail, false), {name: CONFIG.senderName});
          return;
        }
        if (!props.getProperty('held_' + id)) {   // first sight: tell the reviewer, start the clock
          props.setProperty('held_' + id, now);
          props.setProperty('subj_' + id, mail.subject);
          props.setProperty('token_' + id, Utilities.getUuid());
          sendHoldNotice(id, mail, props, readyTo);
        }
        if (props.getProperty('stop_' + id)) { props.setProperty(key, now); return; }
        const heldSince = Number(props.getProperty('held_' + id));
        if (!props.getProperty('send_' + id) && Date.now() - heldSince < waitMs) return;   // still on hold
        props.setProperty(key, now);
        GmailApp.sendEmail(readyTo.join(','), mail.subject, reviewLine(mail, !!props.getProperty('send_' + id)),
                           {name: CONFIG.senderName});
        console.log('Sent: ' + mail.subject);
      });
    });
    try {
      saveCheckGraphs(props);
    } catch (e) {
      console.error('saveCheckGraphs: ' + e);   // never stops the relay above
    }
    cleanup(props);
  } finally {
    lock.releaseLock();
  }
}

/** "Forecast Ready" recipients: Script property RECIPIENTS, else CONFIG.recipients. */
function recipients() {
  const list = PropertiesService.getScriptProperties().getProperty('RECIPIENTS');
  return list ? list.split(/[,;\s]+/).filter(s => s.includes('@')) : CONFIG.recipients;
}

/**
 * Who gets "Forecast Ready" and the subject tag:
 *   test job (name contains "relaytest")      -> you only, "[TEST] "
 *   run folder not dated within maxAgeDays    -> you only, "[OLD RUN - not sent to group] "
 *   real-time run                             -> the group (recipients()), no tag
 */
function audience(job, mail) {
  const me = [CONFIG.testRecipient];
  if (/relaytest/i.test(job.Name || '')) return {to: me, tag: '[TEST] '};
  const name = (mail.runDir || '').replace(/\/+$/, '').split('/').pop();
  const m = name.match(/^(?:GFS|NHC|NAM|GDAS)_(\d{4})(\d{2})(\d{2})_/i);
  const ageDays = m ? (Date.now() - Date.UTC(+m[1], +m[2] - 1, +m[3])) / 864e5 : Infinity;
  if (!(ageDays <= CONFIG.maxAgeDays)) return {to: me, tag: '[OLD RUN - not sent to group] '};
  return {to: recipients(), tag: ''};
}

/** Private "[HOLD]" email to the reviewer: what will be sent, when, and STOP / SEND NOW buttons. */
function sendHoldNotice(id, mail, props, to) {
  to = to || recipients();
  mail = Object.assign({}, mail, {body: mail.body.replace(REVIEW_MARK,
    '[SEND NOW: "The modeling team reviewed these results before this email was released."  ' +
    'No button: "These results were released automatically after a ' + CONFIG.delayMinutes +
    '-minute review window."]')});
  const url = CONFIG.webAppUrl || ScriptApp.getService().getUrl() || '';
  const link = a => url + '?a=' + a + '&id=' + encodeURIComponent(id) +
                    '&t=' + encodeURIComponent(props.getProperty('token_' + id));
  const when = new Date(Number(props.getProperty('held_' + id)) + CONFIG.delayMinutes * 60000);
  const at = Utilities.formatDate(when, Session.getScriptTimeZone(), 'HH:mm z');
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const button = (a, label, color) => url
    ? `<a href="${link(a)}" style="display:inline-block;padding:12px 22px;margin-right:12px;` +
      `background:${color};color:#fff;font:bold 16px Arial;text-decoration:none;border-radius:6px">${label}</a>`
    : '';
  const noUrl = url ? '' : '<p><b>No web-app URL:</b> deploy the script as a web app (see CONFIG.webAppUrl), ' +
                           'or open Apps Script and run <i>stopAll</i> to stop it.</p>';
  const html =
    `<p>The email below goes to <b>${to.length} recipient(s)</b> at <b>${at}</b> ` +
    `(${CONFIG.delayMinutes} min after the job ended). Check the graphs first; press STOP if the ` +
    `results are not good.</p><p>${button('stop', 'STOP', '#c0392b')}${button('send', 'SEND NOW', '#2e7d32')}</p>` +
    noUrl + `<hr><p><b>To:</b> ${esc(to.join(', '))}<br><b>Subject:</b> ${esc(mail.subject)}</p>` +
    `<pre style="font:14px Arial;white-space:pre-wrap">${esc(mail.body)}</pre>`;
  GmailApp.sendEmail(CONFIG.testRecipient, '[HOLD ' + CONFIG.delayMinutes + ' min] ' + mail.subject,
                     'Goes out at ' + at + '. Open this email in HTML to use the STOP button.\n\n' + mail.body,
                     {name: CONFIG.senderName, htmlBody: html});
}

/** The STOP / SEND NOW buttons of the hold email (the script deployed as a web app). */
function doGet(e) {
  const p = (e && e.parameter) || {};
  const props = PropertiesService.getScriptProperties();
  const id = p.id || '';
  const page = text => HtmlService.createHtmlOutput(
    '<div style="font:18px Arial;margin:40px">' + text + '</div>').setTitle('RICHAMP email');
  if (!id || !p.t || props.getProperty('token_' + id) !== p.t) return page('This link is not valid or has expired.');
  const subject = props.getProperty('subj_' + id) || 'the forecast email';
  const stopped = !!props.getProperty('stop_' + id);
  const sent = !!props.getProperty('done_' + id) && !stopped;
  if (p.a === 'stop') {
    if (sent) return page('Too late: <b>' + subject + '</b> was already sent.');
    props.setProperty('stop_' + id, String(Date.now()));
    return page('&#9632; Stopped. <b>' + subject + '</b> will not be sent.<br><br>' +
                'Changed your mind? Use SEND NOW in the hold email.');
  }
  if (p.a === 'send') {
    if (sent) return page('<b>' + subject + '</b> was already sent.');
    props.deleteProperty('stop_' + id);
    props.deleteProperty('done_' + id);
    props.setProperty('send_' + id, String(Date.now()));
    relaySlurmEmails();
    return page(props.getProperty('done_' + id) ? '&#10003; Sent: <b>' + subject + '</b>.'
                                               : 'Queued: <b>' + subject + '</b> goes out within a minute.');
  }
  return page('Unknown action.');
}

/** Backup STOP without the web app: run this in the Apps Script editor to stop every held email. */
function stopAll() {
  const props = PropertiesService.getScriptProperties();
  Object.keys(props.getProperties()).filter(k => k.startsWith('held_')).forEach(k => {
    const id = k.slice(5);
    if (!props.getProperty('done_' + id)) {
      props.setProperty('stop_' + id, String(Date.now()));
      console.log('Stopped: ' + (props.getProperty('subj_' + id) || id));
    }
  });
}

/**
 * Save the attachments of new "RICHAMP Check Graphs" emails to Google Drive:
 * <CONFIG.checkFolder>/<run folder name>/, e.g. RICHAMP Check Graphs/GFS_20261123_18Z/.
 * The run folder name comes from the "Run folder: <path>" line of the email (tools/unity/check_email.py).
 * With Google Drive for desktop the folder also appears on your computer.
 */
function saveCheckGraphs(props) {
  props = props || PropertiesService.getScriptProperties();
  GmailApp.search(CONFIG.checkQuery, 0, 20).forEach(thread => {
    thread.getMessages().forEach(msg => {
      const key = 'check_' + msg.getId();
      if (props.getProperty(key)) return;
      if (!/RICHAMP Check Graphs/.test(msg.getSubject()) ||
          !/unity\.rc\.umass\.edu/.test(msg.getFrom())) return;
      const runDir = (msg.getPlainBody().match(/^Run folder:\s*(\S+)/m) || [])[1] || '';
      const runName = (runDir.replace(/\/+$/, '').split('/').pop() || 'unknown_run')
                        .replace(/[^\w.-]/g, '_');
      const folder = subfolder(subfolder(DriveApp.getRootFolder(), CONFIG.checkFolder), runName);
      msg.getAttachments().forEach(att => folder.createFile(att.copyBlob().setName(att.getName())));
      props.setProperty(key, String(Date.now()));   // mark after saving: a failed save is retried
      console.log('Saved check graphs to Drive: ' + CONFIG.checkFolder + '/' + runName);
    });
  });
}

/** The child folder of parent with this name, made if it does not exist. */
function subfolder(parent, name) {
  const it = parent.getFoldersByName(name);
  return it.hasNext() ? it.next() : parent.createFolder(name);
}

/** Pull "Field:  value" rows out of the Slurm email body. */
function parseSlurm(msg) {
  const text = msg.getPlainBody();
  const job = {subject: msg.getSubject(), received: msg.getDate()};
  FIELDS.forEach(f => {
    const re = new RegExp('^\\s*' + f.replace(/ /g, '\\s+') + ':\\s*(.*)$', 'mi');
    const m = text.match(re);
    job[f] = m ? m[1].trim() : '';
  });
  const ev = job.subject.match(/:\s*(\w+)\s*$/);   // "Job unity.123: Ended"
  job.event = ev ? ev[1] : '';
  job.state = (job['Exit state'] || job.event || 'UNKNOWN').toUpperCase();
  return job;
}

function wanted(job) {
  if (CONFIG.states.length && !CONFIG.states.includes(job.state)) return false;
  if (CONFIG.nameContains.length &&
      !CONFIG.nameContains.some(s => job.Name.toLowerCase().includes(s.toLowerCase()))) return false;
  return true;
}

/**
 * Words for a run folder name; same wording as tools/unity/forecast_email.py (change both together).
 *   GFS_20261123_18Z -> November 23 2026 18Z GFS Cycle;  NHC_20260725_Advisory03 -> NHC Advisory 03 July 25 2026
 */
function describeRun(name) {
  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                  'September', 'October', 'November', 'December'];
  let rerun = '';
  const v = name.match(/_V(\d+)$/);
  if (v) { rerun = ` (rerun ${Number(v[1])})`; name = name.slice(0, v.index); }
  const date = s => ({m: MONTHS[Number(s.slice(4, 6)) - 1], d: Number(s.slice(6, 8)), y: s.slice(0, 4)});
  let m = name.match(/^NHC_(\d{8})_Advisory(\w+)$/);
  if (m) {
    const t = date(m[1]);
    return {subject: `NHC Advisory ${m[2]} ${t.m} ${t.d} ${t.y}${rerun}`,
            body: `the NHC Advisory ${m[2]} forecast of ${t.m} ${t.d}, ${t.y}${rerun}`};
  }
  m = name.match(/^([A-Z]+)_(\d{8})_(\d{2})Z$/);
  if (m && m[1] !== 'RUN') {
    const t = date(m[2]);
    return {subject: `${t.m} ${t.d} ${t.y} ${m[3]}Z ${m[1]} Cycle${rerun}`,
            body: `the ${t.m} ${t.d}, ${t.y}, ${m[3]}Z ${m[1]} cycle${rerun}`};
  }
  return {subject: name + rerun, body: `run ${name}${rerun}`};
}

/**
 * Subject of the group email; same as subject_line in tools/unity/forecast_email.py (change both together).
 *   GFS_20261209_12Z                       -> CHAMP Forecast Complete GFS Forecast 12/09-12z
 *   NHC_20210821_Advisory23 + 2021082112   -> CHAMP Forecast Complete NHC Advisory 08/21-12z
 * The NHC hour comes from the "Cycle: YYYYMMDDHH" part of the Slurm comment (date only without it).
 */
function subjectLine(name, cycle) {
  let rerun = '';
  const v = name.match(/_V(\d+)$/);
  if (v) { rerun = ` (rerun ${Number(v[1])})`; name = name.slice(0, v.index); }
  let m = name.match(/^NHC_(\d{8})_Advisory\w+$/);
  if (m) {
    const day = cycle.length >= 8 ? cycle.slice(0, 8) : m[1];
    const hour = cycle.length >= 10 ? `-${cycle.slice(8, 10)}z` : '';
    return `CHAMP Forecast Complete NHC Advisory ${day.slice(4, 6)}/${day.slice(6, 8)}${hour}${rerun}`;
  }
  m = name.match(/^([A-Z]+)_(\d{8})_(\d{2})Z$/);
  if (m && m[1] !== 'RUN') {
    return `CHAMP Forecast Complete ${m[1]} Forecast ${m[2].slice(4, 6)}/${m[2].slice(6, 8)}-${m[3]}z${rerun}`;
  }
  return `CHAMP Forecast Complete ${name}${rerun}`;
}

/**
 * Job finished and reported its run folder -> "Forecast Complete" (mail.ready = true, held for
 * CONFIG.delayMinutes with a STOP button, then sent to recipients()).
 * Otherwise -> "Forecast Delayed" with the job details (goes to CONFIG.failureRecipients).
 */
function compose(job) {
  const ok = job.state === 'COMPLETED' && /^0(:0)?$/.test(job['Exit Code'] || '0');
  const ready = (job.Comment.match(/Files ready at:\s*(\S+)/) || [])[1];
  const cycle = (job.Comment.match(/Cycle:\s*(\d{10})/) || [])[1] || '';
  // top-level impacts written by tools/unity/forecast_summary.py: "Surge: <text>; Wind: <text>;"
  const surge = ((job.Comment.match(/Surge:\s*([^;]*);/) || [])[1] || '').trim();
  const wind = ((job.Comment.match(/Wind:\s*([^;]*);/) || [])[1] || '').trim();
  if (ok && ready) {
    const runName = ready.replace(/\/+$/, '').split('/').pop();
    const w = describeRun(runName);
    const impacts = [];
    if (surge) impacts.push(`- Peak surge: ${surge} (highest ADCIRC surge at the NOAA tide gauges)`);
    if (wind) impacts.push(`- Maximum wind speed: ${wind} (anywhere in the RICHAMP wind area)`);
    return {
      ready: true,
      runDir: ready,
      subject: subjectLine(runName, cycle),
      body: ['Hello all,', '',
             `The forecast results for ${w.body} are ready. You can find the dashboard files ` +
             'in the following directory on Unity:', '', ready, '']
            .concat(impacts.length ? ['Top-level impacts:'].concat(impacts, ['']) : [])
            .concat([REVIEW_MARK, '', CONFIG.signature, '',
                     '(This message was sent automatically when the forecast finished.)']).join('\n'),
    };
  }
  const subject = `RICHAMP Forecast Delayed - post-processing job ${job.ID} ended with ${job.state}`;
  const lines = [
    'Hello,',
    '',
    `The RICHAMP post-processing job on Unity ended with state ${job.state}` +
      (ready ? '.' : ' and did not report a run folder.') +
      ' The dashboard files may be missing or incomplete; please check it.',
    '',
    `Run folder:  ${ready || '(not reported)'}`,
    `Job ID:      ${job.ID}`,
    `State:       ${job.state}   (exit code ${job['Exit Code']})`,
    `Started:     ${job.Start}`,
    `Ended:       ${job.End}`,
    `Run time:    ${job.Elapsed}`,
    `Partition:   ${job.Partition}   nodes: ${job.Nodes}   (${job['Node List']})`,
    `Work dir:    ${job['Work dir']}`,
    '',
    'This message was sent automatically through Gmail from the Unity Slurm email.',
  ];
  return {ready: false, runDir: ready || '', subject, body: lines.join('\n')};
}

/** Send the summary of the latest Slurm email to yourself only. */
function testWithLatest() {
  // newest Slurm email whose job name passes CONFIG.nameContains (any state)
  const threads = GmailApp.search(CONFIG.searchQuery.replace(/newer_than:\S+/, ''), 0, 100);
  let job = null;
  for (const t of threads) {
    const msgs = t.getMessages();
    for (let i = msgs.length - 1; i >= 0 && !job; i--) {
      const j = parseSlurm(msgs[i]);
      if (!CONFIG.nameContains.length ||
          CONFIG.nameContains.some(s => j.Name.toLowerCase().includes(s.toLowerCase()))) job = j;
    }
    if (job) break;
  }
  if (!job) throw new Error('No matching Slurm email found in this mailbox.');
  const mail = compose(job);
  const body = reviewLine(mail, false);
  GmailApp.sendEmail(CONFIG.testRecipient, '[TEST] ' + mail.subject, body, {name: CONFIG.senderName});
  Logger.log(mail.subject + '\n\n' + body);
}

/** Start checking every CONFIG.minutes. Marks existing Slurm mail as already seen. */
function install() {
  uninstall();
  const props = PropertiesService.getScriptProperties();
  GmailApp.search(CONFIG.searchQuery, 0, 100).forEach(t =>
    t.getMessages().forEach(m => props.setProperty('done_' + m.getId(), String(Date.now()))));
  ScriptApp.newTrigger('relaySlurmEmails').timeBased().everyMinutes(CONFIG.minutes).create();
}

function uninstall() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'relaySlurmEmails')
    .forEach(t => ScriptApp.deleteTrigger(t));
}

/** Forget message IDs older than 7 days so the property store stays small. */
function cleanup(props) {
  const cutoff = Date.now() - 7 * 24 * 3600 * 1000;
  const all = props.getProperties();
  Object.keys(all).forEach(k => {
    if (/^(done|check|held|stop|send)_/.test(k) && Number(all[k]) < cutoff) props.deleteProperty(k);
  });
  Object.keys(all).filter(k => /^(subj|token)_/.test(k)).forEach(k => {   // text values go with their held_ key
    if (props.getProperty('held_' + k.replace(/^(subj|token)_/, '')) === null) props.deleteProperty(k);
  });
}
