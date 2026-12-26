"""What Mail's window tests share (headless.py on a PC, phone.py on a phone):
the test mail, Mail started through nexa-run, what it says it shows and
what it is told (MAIL_TEST), and what the server itself says."""
import email.utils
import json
import os
import subprocess
import sys
import time

OUT = os.environ.get("OUT", "/tmp")
SMOKE = bool(os.environ.get("SMOKE"))
HOME = os.environ["HOME"]
T = "/tmp/mt"
STATE, CMD = os.path.join(T, "state.json"), os.path.join(T, "cmd")
MAILDIR = "/tmp/mailhome/ama@test.local/Maildir"
CA = "/tmp/tls/ca.pem"
fails = 0
proc = None


def check(ok, what, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + what + ("" if ok or not detail else f"  ({detail})"), flush=True)
    fails += not ok


def state():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def wait(cond, secs=15.0):
    end = time.time() + secs
    while time.time() < end:
        try:
            if cond(state()):
                return True
        except (KeyError, TypeError, IndexError):
            pass
        time.sleep(0.05)
    return False


def send(*lines):
    with open(CMD, "w") as f:
        for line in lines:
            f.write(line + "\n")
    time.sleep(0.25)


def shot(name):
    time.sleep(0.6)
    subprocess.run(["grim", os.path.join(OUT, name)], check=False)


def imap(cmd, folder=""):
    """What the server itself says (curl, as a second opinion): every line
    it sent, from curl -v, since curl leaves some answers (UID FETCH) out
    of its output."""
    r = subprocess.run(["curl", "-sv", "--cacert", CA, "-u", "ama@test.local:hunter2", f"imaps://localhost:993/{folder}", "-X", cmd],
                       capture_output=True, text=True)
    return r.stdout + "".join(l[2:] + "\n" for l in r.stderr.splitlines() if l.startswith("< "))


def seed(n, frm, subject, body, extra=""):
    os.makedirs(os.path.join(MAILDIR, "new"), exist_ok=True)
    date = email.utils.formatdate(time.time() - (10 - n) * 3600, localtime=False)
    msg = f"From: {frm}\r\nTo: Ama <ama@test.local>\r\n{extra}Subject: {subject}\r\nDate: {date}\r\nMessage-ID: <m{n}@test.local>\r\n{body}"
    with open(os.path.join(MAILDIR, "new", f"{1700000000 + n}.{n}.seed"), "w") as f:
        f.write(msg)


def seed_all():
    seed(1, "Kofi Mensah <kofi@test.local>", "Lunch on Friday?", "\r\nAre you free for lunch on Friday? There's a new place near the office.\r\n\r\nKofi\r\n")
    seed(2, "Shop <deals@shop.example>", "Big sale this week",
         "MIME-Version: 1.0\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<html><head><style>p{color:red}</style>"
         "<script>alert('x')</script></head><body><p>Big sale &amp; free delivery</p>"
         "<img src=\"https://track.shop.example/open.gif?u=ama\" width=1 height=1><a href=\"https://shop.example/sale\">See the deals</a></body></html>\r\n")
    seed(3, "Accounts <billing@test.local>", "Your invoice for October",
         "MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=\"b1\"\r\n\r\n--b1\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
         "Your invoice is attached.\r\n--b1\r\nContent-Type: application/pdf; name=\"invoice.pdf\"\r\nContent-Disposition: attachment; "
         "filename=\"invoice.pdf\"\r\nContent-Transfer-Encoding: base64\r\n\r\nJVBERi0xLjQKJcOkw7zDtsOfCg==\r\n--b1--\r\n")
    seed(4, "Abena <abena@test.local>", "Trip photos", "\r\nI'll send the photos tonight.\r\n",
         "Cc: Kofi <kofi@test.local>, Yaw <yaw@test.local>\r\n")
    seed(5, "Café Ghana <info@cafe.example>", "=?ISO-8859-1?Q?Caf=E9_opening?=", "Content-Type: text/plain; charset=iso-8859-1\r\n\r\nWe open on Monday. Bienvenue \xe0 tous.\r\n")
    os.system(f"chown -R vmail:vmail /tmp/mailhome")


def start():
    global proc
    if os.path.exists(STATE):
        os.remove(STATE)
    proc = subprocess.Popen(["nexa-run", "mail"], env=dict(os.environ, MAIL_TEST=T, MAIL_CA_FILE=CA), stderr=open("/tmp/mail.err", "a"))
    return wait(lambda s: s.get("page"), 15)


def signals():
    """Every Signal so far (Nexa Signals' history: newest first)."""
    r = subprocess.run(["nexa-signalctl", "history"], capture_output=True, text=True)
    try:
        items = json.loads(r.stdout)["data"][0]
    except (ValueError, KeyError, IndexError):
        return []
    return [{k: i[k]["data"] for k in ("id", "app-name", "summary", "body")} for i in items]


class Other:
    """Another Mail started for one thing (a link, --write, --search), with
    its own test folder."""
    def __init__(self, name, *args):
        self.dir = os.path.join("/tmp", "mt-" + name)
        os.makedirs(self.dir, exist_ok=True)
        if not os.path.exists(os.path.join(self.dir, "cmd")):
            os.mkfifo(os.path.join(self.dir, "cmd"))
        self.proc = subprocess.Popen(["nexa-run", "mail", *args], env=dict(os.environ, MAIL_TEST=self.dir, MAIL_CA_FILE=CA),
                                     stderr=open("/tmp/mail.err", "a"))

    def state(self):
        try:
            return json.load(open(os.path.join(self.dir, "state.json")))
        except (OSError, ValueError):
            return {}

    def wait(self, cond, secs=15.0):
        end = time.time() + secs
        while time.time() < end:
            try:
                if cond(self.state()):
                    return True
            except (KeyError, TypeError, IndexError):
                pass
            time.sleep(0.05)
        return False

    def send(self, *lines):
        with open(os.path.join(self.dir, "cmd"), "w") as f:
            for line in lines:
                f.write(line + "\n")
        time.sleep(0.25)

    def ended(self, secs=15):
        try:
            return self.proc.wait(secs) == 0
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            return False


def stop():
    proc.terminate()
    proc.wait(5)


os.makedirs(T, exist_ok=True)
if not os.path.exists(CMD):
    os.mkfifo(CMD)
