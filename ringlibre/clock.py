"""Turn ring timestamps into wall-clock time.

The ring counts deciseconds since its last boot. open_oura stores that raw
counter on every event, plus clock anchors that pair a ring timestamp with a
unix time:

* ``time_sync`` (tag 0x42), written when the host aligns the ring clock
* ``rtc_beacon`` (tag 0x85), a precise anchor seen on Ring 4 and 5
* phone anchors, exposed by open_oura as ``time_sync`` rows with
  ``"source": "phone"`` through the ``events_with_anchors`` view

A ``ring_start`` (tag 0x41) means the ring rebooted and the counter reset, so
anchors from before a reboot never date events after it. Events in a boot
segment with no anchor stay undated and are skipped, the same way open_oura's
own dashboard withholds them.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field

TAG_RING_START = 0x41
TAG_TIME_SYNC = 0x42
TAG_RTC_BEACON = 0x85
ANCHOR_TAGS = {TAG_TIME_SYNC, TAG_RTC_BEACON}

# Anything before 2020 is a ring that never had its clock set.
MIN_PLAUSIBLE_UNIX = 1_577_836_800


@dataclass
class _Segment:
    ts: list[int] = field(default_factory=list)
    unix: list[float] = field(default_factory=list)

    def add(self, ring_ts: int, unix_time: float) -> None:
        i = bisect_left(self.ts, ring_ts)
        self.ts.insert(i, ring_ts)
        self.unix.insert(i, unix_time)

    def to_unix(self, ring_ts: int) -> float | None:
        if not self.ts:
            return None
        i = bisect_left(self.ts, ring_ts)
        if i == 0:
            j = 0
        elif i == len(self.ts):
            j = len(self.ts) - 1
        else:
            j = i if self.ts[i] - ring_ts < ring_ts - self.ts[i - 1] else i - 1
        return self.unix[j] + (ring_ts - self.ts[j]) / 10.0


class RingClock:
    """Maps (segment, ring timestamp) pairs to unix seconds."""

    def __init__(self) -> None:
        self._segments: list[_Segment] = [_Segment()]

    @property
    def current_segment(self) -> int:
        return len(self._segments) - 1

    def note_ring_start(self) -> None:
        self._segments.append(_Segment())

    def add_anchor(self, segment: int, ring_ts: int, unix_time: float) -> None:
        if unix_time >= MIN_PLAUSIBLE_UNIX:
            self._segments[segment].add(ring_ts, unix_time)

    def to_unix(self, segment: int, ring_ts: int) -> float | None:
        return self._segments[segment].to_unix(ring_ts)
