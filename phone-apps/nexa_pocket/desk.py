"""What the lock screen may see and do of calls and alarms while the phone is
locked: a socket only this user can open ($XDG_RUNTIME_DIR/nexa-ring.sock).
nexa-remind answers there; the lock screen (tools-c/nexa-locker/desk.h) asks.

To the lock screen, a JSON line for each change:
  {"call": 0-3, "name", "number", "from", "ring": 0-2, "label", "say": n, "note"}
From it, a line for each tap: answer, end, stop, snooze, sos NUMBER."""
import fcntl
import json
import os
import socket
import sys

from gi.repository import GLib


def path():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent", "nexa-ring.sock")


class Desk:
    """do(words) for each line that comes in; push(state) to all who listen."""

    def __init__(self, do):
        self.do, self.guests, self.last = do, {}, None
        self.door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_NONBLOCK)
        try:
            os.unlink(path())
        except OSError:
            pass
        was = os.umask(0o177)
        try:
            self.door.bind(path())
            self.door.listen(4)
        except OSError as e:
            print(f"nexa-remind: the lock screen can't reach me: {e}", file=sys.stderr)
            return
        finally:
            os.umask(was)
        GLib.io_add_watch(self.door.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, self._knock)

    def _knock(self, *_a):
        try:
            s, _ = self.door.accept()
        except OSError:
            return True
        s.setblocking(False)
        self.guests[s] = b""
        GLib.io_add_watch(s.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, self._hear, s)
        if self.last:
            self._tell(s, self.last)
        return True

    def _gone(self, s):
        self.guests.pop(s, None)
        s.close()
        return False

    def _hear(self, _fd, _cond, s):
        if s not in self.guests:
            return False
        try:
            got = s.recv(512)
        except BlockingIOError:
            return True
        except OSError:
            got = b""
        if not got or len(self.guests[s]) > 2048:
            return self._gone(s)
        *lines, self.guests[s] = (self.guests[s] + got).split(b"\n")
        for line in lines:
            words = line.decode("ascii", "replace").split()
            if words:
                self.do(words)
        return True

    def _tell(self, s, line):
        try:
            return s.send(line) == len(line)
        except OSError:
            return False

    def push(self, state):
        line = (json.dumps(state) + "\n").encode()
        if line == self.last:
            return
        self.last = line
        for s in list(self.guests):
            if not self._tell(s, line):
                s.shutdown(socket.SHUT_RDWR)  # it reads too slowly; it comes back


def only():
    """False when another nexa-remind already runs: the lock is held until
    this one ends."""
    global _mine
    try:
        _mine = open(path() + ".lock", "w")
        fcntl.flock(_mine, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    except OSError:
        pass
    return True
