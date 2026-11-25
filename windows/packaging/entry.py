"""PyInstaller entry point; uses an absolute package import for reliable freezing."""
from vocabcast.app import main

raise SystemExit(main())

