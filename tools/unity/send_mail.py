#!/usr/bin/env python3
"""Send an email with your own subject and message from Unity.

Default (no account, no password): the mail is handed straight to the
recipient's mail server (for uri.edu that is Proofpoint, found from DNS MX
records), from <your Unity user>@unity.rc.umass.edu. Unity's public IP
resolves back to unity.rc.umass.edu, which helps it pass spam checks.

Optional: if ~/.config/send_mail.ini exists (chmod 600), it sends through that
SMTP account instead:
    [smtp]
    user = your_account@gmail.com
    app_password = abcdabcdabcdabcd
    to = arash_rafiee@uri.edu

Usage:
    send_mail.py -s "Forecast 12Z done" -m "Max surge at Providence 1.2 m"
    tail -20 run.log | send_mail.py -s "ADCIRC log"        # message from stdin
    send_mail.py -s "Plots" -m "See attached" -a fig1.png -a stats.csv
    send_mail.py -s "Run done" -m "..." -t a@uri.edu,b@uri.edu -t c@umass.edu
"""
import argparse
import configparser
import getpass
import mimetypes
import os
import smtplib
import socket
import stat
import subprocess
import sys
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

CONFIG = os.path.expanduser("~/.config/send_mail.ini")
DEFAULT_TO = "arash_rafiee@uri.edu"
SENDER_DOMAIN = "unity.rc.umass.edu"
# Seconds to wait on each mail-server reply (was 30 s).
SMTP_TIMEOUT = 180
# Stop trying further mail servers once this many seconds have gone by, so a slow send does not
# hold up the forecast post-processing for long.
SEND_BUDGET = 400


class SMTP4(smtplib.SMTP):
    """smtplib.SMTP over IPv4 only (the compute nodes' IPv6 route out is not to be relied on)."""

    def _get_socket(self, host, port, timeout):
        err = None
        for family, kind, proto, _, addr in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(timeout)
                if self.source_address:
                    sock.bind(self.source_address)
                sock.connect(addr)
                return sock
            except OSError as e:
                err = e
                sock.close()
        raise err or OSError(f"no IPv4 address for {host}")


def mx_hosts(domain):
    """Mail servers for a domain, best first, using 'host', 'dig' or 'nslookup' (whichever exists).

    They run without LD_LIBRARY_PATH: in the post-processing job the loaded modules (GCCcore 11.2.0)
    put an old libstdc++ first, and all three tools then crash ("GLIBCXX_3.4.30 not found"). With no
    mail servers found, the email went to the bare domain (the uri.edu web server) and timed out.
    """
    env = {k: v for k, v in os.environ.items() if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD")}
    recs = []
    for cmd in (["host", "-t", "mx", domain], ["dig", "+short", "mx", domain],
                ["nslookup", "-type=mx", domain]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, env=env).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in out.splitlines():
            if "mail is handled by" in line:                       # host
                pref, host = line.split("handled by", 1)[1].split()[:2]
            elif "mail exchanger =" in line:                       # nslookup
                pref, host = line.split("mail exchanger =", 1)[1].split()[:2]
            elif cmd[0] == "dig" and len(line.split()) == 2:       # dig: "10 mx.example.com."
                pref, host = line.split()
            else:
                continue
            if pref.isdigit():
                recs.append((int(pref), host.rstrip(".")))
        if recs:
            break
    return [h for _, h in sorted(recs)] or [domain]


def send_direct(msg, recipients):
    """Deliver to each recipient domain's own mail server. Returns {domain: host or error}."""
    by_domain = {}
    for r in recipients:
        by_domain.setdefault(r.rsplit("@", 1)[1].lower(), []).append(r)
    result = {}
    for domain, rcpts in by_domain.items():
        last = None
        start = time.monotonic()
        for host in mx_hosts(domain):
            if last is not None and time.monotonic() - start > SEND_BUDGET:
                break
            try:
                with SMTP4(host, 25, local_hostname=SENDER_DOMAIN, timeout=SMTP_TIMEOUT) as s:
                    s.ehlo()
                    if s.has_extn("starttls"):
                        s.starttls()
                        s.ehlo()
                    s.send_message(msg, to_addrs=rcpts)
                result[domain] = f"ok via {host}"
                break
            except (OSError, smtplib.SMTPException) as e:
                last = e
        else:
            result[domain] = f"FAILED: {last}"
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-s", "--subject", required=True, help="email subject")
    p.add_argument("-m", "--message", help="email body (read from stdin if left out)")
    p.add_argument("-t", "--to", action="append",
                   help=f"recipient(s); repeat -t or separate with commas (default {DEFAULT_TO})")
    p.add_argument("-a", "--attach", action="append", default=[], help="file to attach (repeatable)")
    args = p.parse_args()

    cfg = None
    if os.path.exists(CONFIG):
        if os.stat(CONFIG).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            sys.exit(f"{CONFIG} is readable by others; run: chmod 600 {CONFIG}")
        cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        cp.read(CONFIG)
        cfg = cp["smtp"]

    to_raw = args.to or [(cfg.get("to") if cfg else None) or DEFAULT_TO]
    recipients = [a.strip() for t in to_raw for a in t.split(",") if a.strip()]
    bad = [a for a in recipients if "@" not in a]
    if bad:
        sys.exit(f"Not an email address: {', '.join(bad)}")
    to = ", ".join(recipients)
    sender = cfg["user"] if cfg else f"{getpass.getuser()}@{SENDER_DOMAIN}"
    body = args.message if args.message is not None else ("" if sys.stdin.isatty() else sys.stdin.read())

    msg = EmailMessage()
    msg["Subject"] = args.subject
    msg["From"] = f"Unity ({getpass.getuser()}) <{sender}>"
    msg["To"] = to
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=SENDER_DOMAIN)
    msg.set_content(body)
    for path in args.attach:
        ctype, _ = mimetypes.guess_type(path)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        with open(path, "rb") as f:
            msg.add_attachment(f.read(), maintype=maintype, subtype=subtype, filename=os.path.basename(path))

    if cfg:
        with SMTP4(cfg.get("host", "smtp.gmail.com"), cfg.getint("port", 587), timeout=SMTP_TIMEOUT) as s:
            s.starttls()
            s.login(cfg["user"], cfg["app_password"].replace(" ", ""))
            s.send_message(msg, to_addrs=recipients)
        print(f"Sent '{args.subject}' to {to} via {cfg.get('host', 'smtp.gmail.com')}")
    else:
        result = send_direct(msg, recipients)
        for domain, status in result.items():
            print(f"{domain}: {status}")
        if any(s.startswith("FAILED") for s in result.values()):
            sys.exit(1)
        print(f"Sent '{args.subject}' to {to}")


if __name__ == "__main__":
    main()
