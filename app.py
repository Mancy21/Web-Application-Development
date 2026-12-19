"""Entry point for the Donation Inventory Tracker web application."""

from __future__ import annotations

from backend.config import DATABASE_PATH, HOST, PORT
from backend.db import init_db
from backend.server import create_server


def main() -> None:
    init_db()
    server = create_server(HOST, PORT)
    print("Donation Inventory Tracker running")
    print(f"  URL:      http://{HOST}:{PORT}")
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
