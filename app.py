"""Entry point for the Donation Inventory Tracker web application."""

from __future__ import annotations

import os
from backend.config import DATABASE_PATH, HOST, PORT
from backend.db import init_db
from backend.server import create_server


def main() -> None:
    host = "0.0.0.0" if os.environ.get("PORT") else HOST
    port = int(os.environ.get("PORT", PORT))
    init_db()
    server = create_server(host, port)
    print("Donation Inventory Tracker running")
    print(f"  URL:      http://{host}:{port}")
    print(f"  Database: {DATABASE_PATH}")
    print("  Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down gracefully...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
