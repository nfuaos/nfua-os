#!/usr/bin/python3
"""Logic test of the self-test window's counting (no window)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from selftest import Counter
passed = failed = 0


def check(name, ok, detail=''):
    global passed, failed
    if ok:
        passed += 1; print('PASS: %s' % name)
    else:
        failed += 1; print('FAIL: %s %s' % (name, detail))


c = Counter()
check('nothing yet: asks to roll the wheel', 'Roll the wheel' in c.verdict(3))
for _ in range(20):
    c.add(360, 3)
for _ in range(20):
    c.add(-360, 3)
check('40 notches at factor 3: 40 events, 120 steps, none irregular', c.events == 40 and c.steps == 120 and c.irregular == 0, str(vars(c)))
check('verdict OK names notches and steps', c.verdict(3).startswith('OK') and '40 notches' in c.verdict(3) and '3 steps' in c.verdict(3), c.verdict(3))
c.add(120, 3)
check('one plain event at factor 3 is irregular', c.irregular == 1 and c.verdict(3).startswith('NOT exact'), c.verdict(3))
c.reset()
for _ in range(10):
    c.add(120, 1)
check('factor 1: 10 events of one step are exact', c.irregular == 0 and c.steps == 10 and 'exactly 1 step.' in c.verdict(1), c.verdict(1))
c.reset(); c.add(120, None)
check('helper not running: says so, counts anyway', c.events == 1 and 'not running' in c.verdict(None))
c.reset(); c.add(0, 3)
check('an event with no vertical movement is not counted', c.events == 0)
c.reset(); c.add(1200, 10); c.add(-1200, 10)
check('factor 10 up and down', c.irregular == 0 and c.units_up == 1200 and c.units_down == 1200)
c.reset(); c.add(180, 3)
check('a fractional event is reported with its size', c.irregular == 1 and '1.5 x 1' in c.verdict(3), c.verdict(3))
print('%d passed, %d failed' % (passed, failed))
sys.exit(1 if failed else 0)
