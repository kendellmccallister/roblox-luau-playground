#!/usr/bin/env python3
"""Locate the Luau CLI and optional tools without machine-specific paths.

Search order for each tool:
  1. Environment variable (LUAU, LUAU_COMPILE, ROJO, SELENE, LUAU_LSP, FFMPEG)
  2. PATH (including .exe on Windows)
  3. This package's .tools/bin (filled by setup.sh / setup.bat)
  4. Common user install dirs (~/.aftman/bin, ~/.rokit/bin, ~/.cargo/bin, ~/.local/bin)

Missing optional tools return None so callers can skip with a clear note.
"""
from __future__ import annotations

import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_BIN = os.path.join(HERE, ".tools", "bin")

_USER_BINS = [
    TOOLS_BIN,
    os.path.expanduser("~/.aftman/bin"),
    os.path.expanduser("~/.rokit/bin"),
    os.path.expanduser("~/.foreman/bin"),
    os.path.expanduser("~/.cargo/bin"),
    os.path.expanduser("~/.local/bin"),
]


def _exe_names(name):
    names = [name]
    if os.name == "nt" and not name.lower().endswith(".exe"):
        names.append(name + ".exe")
    return names


def _is_runnable(path):
    if not path or not os.path.isfile(path):
        return False
    if os.name == "nt":
        return True
    return os.access(path, os.X_OK)


def find_tool(name, env_var=None):
    """Return an absolute path to `name`, or None."""
    if env_var:
        env = os.environ.get(env_var)
        if env and _is_runnable(env):
            return os.path.abspath(env)
        if env:
            # Allow LUAU=/path/to/dir
            for n in _exe_names(name):
                cand = os.path.join(env, n)
                if _is_runnable(cand):
                    return os.path.abspath(cand)
    for n in _exe_names(name):
        found = shutil.which(n)
        if found:
            return os.path.abspath(found)
    extra = os.environ.get("ROBLOX_QA_TOOLS")
    search = list(_USER_BINS)
    if extra:
        search.insert(0, extra)
        search.insert(1, os.path.join(extra, "bin"))
    for d in search:
        if not d:
            continue
        for n in _exe_names(name):
            cand = os.path.join(d, n)
            if _is_runnable(cand):
                return os.path.abspath(cand)
    return None


def find_luau():
    return find_tool("luau", "LUAU")


def find_luau_compile():
    p = find_tool("luau-compile", "LUAU_COMPILE")
    if p:
        return p
    # Some installs only ship `luau`; compile is optional.
    return None


def find_rojo():
    return find_tool("rojo", "ROJO")


def find_selene():
    return find_tool("selene", "SELENE")


def find_luau_lsp():
    return find_tool("luau-lsp", "LUAU_LSP")


def find_ffmpeg():
    return find_tool("ffmpeg", "FFMPEG")


def find_global_types():
    """Optional Roblox Luau type definitions for luau-lsp."""
    env = os.environ.get("LUAU_LSP_DEFINITIONS") or os.environ.get("ROBLOX_GLOBAL_TYPES")
    if env and os.path.isfile(env):
        return env
    candidates = [
        os.path.join(HERE, ".tools", "globalTypes.d.luau"),
        os.path.join(TOOLS_BIN, "globalTypes.d.luau"),
        os.path.expanduser("~/.luau-lsp/globalTypes.d.luau"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def font_candidates(bold=False):
    names_bold = [
        "DejaVuSans-Bold.ttf",
        "LiberationSans-Bold.ttf",
        "NotoSans-Bold.ttf",
        "segoeuib.ttf",
        "arialbd.ttf",
        "Arial Bold.ttf",
    ]
    names_reg = [
        "DejaVuSans.ttf",
        "LiberationSans-Regular.ttf",
        "NotoSans-Regular.ttf",
        "segoeui.ttf",
        "arial.ttf",
        "Arial.ttf",
    ]
    names = names_bold if bold else names_reg
    dirs = [
        "/usr/share/fonts/truetype/dejavu",
        "/usr/share/fonts/truetype/liberation",
        "/usr/share/fonts/truetype/noto",
        "/usr/share/fonts/TTF",
        "/Library/Fonts",
        "/System/Library/Fonts/Supplemental",
        os.path.expandvars(r"%WINDIR%\Fonts") if os.name == "nt" else "",
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
        os.path.expanduser("~/Library/Fonts"),
        os.path.join(HERE, ".tools", "fonts"),
    ]
    out = []
    for d in dirs:
        if not d:
            continue
        for n in names:
            out.append(os.path.join(d, n))
    return out


def missing_luau_message():
    setup = "setup.bat" if os.name == "nt" else "./setup.sh"
    return (
        "The Luau CLI (`luau`) was not found.\n"
        "Run %s from the roblox-qa folder (or the repo root) to download it from the official\n"
        "Luau GitHub releases, or put `luau` on your PATH / set the LUAU environment variable."
        % setup
    )


def python_exe():
    return sys.executable or ("python" if os.name == "nt" else "python3")
