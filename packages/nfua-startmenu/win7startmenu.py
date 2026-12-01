#!/usr/bin/env python3
"""Old name of the Start menu's script (before the NFUA rename, 2026-11-20): runs nfua-startmenu.py
in this same process (no second interpreter start, so a Start press stays as fast), with the same
arguments. Kept until every caller names the new file (the coordinator's wave 2 list)."""
import os
import runpy

runpy.run_path(os.path.join(os.path.dirname(os.path.realpath(__file__)), 'nfua-startmenu.py'), run_name='__main__')
