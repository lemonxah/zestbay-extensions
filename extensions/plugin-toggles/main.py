#!/usr/bin/env python3
import sys

from zestbay_ext import Extension, check, item, separator, text

PLUGIN = "plugin:"
WATCHED = ("name", "enabled", "bypassed", "subgraphBypassed")

ext = Extension("plugin-toggles")
plugins = []


def refresh():
    global plugins
    plugins = sorted(ext.call("plugins") or [], key=lambda p: p.get("name", "").lower())
    if not plugins:
        ext.menu([text("No plugins loaded")])
        return
    items = []
    for p in plugins:
        label = p.get("name", "")
        if not p.get("enabled", True):
            label += " (off)"
        elif p.get("subgraphBypassed"):
            label += " (bypassed by its subgraph)"
        items.append(check(PLUGIN + p["stableId"], label, not p.get("bypassed")))
    items += [separator(), item("all-on", "Stop bypassing all"), item("all-off", "Bypass all")]
    ext.menu(items)


def bypass(stable_id, bypassed):
    ext.call("plugin-state", plugin=stable_id, action="bypass" if bypassed else "unbypass")


@ext.on("plugin-added", "plugin-removed")
def on_plugins(_event):
    refresh()


@ext.on("plugin-changed")
def on_plugin_changed(event):
    if any(k in WATCHED for k in event.get("changed") or []):
        refresh()


@ext.on_menu(prefix=PLUGIN)
def on_toggle(event):
    bypass(event["item"][len(PLUGIN):], not event.get("checked", True))
    refresh()


@ext.on_menu("all-on", "all-off")
def on_all(event):
    off = event["item"] == "all-off"
    for p in plugins:
        if bool(p.get("bypassed")) != off:
            bypass(p["stableId"], off)
    refresh()


ext.on_ready(refresh)

if __name__ == "__main__":
    sys.exit(ext.run())
