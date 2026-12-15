#!/usr/bin/env python3
import sys

from zestbay_ext import Extension, check, item, separator, submenu, text

ext = Extension("hello")
state = {"count": 0, "loud": False}


def menu():
    ext.menu([
        text("Clicked {} times".format(state["count"])),
        item("click", "Click me"),
        check("loud", "Notify on every click", state["loud"]),
        separator(),
        submenu("More", [item("nodes", "How many nodes?")]),
    ])


ext.actions([("click", "Count a click")])
ext.node_menu([{"id": "who", "label": "Say hello to this node", "nodes": ["device", "app", "plugin", "subgraph", "virtual"]}])


@ext.on_menu("click")
@ext.on_action("click")
def on_click(_event):
    state["count"] += 1
    if state["loud"]:
        ext.notify("Hello", "Clicked {} times".format(state["count"]))
    menu()


@ext.on_menu("loud")
def on_loud(event):
    state["loud"] = bool(event.get("checked"))
    menu()


@ext.on_menu("nodes")
def on_nodes(_event):
    ext.notify("Hello", "{} nodes right now".format(len(ext.call("nodes") or [])))


@ext.on_node_menu("who")
def on_who(event):
    node = event.get("node") or event.get("plugin") or event.get("subgraph") or {}
    ext.notify("Hello", "Hello, {}".format(node.get("name", "node")))


@ext.on("node-added")
def on_node_added(event):
    ext.log("new node:", (event.get("node") or {}).get("name"))


ext.on_ready(menu)

if __name__ == "__main__":
    sys.exit(ext.run())
