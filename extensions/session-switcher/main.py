#!/usr/bin/env python3
import sys

from zestbay_ext import Extension, item, radio, separator, text

SESSION = "session:"

ext = Extension("session-switcher")


def refresh():
    data = ext.call("sessions") or {}
    current = data.get("current")
    names = data.get("sessions") or []
    if names:
        items = [radio(SESSION + n, n, "session", n == current) for n in names]
    else:
        items = [text("No sessions")]
    ext.menu(items + [separator(), item("refresh", "Refresh list")])
    return current, names


def switch(name):
    current, _ = refresh()
    if name and name != current:
        ext.call("session-switch", name=name)


def step(by):
    current, names = refresh()
    if names:
        i = names.index(current) if current in names else -1
        switch(names[(i + by) % len(names)])


ext.actions([
    ("next", "Switch to the next session"),
    ("previous", "Switch to the previous session"),
])


@ext.on("status-changed")
def on_status(event):
    if "session" in (event.get("changed") or ["session"]):
        refresh()


@ext.on_menu(prefix=SESSION)
def on_session(event):
    switch(event["item"][len(SESSION):])


@ext.on_menu("refresh")
def on_refresh(_event):
    refresh()


@ext.on_action("next")
def on_next(_event):
    step(1)


@ext.on_action("previous")
def on_previous(_event):
    step(-1)


ext.on_ready(refresh)

if __name__ == "__main__":
    sys.exit(ext.run())
