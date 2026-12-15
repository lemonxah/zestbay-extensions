import json
import os
import select
import signal
import socket
import sys
import tempfile
import time
import traceback

PROTOCOL = 1
SDK_VERSION = "1.0.0"


DIRECT = ("menu-item", "node-menu-item", "action")


class ZestBayError(Exception):
    pass


class Closed(Exception):
    pass


def item(id, label, enabled=True, icon=None):
    out = {"id": id, "label": label, "enabled": enabled}
    if icon:
        out["icon"] = icon
    return out


def check(id, label, checked, enabled=True):
    return {"id": id, "label": label, "kind": "check", "checked": bool(checked), "enabled": enabled}


def radio(id, label, group, checked, enabled=True):
    return {"id": id, "label": label, "kind": "radio", "group": group, "checked": bool(checked), "enabled": enabled}


def separator():
    return {"kind": "separator"}


def submenu(label, items, id="", enabled=True):
    return {"id": id, "label": label, "kind": "submenu", "items": list(items), "enabled": enabled}


def text(label):
    return {"id": "", "label": label, "enabled": False}


class Client:
    def __init__(self, path=None, timeout=10.0):
        self.path = path or os.environ.get("ZESTBAY_SOCKET") or default_socket()
        self.timeout = timeout
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.connect(self.path)
        except OSError as e:
            self.sock.close()
            raise Closed("could not reach ZestBay at {}: {}".format(self.path, e))
        self.buffer = b""
        self.events = []
        self.next_id = 1

    def fileno(self):
        return self.sock.fileno()

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def _send(self, message):
        data = (json.dumps(message, separators=(",", ":")) + "\n").encode()
        try:
            self.sock.sendall(data)
        except OSError as e:
            raise Closed("ZestBay closed the connection: {}".format(e))

    def _fill(self, timeout):
        ready, _, _ = select.select([self.sock], [], [], timeout)
        if not ready:
            return False
        try:
            chunk = self.sock.recv(65536)
        except OSError as e:
            raise Closed("ZestBay closed the connection: {}".format(e))
        if not chunk:
            raise Closed("ZestBay closed the connection")
        self.buffer += chunk
        return True

    def _pop_line(self):
        if b"\n" not in self.buffer:
            return None
        line, self.buffer = self.buffer.split(b"\n", 1)
        line = line.strip()
        if not line:
            return None
        try:
            return json.loads(line)
        except ValueError:
            return None

    def _read(self, timeout):
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            msg = self._pop_line()
            if msg is not None:
                return msg
            if b"\n" in self.buffer:
                continue
            left = None if deadline is None else max(0.0, deadline - time.monotonic())
            if not self._fill(left) and deadline is not None and time.monotonic() >= deadline:
                return None

    def call(self, cmd, **args):
        request_id = self.next_id
        self.next_id += 1
        message = dict(args)
        message["cmd"] = cmd
        message["id"] = request_id
        self._send(message)
        deadline = time.monotonic() + self.timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise ZestBayError("ZestBay did not answer {} in time".format(cmd))
            msg = self._read(left)
            if msg is None:
                continue
            if "event" in msg:
                self.events.append(msg)
                continue
            if msg.get("id") not in (None, request_id):
                continue
            if not msg.get("ok"):
                raise ZestBayError(msg.get("error") or "ZestBay refused {}".format(cmd))
            return msg.get("data")

    def next_event(self, timeout=None):
        if self.events:
            return self.events.pop(0)
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                return None
            msg = self._read(left)
            if msg is None:
                if deadline is not None and time.monotonic() >= deadline:
                    return None
                continue
            if "event" in msg:
                return msg


def _terminate(*_):
    raise SystemExit(0)


def default_socket():
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/{}".format(os.getuid())
    return os.path.join(runtime, "zestbay", "control.sock")


class Extension:
    def __init__(self, default_id, path=None):
        self.id = os.environ.get("ZESTBAY_EXTENSION") or default_id
        self.managed = "ZESTBAY_EXTENSION" in os.environ
        self.path = path
        self.client = None
        self.info = {}
        self.data_dir = os.environ.get("ZESTBAY_EXTENSION_DATA") or ""
        self._events = set()
        self._handlers = {}
        self._menu_handlers = {}
        self._action_handlers = {}
        self._node_handlers = {}
        self._timers = []
        self._menu = None
        self._inline = False
        self._node_menu = None
        self._actions = None
        self._ready = []
        self._stopping = False

    def log(self, *parts):
        print("{}:".format(self.id), *parts, file=sys.stderr, flush=True)

    def call(self, cmd, **args):
        if self.client is None:
            raise Closed("not connected")
        return self.client.call(cmd, **args)

    def try_call(self, cmd, **args):
        try:
            return self.call(cmd, **args)
        except ZestBayError as e:
            self.log(e)
            return None

    def has(self, feature):
        return feature in (self.info.get("features") or [])

    def notify(self, title, body=""):
        if self.has("notify"):
            return self.try_call("notify", title=title, body=body)
        self.log(title, body)
        return None

    def on(self, *names):
        def register(fn):
            for name in names:
                self._handlers.setdefault(name, []).append(fn)
                if name not in DIRECT:
                    self._events.add(name)
            return fn
        return register

    def on_menu(self, *ids, prefix=None):
        def register(fn):
            for i in ids:
                self._menu_handlers[i] = fn
            if prefix is not None:
                self._menu_handlers[(prefix,)] = fn
            return fn
        return register

    def on_action(self, *ids):
        def register(fn):
            for i in ids:
                self._action_handlers[i] = fn
            return fn
        return register

    def on_node_menu(self, *ids):
        def register(fn):
            for i in ids:
                self._node_handlers[i] = fn
            return fn
        return register

    def every(self, seconds, fn=None):
        def register(f):
            self._timers.append([float(seconds), time.monotonic() + float(seconds), f])
            return f
        return register(fn) if fn is not None else register

    def on_ready(self, fn):
        self._ready.append(fn)
        return fn

    def menu(self, items, inline=False):
        items = list(items)
        if items == self._menu and inline == self._inline:
            return
        self._menu = items
        self._inline = inline
        if self.client is not None:
            self.call("extension-menu", items=items, inline=inline)

    def node_menu(self, items):
        items = list(items)
        if items == self._node_menu:
            return
        self._node_menu = items
        if self.client is not None:
            self.call("extension-node-menu", items=items)

    def actions(self, actions):
        actions = [a if isinstance(a, dict) else {"id": a[0], "label": a[1]} for a in actions]
        if actions == self._actions:
            return
        self._actions = actions
        if self.client is not None:
            self.call("extension-actions", actions=actions)

    def settings_path(self, name="settings.json"):
        base = self.data_dir or os.path.dirname(os.path.abspath(sys.argv[0]))
        return os.path.join(base, name)

    def load_json(self, name="settings.json", default=None):
        path = self.settings_path(name)
        try:
            with open(path) as f:
                return json.load(f)
        except FileNotFoundError:
            return default
        except (OSError, ValueError) as e:
            self.log("could not read {}: {}".format(path, e))
            return default

    def save_json(self, data, name="settings.json"):
        path = self.settings_path(name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def stop(self):
        self._stopping = True

    def _connect(self):
        self.client = Client(self.path)
        self.info = self.client.call("hello", extension=self.id, protocol=PROTOCOL) or {}
        if not self.data_dir and self.info.get("data"):
            self.data_dir = self.info["data"]
        if self._actions is not None:
            self.call("extension-actions", actions=self._actions)
        if self._node_menu is not None:
            self.call("extension-node-menu", items=self._node_menu)
        if self._menu is not None:
            self.call("extension-menu", items=self._menu, inline=self._inline)
        if self._events:
            self.call("subscribe", events=sorted(self._events))

    def _guard(self, fn, *args):
        try:
            fn(*args)
        except (Closed, KeyboardInterrupt, SystemExit):
            raise
        except ZestBayError as e:
            self.log(e)
        except Exception:
            self.log("error in {}:\n{}".format(getattr(fn, "__name__", "handler"), traceback.format_exc().rstrip()))

    def _dispatch(self, event):
        name = event.get("event", "")
        if name == "menu-item":
            item_id = event.get("item", "")
            fn = self._menu_handlers.get(item_id)
            if fn is None:
                for key, handler in self._menu_handlers.items():
                    if isinstance(key, tuple) and item_id.startswith(key[0]):
                        fn = handler
                        break
            if fn is not None:
                self._guard(fn, event)
        elif name == "action":
            fn = self._action_handlers.get(event.get("action", ""))
            if fn is not None:
                self._guard(fn, event)
        elif name == "node-menu-item":
            fn = self._node_handlers.get(event.get("item", ""))
            if fn is not None:
                self._guard(fn, event)
        keys = [name] if name in DIRECT else [name, name.split("-", 1)[0]]
        for key in keys:
            for fn in self._handlers.get(key, []):
                self._guard(fn, event)

    def _next_timer(self):
        if not self._timers:
            return None
        return max(0.0, min(t[1] for t in self._timers) - time.monotonic())

    def _run_timers(self):
        now = time.monotonic()
        for timer in self._timers:
            if timer[1] <= now:
                timer[1] = now + timer[0]
                self._guard(timer[2])

    def run(self):
        signal.signal(signal.SIGTERM, _terminate)
        if not self.managed and not os.environ.get("ZESTBAY_SOCKET") and self.path is None:
            self.log("not started by ZestBay; connecting to", default_socket())
        try:
            self._connect()
        except Closed as e:
            self.log(e)
            return 3
        except ZestBayError as e:
            self.log(e)
            return 1
        try:
            for fn in self._ready:
                self._guard(fn)
            while not self._stopping:
                wait = self._next_timer()
                wait = 1.0 if wait is None else min(wait, 1.0)
                event = self.client.next_event(wait)
                if event is not None:
                    self._dispatch(event)
                self._run_timers()
        except Closed:
            return 0
        except (KeyboardInterrupt, SystemExit):
            return 0
        finally:
            if self.client is not None:
                self.client.close()
        return 0
