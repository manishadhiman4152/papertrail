"""
Start the PaperTrail ERP web app.

    python -m app.run                 real mode: reads outputs/ (run Person 1 and 2 first)
    python -m app.run --demo          demo mode: builds fictional demo data in demo_run/
    python -m app.run --demo --reset  demo mode, starting again from a clean demo
    python -m app.run --port 8001     another port

Then open http://127.0.0.1:8000 in your browser.
"""

import argparse
import asyncio
import logging
import shutil

import uvicorn

from .config import DEMO_BASE, ROOT, settings


class _QuietShutdown(logging.Filter):
    """Hide the traceback uvicorn prints when Ctrl+C cancels a request the browser still had open.
    Any other error is still shown."""

    def filter(self, record):
        exc = record.exc_info[1] if record.exc_info else None
        if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt)):
            return False
        return "graceful shutdown exceeded" not in record.getMessage()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="use fictional demo data in demo_run/")
    parser.add_argument("--reset", action="store_true", help="with --demo: delete demo_run/ first")
    parser.add_argument("--suffix", default=None, help='Person 1 file suffix: "", "_gmail" or "_unseen"')
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.demo:
        if args.reset and DEMO_BASE.exists():
            shutil.rmtree(DEMO_BASE)
        settings.configure(DEMO_BASE, demo=True, suffix="", mode="agent")
        from .demo_data import build_demo
        build_demo(settings.outputs)
    else:
        settings.configure(ROOT, outputs=ROOT / "outputs", suffix=args.suffix)

    # Is the port free? (an older Paper Trail window may still be running)
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", args.port)) == 0:
            raise SystemExit(f"Port {args.port} is already in use - probably an older Paper Trail window is "
                             f"still running. Close it (Ctrl+C in that window) or start with --port {args.port + 1}.")

    from . import service
    moved = service.upgrade_state()
    if moved is not None:
        print(f"Saved state upgraded to the new version: {moved} waiting card(s) moved over.")
    result = service.sync()
    print(f"Review queue: {result['added']} new card(s), {result['already_in_queue']} already waiting.")
    print(f"Open http://127.0.0.1:{args.port}  (Ctrl+C to stop)")

    from .main import app
    # lifespan="off": the app has no startup/shutdown hooks, and leaving it on prints a
    # CancelledError traceback on Ctrl+C. The short graceful timeout stops the server
    # promptly even if a browser tab still has a connection open.
    logging.getLogger("uvicorn.error").addFilter(_QuietShutdown())
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning",
                    lifespan="off", timeout_graceful_shutdown=2)
    except KeyboardInterrupt:
        pass
    print("Paper Trail stopped.")


if __name__ == "__main__":
    main()
