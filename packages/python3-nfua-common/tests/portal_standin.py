#!/usr/bin/python3
"""Moved to nfua_common/testing/portal_standin.py (0.2.17). This stub keeps the old path working
for apps whose tests/fdcheck.py copy still starts <library>/tests/portal_standin.py; they move to
`from nfua_common.testing import fdcheck`."""
# nfua-harness: exempt (forwards to the stand-in service on the test's private bus)
import os
import runpy

runpy.run_path(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                            "nfua_common", "testing", "portal_standin.py"), run_name="__main__")
