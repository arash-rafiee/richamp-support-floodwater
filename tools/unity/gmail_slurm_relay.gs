/**
 * Gmail -> custom email relay for Unity Slurm notifications (Google Apps Script).
 *
 * Every few minutes it looks for new Slurm emails from jobs@unity.rc.umass.edu
 * in this Gmail account, reads the job details from the body, and sends a
 * customised email to the recipients below. It runs on Google's servers, so it
 * works even when Unity cannot send mail, and the mail goes out from your own
 * account (signed by Google).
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
  recipients: ['arash_rafiee@uri.edu'],        // "Forecast Ready" email; add colleagues here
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
  // "RICHAMP Check Graphs" emails from Unity: their attachments are saved to Google Drive in
  // <checkFolder>/<run folder name>/ (zip attachments are unpacked into a subfolder of the same name).
  checkQuery: 'from:arash_rafiee_uri_edu@unity.rc.umass.edu subject:"RICHAMP Check Graphs" ' +
              'has:attachment newer_than:2d in:anywhere',
  checkFolder: 'RICHAMP Check Graphs',
};

const FIELDS = ['ID', 'Name', 'Partition', 'Nodes', 'Start', 'End', 'Elapsed',
                'Exit Code', 'Exit state', 'Node List', 'Work dir', 'Std out',
                'Maximum memory usage per node', 'Comment'];

/** Main entry point, run by the time trigger. */
function relaySlurmEmails() {
  const props = PropertiesService.getScriptProperties();
  const threads = GmailApp.search(CONFIG.searchQuery, 0, 50);
  threads.forEach(thread => {
    thread.getMessages().forEach(msg => {
      const key = 'done_' + msg.getId();
      if (props.getProperty(key)) return;
      props.setProperty(key, String(Date.now()));   // mark first: never send twice
      const job = parseSlurm(msg);
      if (!wanted(job)) return;
      const mail = compose(job);
      const to = mail.ready ? CONFIG.recipients : CONFIG.failureRecipients;
      GmailApp.sendEmail(to.join(','), mail.subject, mail.body, {name: CONFIG.senderName});
    });
  });
  try {
    saveCheckGraphs(props);
  } catch (e) {
    console.error('saveCheckGraphs: ' + e);   // never stops the relay above
  }
  cleanup(props);
}

/**
 * Save the attachments of new "RICHAMP Check Graphs" emails to Google Drive:
 * <CONFIG.checkFolder>/<run folder name>/, e.g. RICHAMP Check Graphs/GFS_20261123_18Z/.
 * The run folder name comes from the "Run folder: <path>" line of the email (tools/unity/check_email.py).
 * A .zip attachment (e.g. wind_graphs.zip) is unpacked into a subfolder named after it (wind_graphs/).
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
      msg.getAttachments().forEach(att => {
        const name = att.getName();
        if (/\.zip$/i.test(name)) {
          const into = subfolder(folder, name.replace(/\.zip$/i, ''));
          Utilities.unzip(att.copyBlob().setContentType('application/zip'))
            .forEach(b => into.createFile(b.setName(b.getName().split('/').pop())));
        } else {
          folder.createFile(att.copyBlob().setName(name));
        }
      });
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
 * Job finished and reported its run folder -> the same "Forecast Ready" email as Unity sends,
 * marked as the Gmail backup copy (mail.ready = true, goes to CONFIG.recipients).
 * Otherwise -> "Forecast Delayed" with the job details (goes to CONFIG.failureRecipients).
 */
function compose(job) {
  const ok = job.state === 'COMPLETED' && /^0(:0)?$/.test(job['Exit Code'] || '0');
  const ready = (job.Comment.match(/Files ready at:\s*(\S+)/) || [])[1];
  if (ok && ready) {
    const w = describeRun(ready.replace(/\/+$/, '').split('/').pop());
    return {
      ready: true,
      subject: `RICHAMP Forecast Ready - ${w.subject}`,
      body: ['Hello all,', '',
             `The forecast results for ${w.body} are ready. You can find the dashboard files ` +
             'in the following directory on Unity:', '', ready, '', CONFIG.signature, '',
             '(This message was sent automatically when the forecast finished.)',
             '(Backup copy sent through Gmail.)'].join('\n'),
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
  return {ready: false, subject, body: lines.join('\n')};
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
  GmailApp.sendEmail(CONFIG.testRecipient, '[TEST] ' + mail.subject, mail.body,
                     {name: CONFIG.senderName});
  Logger.log(mail.subject + '\n\n' + mail.body);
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
    if ((k.startsWith('done_') || k.startsWith('check_')) && Number(all[k]) < cutoff) props.deleteProperty(k);
  });
}
