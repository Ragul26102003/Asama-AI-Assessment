"""Runner entry point for the Windows-compatible Redis Streams worker."""

from backend.app.events.worker import main

if __name__ == "__main__":
    main()
