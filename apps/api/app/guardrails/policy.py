"""
Deterministic safety net for shell commands.

The approval gate puts a human between the agent and the board; this is the second line, for the
few commands that are never what an operator means to run on an edge station: wiping the root or
home directory, formatting or overwriting a disk, a fork bomb. A rule refuses them even if someone
approves by mistake (or is tricked into it). It is deliberately small and conservative: it must not
get in the way of ordinary work such as `rm -rf build/` or `reboot`.
"""

import re
import shlex
from typing import Optional

# Directories whose recursive removal / ownership change bricks the board.
_PROTECTED = {
    "/", "/*", "/.", "/..", "~", "~/", "~/*", "$home", "$home/", "$home/*", "${home}",
    "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib32", "/lib64", "/opt", "/proc", "/root",
    "/run", "/sbin", "/srv", "/sys", "/usr", "/var", "/home/jetson", "/home/jetson/*",
}
_DISK_DEVICE = re.compile(r"/dev/(sd[a-z]|vd[a-z]|hd[a-z]|nvme\d|mmcblk\d|mtdblock\d)")
_FORK_BOMB = re.compile(r":\s*\(\s*\)\s*\{[^}]*:\s*\|\s*:")
_SEGMENT_SPLIT = re.compile(r"\|\||&&|;|\||&|\n")


def _norm(path: str) -> str:
    p = path.strip().strip("'\"").lower()
    while len(p) > 1 and p.endswith("/") and p not in ("/", "~/", "$home/"):
        p = p[:-1]
    return p


def _tokens(segment: str):
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def check_command(command: str) -> Optional[str]:
    """Return why the command is refused, or None when it may go ahead (after human approval)."""
    if not command or not command.strip():
        return None
    if _FORK_BOMB.search(command):
        return "fork bomb"
    if re.search(r"(^|[\s;&|])(mkfs(\.\w+)?|mke2fs|wipefs)\b", command):
        return "formatting a filesystem"
    if re.search(r"\bdd\b[^;&|]*\bof=\s*" + _DISK_DEVICE.pattern, command):
        return "overwriting a disk with dd"
    if re.search(r">\s*" + _DISK_DEVICE.pattern, command):
        return "writing directly to a disk device"

    for segment in _SEGMENT_SPLIT.split(command):
        tokens = _tokens(segment)
        # `sudo rm ...` / `env X=1 rm ...`: look at the command that actually runs
        while tokens and tokens[0] in ("sudo", "env", "nohup", "time", "command", "exec"):
            tokens = tokens[1:]
            while tokens and "=" in tokens[0] and not tokens[0].startswith("-"):
                tokens = tokens[1:]
        if not tokens:
            continue
        name = tokens[0].rsplit("/", 1)[-1]
        args = tokens[1:]
        flags = [a for a in args if a.startswith("-")]
        targets = [_norm(a) for a in args if not a.startswith("-")]
        recursive = any(f in ("--recursive",) or (not f.startswith("--") and ("r" in f.lower())) for f in flags)

        if name == "rm":
            if "--no-preserve-root" in flags:
                return "rm --no-preserve-root"
            if recursive and any(t in _PROTECTED for t in targets):
                return "recursive delete of a system or home directory"
        if name in ("chmod", "chown", "chgrp") and recursive and any(t in _PROTECTED for t in targets):
            return f"recursive {name} on a system directory"
        if name in ("mv", "cp") and any(t in ("/", "/*") for t in targets) and name == "mv":
            return "moving the root directory"
    return None
