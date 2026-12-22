#!/usr/bin/env python3
"""Runs the real plugin backend against a fake Steam library and serves the
browser harness (see dev/README.md).

    python3 dev/server.py [--port 8765] [--delay 0.0]

Downloads are served from canned data (trimmed copies of the RenoDX and Luma
wikis, a fake ReShade installer, fake addons and a fake Luma release zip), so nothing here touches the network or
real game folders. `--delay` slows downloads down to make progress visible.
"""

import argparse
import asyncio
import http.server
import importlib
import json
import os
import sys
import tempfile
import threading
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, ROOT)

from helpers import FakeHttp, add_game, addon, build_pe, fixture, install_decky_stub, luma_zip, make_steam, reshade_installer, signed, write, write_shortcuts  # noqa: E402

from hdrdeck import luma  # noqa: E402
from hdrdeck.renodx import RHI_DB_URL, RHI_MANIFEST_URL, RHI_UNREAL_URL, WIKI_URL, parse_wiki  # noqa: E402
from hdrdeck.selfupdate import LATEST_API  # noqa: E402
from hdrdeck.reshade import DOWNLOAD_URL, RESHADE_HOME  # noqa: E402

MB = 1024 * 1024


class SlowHttp(FakeHttp):
    """FakeHttp whose downloads take `delay` seconds and report progress."""

    def __init__(self, routes, delay: float) -> None:
        super().__init__(routes)
        self.delay = delay

    async def download(self, url, dest, headers=None, progress=None, max_bytes=0):
        steps = 10
        for step in range(steps):
            if self.delay:
                await asyncio.sleep(self.delay / steps)
            if progress and url in self.routes:
                await progress(step + 1, steps)
        return await super().download(url, dest, headers, None, max_bytes)


WITCHER_ROW = (
    "| The Witcher 2: Assassins of Kings Enhanced Edition | X | [![Nexus Mods][nexus]](https://www.nexusmods.com/witcher2/mods/1180)"
    " | \u2705 | | [\U0001f4cc](https://github.com/Filoppi/Luma-Framework/wiki#the-witcher-2-assassins-of-kings-enhanced-edition) |"
)


def build_world(base: str, delay: float):
    """Fake home with a Steam library on "internal storage" and an "SD card"."""
    home = os.path.join(base, "home")
    decky = install_decky_stub(home, os.path.join(base, "settings"), os.path.join(base, "data"))
    libs = make_steam(home, sdcard=os.path.join(base, "sdcard"))
    add_game(libs["root"], 1245620, "ELDEN RING", "ELDEN RING", {
        "Game/eldenring.exe": build_pe(True, imports=["dxgi.dll", "d3d12.dll"], padding=2 * MB),
        "Game/start_protected_game.exe": build_pe(True),
        "Game/dxgi.dll": build_pe(True, dll=True, marker=b"some other mod"),
    })
    add_game(libs["sdcard"], 1627720, "Lies of P", "Lies of P", {
        "LiesofP.exe": build_pe(True),
        "LiesofP/Binaries/Win64/LOP-Win64-Shipping.exe": build_pe(True, padding=2 * MB),
        "LiesofP/Content/Paks/": b"",
    })
    add_game(libs["root"], 19680, "Alice: Madness Returns", "Alice Madness Returns", {
        "Binaries/Win32/AliceMadnessReturns.exe": build_pe(False, imports=["d3d9.dll"], padding=MB),
    })
    add_game(libs["root"], 1086940, "Baldur's Gate 3", "Baldurs Gate 3", {
        "bin/bg3.exe": build_pe(True, imports=["vulkan-1.dll"], padding=MB),
        "bin/bg3_dx11.exe": build_pe(True, imports=["d3d11.dll", "dxgi.dll"], padding=MB),
    })
    add_game(libs["root"], 782330, "DOOM Eternal", "DOOMEternal", {
        "DOOMEternalx64vk.exe": build_pe(True, imports=["vulkan-1.dll"], padding=MB),
    })
    add_game(libs["root"], 1091500, "Cyberpunk 2077", "Cyberpunk 2077", {  # HelixSR Scaler already installed
        "bin/x64/Cyberpunk2077.exe": build_pe(True, imports=["dxgi.dll", "d3d12.dll"], padding=2 * MB),
        "bin/x64/dxgi.dll": build_pe(True, dll=True, marker=b"HelixSR Scaler (OptiScaler)"),
        "bin/x64/OptiScaler.ini": b"[Upscalers]\nDx12Upscaler=dlss\n\n[Plugins]\nLoadReshade=auto\n\n[HelixSR]\nInt8=auto\n",
        "bin/x64/HelixSR/helixsr.dll": b"network",
        "bin/x64/HelixSR-Scaler.files": b"# version=2.3.1\ndxgi.dll\nOptiScaler.ini\nHelixSR/\n",
    })
    add_game(libs["root"], 360430, "Mafia III: Definitive Edition", "Mafia III", {  # a Luma mod, no RenoDX one
        "mafia3definitiveedition.exe": build_pe(True, imports=["dxgi.dll", "d3d11.dll"], padding=2 * MB),
        "nvngx_dlss.dll": b"the game's own DLSS",
    })
    add_game(libs["root"], 20920, "The Witcher 2: Assassins of Kings Enhanced Edition", "the witcher 2", {  # Luma on Nexus, needs dgVoodoo
        "bin/witcher2.exe": build_pe(False, imports=["d3d9.dll"], padding=MB),
    })
    add_game(libs["root"], 1145360, "Hades", "Hades", {"Hades.x86_64": b"\x7fELF"})  # native Linux build
    add_game(libs["root"], 2805730, "Proton 9.0", "Proton 9.0", {"files/bin/wine.exe": build_pe(True)})
    # A non-Steam game, and an entry for a launcher (which is not a game).
    starfield = write(os.path.join(home, "Games", "Starfield", "Starfield.exe"), build_pe(True, imports=["dxgi.dll", "d3d12.dll"], padding=MB))
    write_shortcuts(libs["root"], [
        {"appid": signed(3_000_000_001), "AppName": "Starfield", "Exe": f'"{starfield}"', "LaunchOptions": "-quick"},
        {"appid": signed(3_000_000_002), "AppName": "Heroic", "Exe": '"/usr/bin/flatpak"', "LaunchOptions": "run heroic"},
    ])
    os.makedirs(os.path.join(home, "Downloads"), exist_ok=True)
    with open(os.path.join(home, "Downloads", "renodx-custom.addon64"), "wb") as fh:
        fh.write(addon(True, b"custom"))

    catalog = parse_wiki(fixture("wiki-Mods.md"))
    routes = {
        WIKI_URL: fixture("wiki-Mods.md"),
        RHI_MANIFEST_URL: fixture("rhi-manifest.json").replace(
            '"lumaRequiresDgVoodoo": [', '"lumaRequiresDgVoodoo": ["The Witcher 2: Assassins of Kings Enhanced Edition",', 1),
        RHI_UNREAL_URL: fixture("RenoDXdb-unreal.json"),
        RHI_DB_URL: fixture("RenoDXdb.json"),
        RESHADE_HOME: '<a href="/downloads/ReShade_Setup_6.6.2_Addon.exe">',
        DOWNLOAD_URL.format(version="6.6.2"): reshade_installer(),
        catalog.find_mod("ELDEN RING").url64: addon(True, b"elden"),
        catalog.find_mod("Starfield").url64: addon(True, b"starfield"),
        catalog.find_mod("Cyberpunk 2077").url64: addon(True, b"cp2077"),
        catalog.find_mod("Alice: Madness Returns").url32: addon(False, b"alice"),
        catalog.generics["ue-extended"].url64: addon(True, b"ue-ext"),
        luma.WIKI_URL: fixture("luma-Home.md").replace("\n| Mafia III", "\n" + WITCHER_ROW + "\n| Mafia III", 1),
        "https://github.com/Filoppi/Luma-Framework/releases/latest/download/Luma-Mafia_III.zip": luma_zip(
            True, "Mafia III", {"nvngx_dlss.dll": b"Luma's DLSS"}
        ),
        LATEST_API: json.dumps({"tag_name": "v0.4.0-build.7", "assets": [{
            "name": "decky-hdrdeck.zip",
            "browser_download_url": "https://github.com/prtyslth/decky-hdrdeck/releases/download/v0.4.0-build.7/decky-hdrdeck.zip",
            "digest": "sha256:" + "ab" * 32,
        }]}),
    }
    http_client = SlowHttp(routes, delay)
    plugin = importlib.import_module("main").Plugin()
    for obj in (plugin, plugin.reshade, plugin.catalog, plugin.installer, plugin.updates):
        obj.http = http_client
    plugin.settings["experimental"] = True  # the UI test turns it off and on again
    plugin.updates.current = "0.4.0-build.5"  # an older build than the fake latest release
    return plugin, decky, home


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--delay", type=float, default=0.0, help="seconds each fake download takes")
    args = parser.parse_args()

    tmp = tempfile.TemporaryDirectory(prefix="hdrdeck-dev-")
    plugin, decky, home = build_world(tmp.name, args.delay)
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    asyncio.run_coroutine_threadsafe(plugin._main(), loop).result()

    static = {
        "/": (os.path.join(HERE, "index.html"), "text/html"),
        "/bundle.js": (os.path.join(HERE, "out", "bundle.js"), "text/javascript"),
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            url = urllib.parse.urlparse(self.path)
            if url.path == "/events":
                since = int(urllib.parse.parse_qs(url.query).get("since", ["0"])[0])
                events = decky.events[since:]
                self._send(200, json.dumps({"events": events, "next": since + len(events)}).encode())
            elif url.path == "/state":  # for tests: where the fake home is
                self._send(200, json.dumps({"home": home, "installs": plugin.installer.state}).encode())
            elif url.path == "/seen":  # for tests: as if this version was used last
                plugin.settings["seen_version"] = urllib.parse.parse_qs(url.query)["version"][0]
                self._send(200, b"{}")
            elif url.path in static:
                path, content_type = static[url.path]
                with open(path, "rb") as fh:
                    self._send(200, fh.read(), content_type)
            else:
                self._send(404, b"{}")

        def do_POST(self):  # noqa: N802
            request = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            method = request.get("method", "")
            try:
                if method.startswith("_") or not hasattr(plugin, method):
                    raise AttributeError(f"no backend method '{method}'")
                future = asyncio.run_coroutine_threadsafe(getattr(plugin, method)(*request.get("args", [])), loop)
                body = {"ok": True, "result": future.result()}
            except Exception as err:  # reported to the frontend like Decky does
                body = {"ok": False, "error": f"{type(err).__name__}: {err}"}
            self._send(200, json.dumps(body).encode())

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"HDRDeck UI harness: http://127.0.0.1:{args.port}/  (fake home: {home})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        tmp.cleanup()


if __name__ == "__main__":
    main()
