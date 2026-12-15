#!/usr/bin/env python3
import sys

from zestbay_ext import Extension, item, radio, separator, text

OFF = "off"
CHAIN = "chain:"

ext = Extension("chain-switcher")
chains = []


def load():
    global chains
    chains = [s for s in ext.call("subgraphs") or [] if s.get("parent") is None]


def active():
    on = [c["id"] for c in chains if not c.get("bypassed")]
    if not on:
        return OFF
    return on[0] if len(on) == 1 else None


def refresh():
    load()
    current = active()
    if not chains:
        ext.menu([text("No subgraphs yet")])
        return
    items = [radio(OFF, "None (all bypassed)", "chain", current == OFF)]
    items += [radio(CHAIN + c["id"], c["name"], "chain", current == c["id"]) for c in chains]
    items += [separator(), item("next", "Next chain"), item("previous", "Previous chain")]
    ext.menu(items)


def choose(chain_id):
    for c in chains:
        bypass = c["id"] != chain_id
        if bool(c.get("bypassed")) != bypass:
            ext.call("subgraph-bypass", subgraph=c["id"], state="on" if bypass else "off")
    refresh()


def step(by):
    load()
    ids = [OFF] + [c["id"] for c in chains]
    current = active()
    i = ids.index(current) if current in ids else 0
    choose(ids[(i + by) % len(ids)])


ext.actions([
    ("next", "Switch to the next chain"),
    ("previous", "Switch to the previous chain"),
    ("off", "Bypass every chain"),
])
ext.node_menu([{"id": "activate", "label": "Make this the active chain", "nodes": ["subgraph"]}])


@ext.on("subgraph")
def on_subgraph(_event):
    refresh()


@ext.on_menu(OFF)
@ext.on_action("off")
def on_off(_event):
    load()
    choose(OFF)


@ext.on_menu(prefix=CHAIN)
def on_chain(event):
    load()
    choose(event["item"][len(CHAIN):])


@ext.on_menu("next")
@ext.on_action("next")
def on_next(_event):
    step(1)


@ext.on_menu("previous")
@ext.on_action("previous")
def on_previous(_event):
    step(-1)


@ext.on_node_menu("activate")
def on_activate(event):
    sg = event.get("subgraph") or {}
    if sg.get("id") and sg.get("parent") is None:
        load()
        choose(sg["id"])


ext.on_ready(refresh)

if __name__ == "__main__":
    sys.exit(ext.run())
