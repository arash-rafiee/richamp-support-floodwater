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
 *   4. Choose function "install" -> Run. From then on it checks every 5 minutes.
 *   To stop: run "uninstall".
 *
 * Jobs must have Slurm mail turned on, e.g. in the run script:
 *   #SBATCH --mail-type=END,FAIL
 *   #SBATCH --mail-user=arash_rafiee@uri.edu
 */

const CONFIG = {
  recipients: ['arash_rafiee@uri.edu'],        // add colleagues here
  testRecipient: 'arash_rafiee@uri.edu',       // used by testWithLatest()
  senderName: 'RICHAMP Unity notifier (Gmail backup)',
  subjectPrefix: 'RICHAMP post-processing',
  // Relay only these final states; [] relays everything (including "Began" mails).
  states: ['COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED', 'OUT_OF_MEMORY', 'NODE_FAIL'],
  // Relay only jobs whose name contains one of these (case-insensitive); [] = all jobs.
  // 'pst_init' = the pipeline's post-processing job (richamp_scale_and_subset_post_init.scr).
  nameContains: ['pst_init'],
  searchQuery: 'from:jobs@unity.rc.umass.edu newer_than:2d',
  minutes: 5,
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
      GmailApp.sendEmail(CONFIG.recipients.join(','), mail.subject, mail.body,
                         {name: CONFIG.senderName});
    });
  });
  cleanup(props);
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

/** Edit this to change the text of the email your recipients get. */
function compose(job) {
  const ok = job.state === 'COMPLETED' && /^0(:0)?$/.test(job['Exit Code'] || '0');
  const subject = `${CONFIG.subjectPrefix} ${ok ? 'finished' : job.state} (job ${job.ID})`;
  const ready = (job.Comment.match(/Files ready at:\s*(\S+)/) || [])[1];
  const lines = [
    'Hello,',
    '',
    ok ? 'The RICHAMP post-processing job on Unity finished successfully.'
       : `The RICHAMP post-processing job on Unity ended with state ${job.state}. ` +
         'The run files may be missing or incomplete; please check it.',
    '',
    `Run folder:  ${ready || '(not reported; the job may have stopped before copying the files)'}`,
    `Job ID:      ${job.ID}`,
    `State:       ${job.state}   (exit code ${job['Exit Code']})`,
    `Started:     ${job.Start}`,
    `Ended:       ${job.End}`,
    `Run time:    ${job.Elapsed}`,
    `Partition:   ${job.Partition}   nodes: ${job.Nodes}   (${job['Node List']})`,
    `Work dir:    ${job['Work dir']}`,
    '',
    'This is the Gmail backup notification, made automatically from the Unity Slurm email.',
  ];
  return {subject, body: lines.join('\n')};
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
    if (k.startsWith('done_') && Number(all[k]) < cutoff) props.deleteProperty(k);
  });
}
