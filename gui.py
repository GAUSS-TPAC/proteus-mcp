"""Live Proteus GUI control: picks the backend for the current platform.

Windows drives PDS.EXE through Win32; Linux drives it under Wine with xdotool.
Both expose the same functions, re-exported here for server.py.
"""
from env import IS_WINDOWS

if IS_WINDOWS:
    from gui_windows import (  # noqa: F401
        backup_pdsprj, close_proteus, focus_proteus, gui_click, gui_keys, gui_type,
        launch_proteus, list_proteus_windows, screenshot_proteus, sim_control,
    )
else:
    from gui_linux import (  # noqa: F401
        backup_pdsprj, close_proteus, focus_proteus, gui_click, gui_keys, gui_type,
        launch_proteus, list_proteus_windows, screenshot_proteus, sim_control,
    )
