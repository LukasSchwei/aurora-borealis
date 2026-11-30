"""PyInstaller frozen application entrypoint for Aurora Borealis."""

from aurora_borealis.main import main

if __name__ == "__main__":
    raise SystemExit(main())
