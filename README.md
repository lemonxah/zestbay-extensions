# ZestBay extensions

Extensions for [ZestBay](https://github.com/lemonxah/zestbay). ZestBay lists
everything in this repository in its **Extensions** window (menu ☰ ›
**Extensions…**), where you can search, install, update and uninstall them.

From a terminal:

```sh
zbctl ext search tray
zbctl ext install chain-switcher
zbctl ext enable chain-switcher
zbctl ext uninstall chain-switcher
```

An installed extension stays off until you switch it on in the Extensions window or
with `zbctl ext enable`.

Extensions are programs. They run as you, outside ZestBay, and talk to it over
its control socket. Each one is reviewed before it is merged, but read what an
extension does before you install it. One marked **can change your setup** can
do anything `zbctl` can.

## Extensions

| Extension | What it does |
|---|---|
| [Chain switcher](extensions/chain-switcher) | Switch effect chains from the tray, like presets. Groups mode: turn each top-level subgraph on or off and pick one subgraph inside it. Inactive chains are bypassed or switched off (silent, no CPU) |
| [Session switcher](extensions/session-switcher) | Switch sessions from the tray, or step through them from a key |
| [Plugin toggles](extensions/plugin-toggles) | Bypass plugins, or stop bypassing them, from the tray |
| [Device triggers](extensions/device-triggers) | When a device or app appears or goes away: set the default node, bypass subgraphs, mute, or switch session |
| [Notifier](extensions/notifier) | Desktop notifications when a plugin crashes or a device is connected or removed |

## Add yours

1. Fork this repository.
2. Copy [`examples/hello`](examples/hello) to `extensions/<your-id>`. The
   folder name is the extension's id: letters, digits, `.`, `_` and `-`.
3. Fill in `extension.json` and write the extension.
4. Run the checks and the tests:

   ```sh
   python3 tools/build_index.py check
   python3 -m unittest discover -s tests
   ```

5. Open a pull request.

`index.json` is built by CI after a merge. Don't edit it in a pull request.

To change an extension that is already listed, raise its `version`. CI refuses
changed files under the same version, because ZestBay offers updates only when
the version goes up.

### Try it while you write it

Copy or link the folder into `~/.config/zestbay/extensions/` and switch it on
in the Extensions window, or run it yourself while ZestBay is open:

```sh
cd extensions/<your-id>
python3 main.py
```

Run by hand, it connects to the running ZestBay and shows up in the Extensions window
as "running outside ZestBay". `zbctl watch` prints the events ZestBay sends.

### extension.json

| Field | |
|---|---|
| `name` | Shown in ZestBay, up to 60 characters |
| `description` | One or two sentences, up to 300 characters |
| `version` | `1.2.3`. Raise it with every change |
| `author` | Your name or GitHub user |
| `license` | An SPDX id such as `MIT` |
| `homepage` | Optional `https://` page. Defaults to the extension's folder here |
| `tags` | Up to 8 lowercase words, used by search |
| `command` | The program and its arguments, run in the extension's folder. A program without `/` must be listed in `requires` |
| `requires` | Programs that must be on `PATH`, such as `python3`. ZestBay warns when one is missing |
| `protocol` | `1` |
| `permissions` | `["control"]` to change things. Leave it empty for an extension that only reads and shows menus |

Rules the checks enforce:

- no symlinks or hidden files;
- file names use letters, digits, `.`, `_` and `-` only;
- at most 200 files, 8 MB each and 32 MB in all;
- every `.py` file compiles.

Reviewers also refuse prebuilt binaries: ship source, or a script that runs a
program people install from their distribution.

### The Python SDK

[`sdk/python/zestbay_ext.py`](sdk/python/zestbay_ext.py) uses only the Python
standard library. Put a copy next to your `main.py`. `tools/build_index.py
sync` updates every copy, and the checks fail when a copy differs from the SDK.

```python
import sys
from zestbay_ext import Extension, check, item, radio, separator, submenu, text

ext = Extension("my-extension")

ext.actions([("next", "Go to the next one")])
ext.node_menu([{"id": "hi", "label": "Say hi", "nodes": ["device", "app"]}])

@ext.on("node-added", "subgraph")
def changed(event):
    ext.menu([text("Something changed"), item("refresh", "Refresh")])

@ext.on_menu("refresh")
@ext.on_action("next")
def refresh(event):
    ext.notify("Refreshed", "")

@ext.on_node_menu("hi")
def hi(event):
    ext.notify("Hi", event["node"]["name"])

ext.every(60, lambda: ext.log("still here"))
ext.on_ready(lambda: ext.menu([item("refresh", "Refresh")]))

sys.exit(ext.run())
```

| | |
|---|---|
| `ext.call(cmd, **args)` | Send any request `zbctl` can; returns its data or raises `ZestBayError` |
| `ext.try_call(cmd, **args)` | The same, but logs the error and returns `None` |
| `ext.menu(items, inline=False)` | Set your tray menu. Only sent when it changed |
| `ext.node_menu(items)` | Items for node right-click menus |
| `ext.actions(list)` | Actions for `zbctl ext run`, OSC and key bindings |
| `ext.notify(title, body)` | A desktop notification from ZestBay |
| `@ext.on(name or family, ...)` | Handle change events such as `node-added`, or every `plugin` event. Subscribing is done for you |
| `@ext.on_menu(id, ..., prefix=)` | Handle tray clicks |
| `@ext.on_action(id, ...)` | Handle actions |
| `@ext.on_node_menu(id, ...)` | Handle node menu clicks |
| `ext.every(seconds, fn)` | Run `fn` on a timer |
| `ext.on_ready(fn)` | Run `fn` once connected |
| `ext.load_json(name, default)` / `ext.save_json(data, name)` | Your settings, in ZestBay's per-extension data folder |
| `ext.has(feature)` | Whether this ZestBay supports a feature |
| `ext.log(...)` | Write to stderr |

An error in a handler is logged and the extension keeps running. When ZestBay
quits or the connection closes, `run()` returns 0. ZestBay restarts an
extension that stops on its own.

### Other languages

An extension can be written in any language. It connects to the Unix socket in
`$ZESTBAY_SOCKET`, sends one JSON object per line, and reads one per line back.
Add `"id"` to a request to get it back on the reply. Lines with an `"event"`
key are events, not replies. Start with
`{"cmd":"hello","extension":"<id>","protocol":1}`.

The full protocol is on the
[Extensions](https://github.com/lemonxah/zestbay/wiki/Extensions) wiki page.
The `zestbay-ctl` crate has the request types for Rust.

## License

The SDK, tools and examples are MIT. Each extension has the license in its
`extension.json`.
