#!/usr/bin/env python3
import sys
import time

from zestbay_ext import Extension, check

QUIET_START = 5.0
TROUBLE = {
    "crash bypass": "crashed; its audio is bypassed",
    "stopped": "stopped",
    "kept off": "kept crashing and is kept off",
}
DEVICE_TYPES = ("Sink", "Source", "Duplex")
DEFAULTS = {"plugins": True, "devices": True, "apps": False}

ext = Extension("notifier")
started = time.monotonic()
settings = dict(DEFAULTS)


def menu():
    ext.menu([
        check("plugins", "Plugin problems", settings["plugins"]),
        check("devices", "Devices connected or removed", settings["devices"]),
        check("apps", "Apps starting or stopping sound", settings["apps"]),
    ])


def setup():
    saved = ext.load_json(default={})
    if isinstance(saved, dict):
        for key in DEFAULTS:
            if isinstance(saved.get(key), bool):
                settings[key] = saved[key]
    menu()


@ext.on("plugin-changed")
def on_plugin(event):
    if "state" not in (event.get("changed") or []) or not settings["plugins"]:
        return
    plugin = event.get("plugin") or {}
    message = TROUBLE.get(plugin.get("state"))
    if message:
        ext.notify(plugin.get("name", "A plugin"), message)


@ext.on("node-added", "node-removed")
def on_node(event):
    if time.monotonic() - started < QUIET_START:
        return
    node = event.get("node") or {}
    added = event["event"] == "node-added"
    kind = node.get("type")
    name = node.get("name", "?")
    if kind in DEVICE_TYPES and not node.get("virtual") and settings["devices"]:
        ext.notify(name, "connected" if added else "removed")
    elif kind in ("StreamOutput", "StreamInput") and settings["apps"]:
        verb = "started" if added else "stopped"
        ext.notify(name, verb + (" playing" if kind == "StreamOutput" else " recording"))


@ext.on_menu(*DEFAULTS)
def on_setting(event):
    settings[event["item"]] = bool(event.get("checked"))
    ext.save_json(settings)
    menu()


ext.on_ready(setup)

if __name__ == "__main__":
    sys.exit(ext.run())
