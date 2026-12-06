"""PyInstaller entry point for the mizink GUI.

`mizink/gui.py` uses relative imports, so it cannot be the `Analysis` script
directly. This tiny launcher is what `mizink-gui.spec` points at.
"""

from mizink.gui import main

if __name__ == "__main__":
    main()
