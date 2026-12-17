import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sdk", "python"))

import zestbay_ext


class Fake:
    def __init__(self, folder, handlers, ext_id, data=None, extra_env=None):
        self.dir = tempfile.mkdtemp(prefix="zbtest-")
        self.path = os.path.join(self.dir, "s.sock")
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.path)
        self.server.listen(1)
        self.server.settimeout(10)
        self.data = data or os.path.join(self.dir, "data")
        os.makedirs(self.data, exist_ok=True)
        env = dict(os.environ, ZESTBAY_SOCKET=self.path, ZESTBAY_EXTENSION=ext_id, ZESTBAY_EXTENSION_DATA=self.data)
        env.update(extra_env or {})
        self.proc = subprocess.Popen([sys.executable, "main.py"], cwd=folder, env=env)
        self.conn, _ = self.server.accept()
        self.conn.settimeout(10)
        self.file = self.conn.makefile("rwb")
        self.handlers = handlers
        self.log = []

    def send(self, message):
        self.file.write((json.dumps(message) + "\n").encode())
        self.file.flush()

    def until(self, pred, limit=80):
        for _ in range(limit):
            line = self.file.readline()
            if not line:
                raise AssertionError("the extension closed the connection; last requests: {}".format(self.log[-3:]))
            req = json.loads(line)
            self.log.append(req)
            handler = self.handlers.get(req["cmd"])
            result = handler(req) if handler else ({"features": ["notify"]} if req["cmd"] == "hello" else {})
            if isinstance(result, Exception):
                self.send({"id": req.get("id"), "ok": False, "error": str(result)})
            else:
                self.send({"id": req.get("id"), "ok": True, "data": result})
            if pred(req):
                return req
        raise AssertionError("never happened; last requests: {}".format(self.log[-3:]))

    def menu(self):
        return self.until(lambda r: r["cmd"] == "extension-menu")["items"]

    def close(self):
        self.conn.shutdown(socket.SHUT_RDWR)
        self.file.close()
        self.conn.close()
        self.server.close()
        code = self.proc.wait(timeout=5)
        shutil.rmtree(self.dir)
        return code


def ext_dir(name):
    return os.path.join(ROOT, "extensions", name)


class SdkTest(unittest.TestCase):
    def serve(self, script):
        tmp = tempfile.mkdtemp(prefix="zbsdk-")
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(os.path.join(ROOT, "sdk", "python", "zestbay_ext.py"), tmp)
        with open(os.path.join(tmp, "main.py"), "w") as f:
            f.write(script)
        return tmp

    def test_replies_are_matched_by_id_and_events_are_kept(self):
        folder = self.serve(
            "import sys\n"
            "from zestbay_ext import Extension, ZestBayError\n"
            "ext = Extension('t')\n"
            "seen = []\n"
            "@ext.on('node-added')\n"
            "def added(e):\n"
            "    seen.append(e['node'])\n"
            "    ext.menu([{'id': str(seen)}])\n"
            "@ext.on_action('boom')\n"
            "def boom(e):\n"
            "    raise ValueError('handler failed')\n"
            "@ext.on_action('bad')\n"
            "def bad(e):\n"
            "    try:\n"
            "        ext.call('nope')\n"
            "    except ZestBayError as err:\n"
            "        ext.menu([{'id': 'error: ' + str(err)}])\n"
            "sys.exit(ext.run())\n"
        )
        fz = Fake(folder, {"nope": lambda r: RuntimeError("no such thing")}, "t")
        hello = fz.until(lambda r: r["cmd"] == "hello")
        self.assertEqual(hello["extension"], "t")
        self.assertIsInstance(hello["id"], int)
        sub = fz.until(lambda r: r["cmd"] == "subscribe")
        self.assertEqual(sub["events"], ["node-added"])
        fz.send({"event": "node-added", "node": 1})
        self.assertEqual(fz.menu(), [{"id": "[1]"}])
        fz.send({"event": "action", "action": "boom"})
        fz.send({"event": "node-added", "node": 2})
        self.assertEqual(fz.menu(), [{"id": "[1, 2]"}])
        fz.send({"event": "action", "action": "bad"})
        self.assertEqual(fz.menu(), [{"id": "error: no such thing"}])
        self.assertEqual(fz.close(), 0)

    def test_menu_is_only_sent_when_it_changes(self):
        folder = self.serve(
            "import sys\n"
            "from zestbay_ext import Extension, item\n"
            "ext = Extension('t')\n"
            "@ext.on_action('same')\n"
            "def same(e):\n"
            "    ext.menu([item('a', 'A')])\n"
            "    ext.call('status')\n"
            "ext.on_ready(lambda: ext.menu([item('a', 'A')]))\n"
            "sys.exit(ext.run())\n"
        )
        fz = Fake(folder, {}, "t")
        fz.menu()
        fz.send({"event": "action", "action": "same"})
        fz.until(lambda r: r["cmd"] == "status")
        self.assertEqual([r["cmd"] for r in fz.log].count("extension-menu"), 1)
        self.assertEqual(fz.close(), 0)

    def test_settings_are_written_atomically(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        os.environ["ZESTBAY_EXTENSION_DATA"] = tmp
        try:
            ext = zestbay_ext.Extension("t")
            ext.save_json({"a": 1})
            self.assertEqual(ext.load_json(), {"a": 1})
            self.assertEqual(os.listdir(tmp), ["settings.json"])
            self.assertEqual(ext.load_json("missing.json", 7), 7)
        finally:
            del os.environ["ZESTBAY_EXTENSION_DATA"]

    def test_unreachable_socket_exits_with_three(self):
        folder = self.serve("import sys\nfrom zestbay_ext import Extension\nsys.exit(Extension('t').run())\n")
        env = dict(os.environ, ZESTBAY_SOCKET=os.path.join(folder, "missing.sock"))
        code = subprocess.run([sys.executable, "main.py"], cwd=folder, env=env, stderr=subprocess.DEVNULL).returncode
        self.assertEqual(code, 3)


class ChainSwitcherTest(unittest.TestCase):
    def test_switches_chains(self):
        subs = [
            {"id": "sg-a", "name": "Music", "parent": None, "bypassed": False},
            {"id": "sg-b", "name": "Movie", "parent": None, "bypassed": False},
            {"id": "sg-c", "name": "Voice", "parent": None, "bypassed": False},
            {"id": "sg-n", "name": "Inner", "parent": "Music", "bypassed": False},
        ]

        def bypass(r):
            for s in subs:
                if s["id"] == r["subgraph"]:
                    s["bypassed"] = r["state"] == "on"
            return {}

        fz = Fake(ext_dir("chain-switcher"), {"subgraphs": lambda r: [dict(s) for s in subs], "subgraph-bypass": bypass}, "chain-switcher")
        menu = fz.menu()
        self.assertEqual([i.get("label") for i in menu][:4], ["None (all bypassed)", "Music", "Movie", "Voice"])
        self.assertFalse(any(i.get("checked") for i in menu))
        self.assertEqual([r["cmd"] for r in fz.log[:4]], ["hello", "extension-actions", "extension-node-menu", "subscribe"])
        fz.send({"event": "menu-item", "item": "chain:sg-b"})
        menu = fz.menu()
        self.assertEqual({s["id"]: s["bypassed"] for s in subs}, {"sg-a": True, "sg-b": False, "sg-c": True, "sg-n": False})
        self.assertEqual([i["checked"] for i in menu[:4]], [False, False, True, False])
        fz.send({"event": "action", "action": "next"})
        fz.menu()
        self.assertFalse(subs[2]["bypassed"])
        self.assertTrue(subs[1]["bypassed"])
        fz.send({"event": "node-menu-item", "item": "activate", "kind": "subgraph", "subgraph": {"id": "sg-n", "parent": "Music"}})
        fz.send({"event": "node-menu-item", "item": "activate", "kind": "subgraph", "subgraph": {"id": "sg-a", "parent": None}})
        fz.menu()
        self.assertEqual([s["bypassed"] for s in subs[:3]], [False, True, True])
        fz.send({"event": "action", "action": "off"})
        fz.menu()
        self.assertTrue(all(s["bypassed"] for s in subs[:3]))
        self.assertEqual(fz.close(), 0)

    def test_groups_mode(self):
        subs = [
            {"id": "ga", "name": "Listen", "parent": None, "bypassed": False},
            {"id": "a0", "name": "Comp", "parent": "Listen", "bypassed": False},
            {"id": "a1", "name": "Clean", "parent": "Listen", "bypassed": False},
            {"id": "gb", "name": "Input", "parent": None, "bypassed": False},
            {"id": "b0", "name": "Denoise", "parent": "Input", "bypassed": True},
            {"id": "gc", "name": "Output", "parent": None, "bypassed": False},
        ]
        state = {s["id"]: s for s in subs}

        def bypass(r):
            state[r["subgraph"]]["bypassed"] = r["state"] == "on"
            return {}

        handlers = {"subgraphs": lambda r: [dict(s) for s in subs], "subgraph-bypass": bypass}
        fz = Fake(ext_dir("chain-switcher"), handlers, "chain-switcher")
        menu = fz.menu()
        self.assertEqual(menu[-1], {"id": "mode-groups", "label": "Groups mode", "kind": "check", "checked": False, "enabled": True})
        fz.send({"event": "menu-item", "item": "mode-groups"})
        menu = fz.menu()
        with open(os.path.join(fz.data, "settings.json")) as f:
            self.assertEqual(json.load(f), {"groups": True, "inactive": "bypass"})
        self.assertEqual([i["label"] for i in menu[:3]], ["Listen: Mixed", "Input: None", "Output"])
        self.assertEqual(menu[2]["kind"], "check")
        self.assertEqual([i.get("label") for i in menu[0]["items"]], ["Enabled", None, "None", "Comp", "Clean"])
        actions = [r for r in fz.log if r["cmd"] == "extension-actions"][-1]["actions"]
        self.assertEqual([a["id"] for a in actions], ["group-on:ga", "group-next:ga", "group-previous:ga", "group-on:gb", "group-next:gb", "group-previous:gb", "group-on:gc"])
        self.assertEqual([r["items"][0]["id"] for r in fz.log if r["cmd"] == "extension-node-menu"][-1], "select")
        fz.send({"event": "menu-item", "item": "group-pick:a0"})
        menu = fz.menu()
        self.assertEqual((state["a0"]["bypassed"], state["a1"]["bypassed"]), (False, True))
        self.assertEqual(menu[0]["label"], "Listen: Comp")
        fz.send({"event": "menu-item", "item": "group-on:ga"})
        menu = fz.menu()
        self.assertTrue(state["ga"]["bypassed"])
        self.assertEqual((state["a0"]["bypassed"], state["a1"]["bypassed"]), (False, True))
        self.assertEqual(menu[0]["label"], "Listen: Comp (off)")
        fz.send({"event": "action", "action": "group-next:ga"})
        fz.menu()
        self.assertEqual((state["a0"]["bypassed"], state["a1"]["bypassed"]), (True, False))
        fz.send({"event": "menu-item", "item": "group-none:ga"})
        fz.menu()
        self.assertTrue(state["a0"]["bypassed"] and state["a1"]["bypassed"])
        fz.send({"event": "node-menu-item", "item": "select", "kind": "subgraph", "subgraph": {"id": "b0", "parent": "Input"}})
        menu = fz.menu()
        self.assertFalse(state["b0"]["bypassed"])
        self.assertEqual(menu[1]["label"], "Input: Denoise")
        fz.send({"event": "action", "action": "group-on:gc"})
        fz.menu()
        self.assertTrue(state["gc"]["bypassed"])
        self.assertFalse(state["gb"]["bypassed"])
        self.assertEqual(fz.close(), 0)


    def test_inactive_chains_can_be_switched_off(self):
        subs = [
            {"id": "ga", "name": "Listen", "parent": None, "bypassed": False, "off": False},
            {"id": "a0", "name": "Comp", "parent": "Listen", "bypassed": False, "off": False},
            {"id": "a1", "name": "Clean", "parent": "Listen", "bypassed": True, "off": False},
            {"id": "a2", "name": "Deep", "parent": "Clean", "bypassed": True, "off": False},
            {"id": "gb", "name": "Input", "parent": None, "bypassed": False, "off": False},
        ]
        state = {s["id"]: s for s in subs}

        def setter(name):
            def handle(r):
                state[r["subgraph"]][name] = r["state"] == "on"
                return {}
            return handle

        handlers = {"subgraphs": lambda r: [dict(s) for s in subs], "subgraph-bypass": setter("bypassed"), "subgraph-off": setter("off")}
        fz = Fake(ext_dir("chain-switcher"), handlers, "chain-switcher")
        menu = fz.menu()
        self.assertEqual(menu[-1]["label"], "Inactive chains")
        self.assertEqual([i["checked"] for i in menu[-1]["items"]], [True, False])
        fz.send({"event": "menu-item", "item": "mode-groups"})
        fz.menu()
        fz.send({"event": "menu-item", "item": "inactive:off"})
        menu = fz.menu()
        with open(os.path.join(fz.data, "settings.json")) as f:
            self.assertEqual(json.load(f), {"groups": True, "inactive": "off"})
        self.assertEqual({k: (s["bypassed"], s["off"]) for k, s in state.items()},
                         {"ga": (False, False), "a0": (False, False), "a1": (False, True), "a2": (True, False), "gb": (False, False)})
        self.assertEqual(menu[0]["label"], "Listen: Comp")
        self.assertEqual([i["checked"] for i in menu[-1]["items"]], [False, True])
        fz.send({"event": "menu-item", "item": "group-pick:a1"})
        fz.menu()
        self.assertEqual((state["a0"]["off"], state["a1"]["off"]), (True, False))
        self.assertFalse(state["a0"]["bypassed"] or state["a1"]["bypassed"])
        fz.send({"event": "menu-item", "item": "group-on:gb"})
        menu = fz.menu()
        self.assertTrue(state["gb"]["off"] and not state["gb"]["bypassed"])
        self.assertEqual((menu[1]["label"], menu[1]["checked"]), ("Input", False))
        fz.send({"event": "menu-item", "item": "inactive:bypass"})
        fz.menu()
        self.assertEqual({k: (s["bypassed"], s["off"]) for k, s in state.items()},
                         {"ga": (False, False), "a0": (True, False), "a1": (False, False), "a2": (True, False), "gb": (True, False)})
        self.assertEqual(fz.close(), 0)

    def test_off_is_not_offered_by_an_older_zestbay(self):
        subs = [{"id": "sg-a", "name": "Music", "parent": None, "bypassed": False}]
        fz = Fake(ext_dir("chain-switcher"), {"subgraphs": lambda r: [dict(s) for s in subs]}, "chain-switcher")
        menu = fz.menu()
        self.assertEqual(menu[-1]["id"], "mode-groups")
        fz.send({"event": "menu-item", "item": "inactive:off"})
        fz.send({"event": "menu-item", "item": "mode-groups"})
        fz.menu()
        self.assertFalse(any(r["cmd"] == "subgraph-off" for r in fz.log))
        with open(os.path.join(fz.data, "settings.json")) as f:
            self.assertEqual(json.load(f), {"groups": True, "inactive": "bypass"})
        self.assertEqual(fz.close(), 0)

class SessionSwitcherTest(unittest.TestCase):
    def test_switches_sessions(self):
        state = {"current": "default", "sessions": ["default", "live", "studio"]}

        def switch(r):
            state["current"] = r["name"]
            return {"switching": r["name"]}

        fz = Fake(ext_dir("session-switcher"), {"sessions": lambda r: dict(state), "session-switch": switch}, "session-switcher")
        menu = fz.menu()
        self.assertEqual([i.get("checked") for i in menu[:3]], [True, False, False])
        fz.send({"event": "menu-item", "item": "session:studio"})
        fz.until(lambda r: r["cmd"] == "session-switch")
        self.assertEqual(state["current"], "studio")
        fz.send({"event": "status-changed", "changed": ["session"], "status": {}})
        self.assertTrue(fz.menu()[2]["checked"])
        fz.send({"event": "action", "action": "next"})
        fz.until(lambda r: r["cmd"] == "session-switch")
        self.assertEqual(state["current"], "default")
        self.assertEqual(fz.close(), 0)


class PluginTogglesTest(unittest.TestCase):
    def test_toggles_plugins(self):
        plugins = [
            {"stableId": "a", "name": "EQ", "enabled": True, "bypassed": False},
            {"stableId": "b", "name": "Comp", "enabled": False, "bypassed": True},
        ]

        def set_state(r):
            for p in plugins:
                if p["stableId"] == r["plugin"]:
                    p["bypassed"] = r["action"] == "bypass"
            return {}

        fz = Fake(ext_dir("plugin-toggles"), {"plugins": lambda r: [dict(p) for p in plugins], "plugin-state": set_state}, "plugin-toggles")
        menu = fz.menu()
        self.assertEqual(menu[0]["label"], "Comp (off)")
        self.assertIs(menu[0]["checked"], False)
        self.assertIs(menu[1]["checked"], True)
        fz.send({"event": "menu-item", "item": "plugin:a", "checked": False})
        menu = fz.menu()
        self.assertTrue(plugins[0]["bypassed"])
        self.assertIs(menu[1]["checked"], False)
        fz.send({"event": "menu-item", "item": "all-on"})
        fz.menu()
        self.assertFalse(any(p["bypassed"] for p in plugins))
        fz.send({"event": "plugin-changed", "changed": ["overruns"], "plugin": {}})
        fz.send({"event": "plugin-added", "plugin": {}})
        fz.until(lambda r: r["cmd"] == "plugins")
        self.assertEqual(fz.close(), 0)


class DeviceTriggersTest(unittest.TestCase):
    def test_runs_triggers(self):
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        shutil.copy(os.path.join(ext_dir("device-triggers"), "triggers.example.json"), os.path.join(data, "triggers.json"))
        calls = []
        nodes = [{"id": 5, "name": "Headphones", "type": "Sink"}]

        def record(r):
            calls.append({k: v for k, v in r.items() if k != "id"})
            return {}

        handlers = {"nodes": lambda r: nodes, "default": record, "subgraph-bypass": record, "mute": record, "session-switch": record}
        fz = Fake(ext_dir("device-triggers"), handlers, "device-triggers", data=data)
        self.assertEqual(fz.menu()[0]["label"], "4 triggers")
        fz.menu()
        self.assertEqual(calls[0], {"cmd": "default", "node": "Headphones", "clear": False})
        self.assertIn({"cmd": "subgraph-bypass", "subgraph": "Speaker EQ", "state": "on"}, calls)
        calls.clear()
        fz.send({"event": "node-removed", "node": {"name": "Headphones", "type": "Sink"}})
        menu = fz.menu()
        self.assertEqual(calls[0]["node"], "Speakers")
        self.assertIn("Headphones removed", menu[2]["label"])
        calls.clear()
        fz.send({"event": "menu-item", "item": "pause", "checked": True})
        fz.menu()
        fz.send({"event": "node-added", "node": {"name": "Discord", "type": "StreamOutput"}})
        fz.send({"event": "menu-item", "item": "pause", "checked": False})
        fz.menu()
        self.assertEqual(calls, [])
        fz.send({"event": "node-added", "node": {"name": "USB Audio Interface 2", "type": "Sink"}})
        fz.menu()
        self.assertEqual(calls, [{"cmd": "session-switch", "name": "studio"}])
        self.assertEqual(fz.close(), 0)


class NotifierTest(unittest.TestCase):
    def test_notifies_and_saves_settings(self):
        shown = []

        def notify(r):
            shown.append((r["title"], r["body"]))
            return {"shown": True}

        fz = Fake(ext_dir("notifier"), {"notify": notify}, "notifier")
        self.assertEqual([i["checked"] for i in fz.menu()], [True, True, False])
        fz.send({"event": "plugin-changed", "changed": ["state"], "plugin": {"name": "EQ", "state": "crash bypass"}})
        fz.send({"event": "plugin-changed", "changed": ["state"], "plugin": {"name": "EQ", "state": "running"}})
        fz.send({"event": "menu-item", "item": "apps", "checked": True})
        self.assertTrue(fz.menu()[2]["checked"])
        with open(os.path.join(fz.data, "settings.json")) as f:
            self.assertIs(json.load(f)["apps"], True)
        self.assertEqual(shown, [("EQ", "crashed; its audio is bypassed")])
        self.assertEqual(fz.close(), 0)


class HelloExampleTest(unittest.TestCase):
    def test_counts_clicks(self):
        fz = Fake(os.path.join(ROOT, "examples", "hello"), {}, "hello")
        self.assertEqual(fz.menu()[0]["label"], "Clicked 0 times")
        fz.send({"event": "action", "action": "click"})
        self.assertEqual(fz.menu()[0]["label"], "Clicked 1 times")
        self.assertEqual(fz.close(), 0)


class IndexTest(unittest.TestCase):
    def test_every_extension_passes_the_checks(self):
        code = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_index.py"), "check"], capture_output=True, text=True)
        self.assertEqual(code.returncode, 0, code.stderr)


if __name__ == "__main__":
    unittest.main()
