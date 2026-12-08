"""PyInstaller entry point (absolute import; __main__.py uses a relative one)."""
import sys

from bluetti_pc.app import main

sys.exit(main())
