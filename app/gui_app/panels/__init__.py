"""The window's panels, one file each.

Every module has a ``build(win)`` that creates its controls, stores them on the
window under the names the mixins use (``win.play_button`` and so on), wires
their signals and returns the finished panel. layout.py puts the panels
together. Panels hold no editing logic of their own.
"""
