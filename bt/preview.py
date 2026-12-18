"""One-command local HTTP preview server for the WebGL2 bullet-time viewer.

    python -m bt view --take captures/zed_live_test [--port 8000] [--no-browser]
    python -m bt view --take captures/zed_live_test --export   # re-export web/ first

Starts a localhost-only ``ThreadingHTTPServer`` serving the common parent of ``viewer/``
and ``<take>/web/manifest.json``, prints the exact viewer URL, and optionally opens it in
the default browser. Press Ctrl+C to stop.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import os
import socket
import sys
import webbrowser
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import quote

from .export_web import VIEWER_DIR, _rel, export_web


def resolve_serve_target(
    take_or_manifest,
    viewer_dir: Path = VIEWER_DIR,
) -> Tuple[Path, Path, str]:
    """Return ``(serve_root, manifest_path, relative_viewer_url_path_with_query)``."""
    p = Path(os.path.abspath(str(take_or_manifest)))
    if p.is_file() and p.name == "manifest.json":
        man = p
    elif (p / "manifest.json").is_file():
        man = p / "manifest.json"
    elif (p / "web" / "manifest.json").is_file():
        man = p / "web" / "manifest.json"
    else:
        raise FileNotFoundError(
            "no web export found at %s (run: python -m bt export-web --take %s, or pass --export)"
            % (p, take_or_manifest)
        )
    vdir = Path(os.path.abspath(str(viewer_dir)))
    try:
        root = Path(os.path.commonpath([str(man.parent), str(vdir)]))
        take_rel = _rel(man, vdir)
    except ValueError:
        raise ValueError(
            "viewer (%s) and export (%s) are on different drives; re-export with --out inside %s"
            % (vdir, man.parent, vdir.parent)
        )
    if root.parent == root:
        raise ValueError(
            "export (%s) shares only the drive root with viewer (%s); re-export inside %s"
            % (man.parent, vdir, vdir.parent)
        )
    url_path = "/%s?take=%s" % (quote(_rel(vdir / "index.html", root)), quote(take_rel, safe="/"))
    return root, man, url_path


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # keep terminal clean


def start_server(
    serve_root: Path,
    port: int = 8000,
    host: str = "127.0.0.1",
    quiet: bool = True,
) -> Tuple[http.server.ThreadingHTTPServer, int]:
    """Bind a ThreadingHTTPServer on ``(host, port)``, falling back to an ephemeral port if busy."""
    handler_cls = _QuietHandler if quiet else http.server.SimpleHTTPRequestHandler
    handler = functools.partial(handler_cls, directory=str(serve_root))
    try:
        srv = http.server.ThreadingHTTPServer((host, int(port)), handler)
    except OSError:
        if int(port) == 0:
            raise
        srv = http.server.ThreadingHTTPServer((host, 0), handler)
    actual_port = int(srv.server_address[1])
    return srv, actual_port


def register(subparsers) -> None:
    p = subparsers.add_parser("view", help="serve a take locally and open the WebGL2 bullet-time viewer")
    p.add_argument("--take", required=True, help="take directory, <take>/web directory, or manifest.json")
    p.add_argument("--port", type=int, default=8000, help="preferred localhost port (default 8000)")
    p.add_argument("--export", action="store_true",
                   help="run export-web first (refreshes AI views and web/ data before serving)")
    p.add_argument("--max-width", type=int, default=480, help="with --export: downsample width (default 480)")
    p.add_argument("--no-browser", action="store_true", help="print the URL without launching a browser")
    p.add_argument("--verbose", action="store_true", help="log HTTP requests")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    target = Path(args.take)
    try:
        if args.export:
            export_web(target, max_width=args.max_width, progress=True)
        serve_root, _man, url_path = resolve_serve_target(target)
    except (FileNotFoundError, ValueError, OSError, KeyError) as exc:
        sys.stderr.write("[view] error: %s\n" % exc)
        return 2

    srv, actual_port = start_server(serve_root, port=args.port, quiet=not args.verbose)
    url = "http://127.0.0.1:%d%s" % (actual_port, url_path)
    print("[view] serving %s" % serve_root, flush=True)
    print("[view] open %s" % url, flush=True)
    print("[view] press Ctrl+C to stop", flush=True)
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[view] stopped", flush=True)
    finally:
        srv.server_close()
    return 0
