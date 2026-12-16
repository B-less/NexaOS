"""Headless tests for NexaOS shared visual helpers.

Run: python3 common/tests/test_visuals.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nexa_common.visuals import clamp_fraction

failures = []


def check(label, condition):
    print(("PASS " if condition else "FAIL ") + label)
    if not condition:
        failures.append(label)


check("zero remains zero", clamp_fraction(0) == 0.0)
check("one remains one", clamp_fraction(1) == 1.0)
check("values above one are clamped", clamp_fraction(1.7) == 1.0)
check("negative values are clamped", clamp_fraction(-0.4) == 0.0)
check("numeric strings are accepted", clamp_fraction("0.25") == 0.25)

for invalid in (None, "not-a-number", float("nan"), float("inf"), -float("inf")):
    try:
        clamp_fraction(invalid)
    except ValueError:
        passed = True
    else:
        passed = False
    check("invalid or non-finite values are rejected: {!r}".format(invalid), passed)

print("\n{} failure(s)".format(len(failures)))
sys.exit(1 if failures else 0)
