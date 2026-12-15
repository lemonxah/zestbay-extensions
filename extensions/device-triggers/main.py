#!/usr/bin/env python3
import os
import subprocess
import sys

from zestbay_ext import Extension, ZestBayError, check, item, separator, text

FILE = "triggers.json"

ext = Extension("device-triggers")
state = {"triggers": [], "problem": "", "paused": False, "last": ""}


def reload():
    path = ext.settings_path(FILE)
    if not os.path.exists(path):
        state["triggers"], state["problem"] = [], "No triggers.json yet"
    else:
        data = ext.load_json(FILE, None)
        if not isinstance(data, dict):
            state["triggers"], state["problem"] = [], "triggers.json can't be read"
        else:
            state["triggers"] = [t for t in data.get("triggers", []) if isinstance(t, dict) and t.get("device")]
            state["problem"] = ""
    menu()


def menu():
    n = len(state["triggers"])
    status = state["problem"] or "{} trigger{}".format(n, "" if n == 1 else "s")
    items = [text(status), check("pause", "Paused", state["paused"])]
    if state["last"]:
        items.append(text("Last: " + state["last"]))
    items += [separator(), item("reload", "Reload triggers"), item("open", "Open triggers.json")]
    ext.menu(items)


def matches(trigger, node):
    want = str(trigger.get("device", "")).lower()
    names = [node.get("name"), node.get("pwName"), node.get("key"), node.get("mediaName")]
    return bool(want) and any(want in str(n).lower() for n in names if n)


def fire(trigger, node, when):
    label = "{} {}".format(node.get("name", "?"), when)
    try:
        session = trigger.get("session")
        if session:
            ext.call("session-switch", name=session)
            state["last"] = "{}: session {}".format(label, session)
            return
        done = []
        if trigger.get("default"):
            ext.call("default", node=trigger["default"], clear=False)
            done.append("default " + trigger["default"])
        for name in trigger.get("unbypass", []):
            ext.call("subgraph-bypass", subgraph=name, state="off")
            done.append("on " + name)
        for name in trigger.get("bypass", []):
            ext.call("subgraph-bypass", subgraph=name, state="on")
            done.append("bypass " + name)
        for name in trigger.get("mute", []):
            ext.call("mute", node=name, state="on", hw=False)
            done.append("mute " + name)
        for name in trigger.get("unmute", []):
            ext.call("mute", node=name, state="off", hw=False)
            done.append("unmute " + name)
        state["last"] = "{}: {}".format(label, ", ".join(done) or "nothing to do")
    except ZestBayError as e:
        state["last"] = "{}: {}".format(label, e)
    finally:
        menu()


def check_node(node, when):
    if state["paused"]:
        return
    for t in state["triggers"]:
        if t.get("when", "added") == when and matches(t, node):
            fire(t, node, when)


def at_start():
    reload()
    if state["paused"]:
        return
    nodes = ext.call("nodes") or []
    for t in state["triggers"]:
        if t.get("when", "added") != "added" or not t.get("at_start", True):
            continue
        node = next((n for n in nodes if matches(t, n)), None)
        if node:
            fire(t, node, "found at start")


ext.actions([("pause", "Pause or resume the triggers"), ("reload", "Read triggers.json again")])


@ext.on("node-added")
def on_added(event):
    check_node(event.get("node") or {}, "added")


@ext.on("node-removed")
def on_removed(event):
    check_node(event.get("node") or {}, "removed")


@ext.on_menu("pause")
def on_pause(event):
    state["paused"] = bool(event.get("checked"))
    menu()


@ext.on_action("pause")
def on_pause_action(_event):
    state["paused"] = not state["paused"]
    menu()


@ext.on_menu("reload")
@ext.on_action("reload")
def on_reload(_event):
    reload()


@ext.on_menu("open")
def on_open(_event):
    path = ext.settings_path(FILE)
    if not os.path.exists(path):
        ext.save_json({"triggers": []}, FILE)
        reload()
    subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


ext.on_ready(at_start)

if __name__ == "__main__":
    sys.exit(ext.run())
