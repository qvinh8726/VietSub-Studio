"""Desktop shell: everything tied to the operating system or to how the app is shipped.

Windows-only calls live in ``platform_win``; ``secrets`` wraps the OS secret store and
``updater`` replaces the installed executable. Nothing here imports Flask.
"""
