"""Builtin tools module.

This module contains all the built-in tools available to the Jarvis system.
Each tool is implemented using the common Tool interface for consistency.
"""

# Import all tool classes
from .screenshot import ScreenshotTool, ScreenUnderstandTool
from .web_search import WebSearchTool
from .local_files import LocalFilesTool
from .fetch_web_page import FetchWebPageTool
from .nutrition.log_meal import LogMealTool
from .nutrition.fetch_meals import FetchMealsTool
from .nutrition.delete_meal import DeleteMealTool
from .weather import WeatherTool
from .stop import StopTool
from .system_desktop import (
    SystemInfoTool,
    DesktopContextTool,
    WindowControlTool,
    ProcessControlTool,
)
from .file_search import FileSearchTool
from .shell_run import ShellRunTool
from .input_control import MediaControlTool, TypeTextTool
from .system_session import SystemPowerTool, SystemSettingsTool

# Import supporting functions that may still be used elsewhere

__all__ = [
    # Tool classes
    'ScreenshotTool',
    'ScreenUnderstandTool',
    'WebSearchTool',
    'LocalFilesTool',
    'FileSearchTool',
    'FetchWebPageTool',
    'LogMealTool',
    'FetchMealsTool',
    'DeleteMealTool',
    'WeatherTool',
    'StopTool',
    'SystemInfoTool',
    'DesktopContextTool',
    'WindowControlTool',
    'ProcessControlTool',
    'ShellRunTool',
    'MediaControlTool',
    'TypeTextTool',
    'SystemPowerTool',
    'SystemSettingsTool',
]
