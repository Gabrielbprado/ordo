"""The window, `ordo gui`.

Only `ordo.gui.window` imports Qt, and only `ordo.cli.commands.gui` imports that,
once somebody asks for the window.  Qt is an optional extra: every other command
has to work without it, and should not pay for loading it.
"""
