"""Finds Node.js, which runs the universe skill's script and draws the animated texts."""

import shutil

INSTALL = "winget install --id OpenJS.NodeJS.LTS --exact"


class ToolError(Exception):
    """A script could not run, or did not do its work. The message is for the owner."""


def check_node() -> str:
    program = shutil.which("node")
    if program is None:
        raise ToolError(
            "Node.js is not installed, and the universe skill and the animated texts need it. Run"
            f" in PowerShell: {INSTALL}. Then start the app again from a new window"
        )
    return program
