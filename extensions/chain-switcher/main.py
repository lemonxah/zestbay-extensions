#!/usr/bin/env python3
import sys

from zestbay_ext import Extension, check, item, radio, separator, submenu, text

OFF = "off"
CHAIN = "chain:"
MODE = "mode-groups"
GROUP_ON = "group-on:"
GROUP_NONE = "group-none:"
GROUP_PICK = "group-pick:"
GROUP_NEXT = "group-next:"
GROUP_PREVIOUS = "group-previous:"

ext = Extension("chain-switcher")
subgraphs = []
chains = []
settings = {"groups": False}

CHAIN_ACTIONS = [
    ("next", "Switch to the next chain"),
    ("previous", "Switch to the previous chain"),
    ("off", "Bypass every chain"),
]


def load_settings():
    data = ext.load_json("settings.json", {})
    settings["groups"] = isinstance(data, dict) and bool(data.get("groups"))


def groups_mode():
    return settings["groups"]


def load():
    global subgraphs, chains
    subgraphs = ext.call("subgraphs") or []
    chains = [s for s in subgraphs if s.get("parent") is None]


def find(subgraph_id):
    return next((s for s in subgraphs if s["id"] == subgraph_id), None)


def group_of(choice):
    return next((g for g in chains if g["name"] == choice.get("parent")), None)


def choices(group):
    return [s for s in subgraphs if s.get("parent") == group["name"]]


def selected(items):
    on = [c["id"] for c in items if not c.get("bypassed")]
    if not on:
        return OFF
    return on[0] if len(on) == 1 else None


def set_bypass(subgraph, bypass):
    if bool(subgraph.get("bypassed")) != bypass:
        ext.call("subgraph-bypass", subgraph=subgraph["id"], state="on" if bypass else "off")


def chain_menu():
    current = selected(chains)
    items = [radio(OFF, "None (all bypassed)", "chain", current == OFF)]
    items += [radio(CHAIN + c["id"], c["name"], "chain", current == c["id"]) for c in chains]
    items += [separator(), item("next", "Next chain"), item("previous", "Previous chain")]
    return items


def group_label(group, picks):
    current = selected(picks)
    if current == OFF:
        name = "None"
    elif current is None:
        name = "Mixed"
    else:
        name = find(current)["name"]
    label = "{}: {}".format(group["name"], name)
    return label + " (off)" if group.get("bypassed") else label


def group_menu():
    items = []
    for group in chains:
        enabled = not group.get("bypassed")
        picks = choices(group)
        if not picks:
            items.append(check(GROUP_ON + group["id"], group["name"], enabled))
            continue
        current = selected(picks)
        name = "group:" + group["id"]
        inner = [check(GROUP_ON + group["id"], "Enabled", enabled), separator()]
        inner.append(radio(GROUP_NONE + group["id"], "None", name, current == OFF))
        inner += [radio(GROUP_PICK + c["id"], c["name"], name, current == c["id"]) for c in picks]
        items.append(submenu(group_label(group, picks), inner))
    return items


def group_actions():
    out = []
    for group in chains:
        out.append({"id": GROUP_ON + group["id"], "label": "Turn {} on or off".format(group["name"])})
        if choices(group):
            out.append({"id": GROUP_NEXT + group["id"], "label": "Next choice in {}".format(group["name"])})
            out.append({"id": GROUP_PREVIOUS + group["id"], "label": "Previous choice in {}".format(group["name"])})
    return out


def node_menu():
    if groups_mode():
        ext.node_menu([{"id": "select", "label": "Select this choice in its group", "nodes": ["subgraph"]}])
    else:
        ext.node_menu([{"id": "activate", "label": "Make this the active chain", "nodes": ["subgraph"]}])


def refresh():
    load()
    node_menu()
    ext.actions(group_actions() if groups_mode() else CHAIN_ACTIONS)
    if not chains:
        items = [text("No subgraphs yet")]
    elif groups_mode():
        items = group_menu()
    else:
        items = chain_menu()
    items += [separator(), check(MODE, "Groups mode", groups_mode())]
    ext.menu(items)


def choose(chain_id):
    for c in chains:
        set_bypass(c, c["id"] != chain_id)
    refresh()


def step(by):
    load()
    ids = [OFF] + [c["id"] for c in chains]
    current = selected(chains)
    i = ids.index(current) if current in ids else 0
    choose(ids[(i + by) % len(ids)])


def pick(group, choice_id):
    for c in choices(group):
        set_bypass(c, c["id"] != choice_id)
    refresh()


def step_group(group_id, by):
    load()
    group = find(group_id)
    if group is None or group.get("parent") is not None:
        return
    picks = choices(group)
    if not picks:
        return
    ids = [OFF] + [c["id"] for c in picks]
    current = selected(picks)
    i = ids.index(current) if current in ids else 0
    pick(group, ids[(i + by) % len(ids)])


def toggle_group(group_id):
    load()
    group = find(group_id)
    if group is not None and group.get("parent") is None:
        set_bypass(group, not group.get("bypassed"))
    refresh()


def select_choice(choice_id):
    load()
    choice = find(choice_id)
    group = choice and group_of(choice)
    if group is not None:
        pick(group, choice["id"])


@ext.on("subgraph")
def on_subgraph(_event):
    refresh()


@ext.on_menu(MODE)
def on_mode(_event):
    settings["groups"] = not settings["groups"]
    ext.save_json({"groups": settings["groups"]})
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


@ext.on_menu(prefix=GROUP_ON)
def on_group_toggle(event):
    toggle_group(event["item"][len(GROUP_ON):])


@ext.on_menu(prefix=GROUP_NONE)
def on_group_none(event):
    load()
    group = find(event["item"][len(GROUP_NONE):])
    if group is not None and group.get("parent") is None:
        pick(group, OFF)


@ext.on_menu(prefix=GROUP_PICK)
def on_group_pick(event):
    select_choice(event["item"][len(GROUP_PICK):])


@ext.on("action")
def on_group_action(event):
    action = event.get("action", "")
    if action.startswith(GROUP_ON):
        toggle_group(action[len(GROUP_ON):])
    elif action.startswith(GROUP_NEXT):
        step_group(action[len(GROUP_NEXT):], 1)
    elif action.startswith(GROUP_PREVIOUS):
        step_group(action[len(GROUP_PREVIOUS):], -1)


@ext.on_node_menu("activate")
def on_activate(event):
    sg = event.get("subgraph") or {}
    if sg.get("id") and sg.get("parent") is None:
        load()
        choose(sg["id"])


@ext.on_node_menu("select")
def on_select(event):
    sg = event.get("subgraph") or {}
    if sg.get("id") and sg.get("parent") is not None:
        select_choice(sg["id"])


@ext.on_ready
def start():
    load_settings()
    refresh()


ext.actions(CHAIN_ACTIONS)
node_menu()

if __name__ == "__main__":
    sys.exit(ext.run())
