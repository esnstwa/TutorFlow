"""Review repeat policy: continue whole warmup blocks until all modes qualify."""

from collections import defaultdict
from statistics import median

MAX_WARMUP = 12
MEASURED = 5


def warmed(values, minimum_drop=0.0):
    recent = values[-3:]
    return (len(values) >= 4 and len(recent) == 3
            and (max(recent) - min(recent)) / median(recent) <= .20
            and not (recent[0] > recent[1] > recent[2]
                     and (recent[0] - recent[2]) / recent[0] >= minimum_drop))


def warmed_io(values):
    recent = values[-6:]
    if len(recent) < 6:
        return False
    center = sorted(recent)[1:-1]
    return (max(center) - min(center)) / median(recent) <= .25 and median(recent[3:]) >= .95 * median(recent[:3])


def review_blocks(modes, *, admission=None, ordered=None, minimum_drop=0.0, infrastructure=False):
    """Send each mode's wall or unchanged latency statistic back to the generator."""
    history = defaultdict(list)
    warmup = True
    block = measurements = 0
    while measurements < MEASURED:
        if admission:
            admission()
        offset = block % len(modes)
        order = ordered(block) if ordered else modes[offset:] + modes[:offset]
        for mode in order:
            value = yield block, mode, warmup
            if warmup:
                history[mode].append(value)
        block += 1
        if warmup:
            if all(warmed_io(history[mode]) if infrastructure else
                   warmed(history[mode], minimum_drop) for mode in modes):
                warmup = False
            elif block == (16 if infrastructure else MAX_WARMUP):
                raise RuntimeError("Warmup criterion not reached; diagnostic series retained")
        else:
            measurements += 1


def observe(generator):
    """Provide one callback per observation to deliver the measured value."""
    value = None
    while True:
        try:
            block, mode, warming = generator.send(value)
        except StopIteration:
            return

        def record(seconds):
            nonlocal value
            value = seconds

        value = None
        yield block, mode, warming, record
        if value is None or value <= 0:
            raise RuntimeError("Timing observation was not recorded")
