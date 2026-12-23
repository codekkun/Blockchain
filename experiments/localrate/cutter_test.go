// SPDX-License-Identifier: Apache-2.0
package etcdraft

import (
	"testing"
	"time"

	"code.cloudfoundry.org/clock/fakeclock"
)

func TestLocalRateWindow(t *testing.T) {
	l := testCutter(t, "rate")
	base := time.Unix(0, 0)
	for i := 0; i < 24; i++ {
		l.observe(base.Add(time.Duration(i) * time.Millisecond))
		if l.high != (i == 23) {
			t.Fatal("wrong promotion threshold", i)
		}
	}
	l.observe(base.Add(208 * time.Millisecond))
	if !l.high || len(l.recent) != 16 {
		t.Fatal("must retain high at 80 TPS")
	}
	l.observe(base.Add(210 * time.Millisecond))
	if l.high || len(l.recent) != 15 {
		t.Fatal("must drop below 80 TPS")
	}
	for i := 0; i < 1000; i++ {
		l.observe(base.Add(time.Second))
	}
	if len(l.recent) != 200 || !l.high {
		t.Fatal("unbounded window")
	}
	l.clear()
	if l.high || len(l.recent) != 0 {
		t.Fatal("leadership reset")
	}
}

func TestLocalIdleResetAndCancel(t *testing.T) {
	clk := fakeclock.NewFakeClock(time.Unix(0, 0))
	c := &Chain{clock: clk}
	l := testCutter(t, "rate")
	l.received(c, 1, nil, true, 0)
	clk.Increment(10 * time.Millisecond)
	l.received(c, 1, nil, true, 0)
	clk.Increment(5 * time.Millisecond)
	select {
	case <-l.alarm:
		t.Fatal("stale tick")
	default:
	}
	clk.Increment(10 * time.Millisecond)
	select {
	case <-l.alarm:
		l.alarm = nil
	default:
		t.Fatal("missing tick")
	}
	l.clear()
	l.received(c, 2, nil, true, 0)
	l.clear()
	clk.Increment(time.Second)
	if l.alarm != nil || len(l.arrivals) != 0 {
		t.Fatal("pending after clear")
	}
}

func testCutter(t *testing.T, mode string) *localCutter {
	t.Helper()
	cfg, err := parseLocalSettings(mode, func(string) string { return "" })
	if err != nil {
		t.Fatal(err)
	}
	return &localCutter{mode: mode, localSettings: cfg}
}

func TestLocalRate2Window(t *testing.T) {
	l := testCutter(t, "rate2")
	start := time.Unix(0, 0)
	for i := 1; i <= 32; i++ {
		l.observe(start)
		if (i == 32) != l.high {
			t.Fatal("32 to enter high", i)
		}
	}
	for i := 1; i <= 22; i++ {
		l.observe(start.Add(200 * time.Millisecond))
	}
	if !l.high {
		t.Fatal("previous window still high")
	}
	l.observe(start.Add(400 * time.Millisecond))
	if l.high {
		t.Fatal("both windows below 23")
	}
	l.clear()
	for i := 0; i < 32; i++ {
		l.observe(start)
	}
	for i := 0; i < 23; i++ {
		l.observe(start.Add(200 * time.Millisecond))
	}
	l.observe(start.Add(400 * time.Millisecond))
	if !l.high {
		t.Fatal("must retain at exactly 115 TPS")
	}
}

func TestLocalRate2Targets(t *testing.T) {
	l := testCutter(t, "rate2")
	l.high = true
	for _, tc := range [][3]int{{32, 0, 20}, {50, 0, 25}, {51, 1, 26}, {80, 0, 40}, {125, 1, 50}, {50, 2, 50}} {
		if n, d := l.choice(tc[0], tc[1]); n != tc[2] || d != 0 {
			t.Fatal(tc, n, d)
		}
	}
	l.high = false
	l.sparseMS = 3
	l.singles = 2
	if n, d := l.choice(7, 0); n != 10 || d != 3 {
		t.Fatal(n, d)
	}
	if n, d := l.choice(8, 0); n != 10 || d != 15 {
		t.Fatal(n, d)
	}
	l.singles = 1
	if _, d := l.choice(4, 0); d != 15 {
		t.Fatal(d)
	}
}

func TestLocalSettings(t *testing.T) {
	for key, value := range map[string]string{"WINDOW_MS": "0", "DOWN_TPS": "160", "UP_TPS": "xx", "IDLE_MS": "-1", "TARGET_FILL_MS": "1", "DOWN_WINDOWS": "3", "SPARSE_IDLE_MS": "25"} {
		_, err := parseLocalSettings("rate2", func(name string) string {
			if name == "ADAPTIVE_"+key {
				return value
			}
			return ""
		})
		if err == nil {
			t.Fatal("invalid value accepted", key)
		}
	}
	options := map[string]string{"ADAPTIVE_WINDOW_MS": "250", "ADAPTIVE_UP_TPS": "170", "ADAPTIVE_DOWN_TPS": "100", "ADAPTIVE_IDLE_MS": "0", "ADAPTIVE_TARGET_FILL_MS": "80"}
	cfg, err := parseLocalSettings("rate2", func(key string) string { return options[key] })
	if err != nil || cfg != (localSettings{250, 170, 100, 80, 0, 0, 2}) {
		t.Fatal(cfg, err)
	}
}

func TestLocalRecoveryWave(t *testing.T) {
	for _, mode := range []string{"rate30", "rate50", "rate3", "rate31"} {
		clk := fakeclock.NewFakeClock(time.Unix(1, 0))
		c := &Chain{clock: clk}
		l := testCutter(t, mode)
		l.epoch = clk.Now()
		for i := 0; i < 32; i++ {
			l.observe(clk.Now())
		}
		l.pause(c)
		clk.Increment(1500 * time.Millisecond)
		l.resume(c)
		// A full ten-request flush in 0.2 ms must not call Cut().
		for i := 0; i < 10; i++ {
			l.received(c, 1, nil, true, 0)
			clk.Increment(20 * time.Microsecond)
		}
		if !l.high || l.stalls[0] != 1500000000 || l.stalls[1] != 0 || l.alarm != nil {
			t.Fatal("flow-controlled gap was treated as idle", mode)
		}
		l.clear()
		for i := 0; i < 32; i++ {
			l.observe(clk.Now())
		}
		clk.Increment(1500 * time.Millisecond)
		l.received(c, 1, nil, true, 0)
		if l.high {
			t.Fatal("real idle gap pinned high")
		}
		l.clear()
	}
}

func TestLocalV31Windows(t *testing.T) {
	l := testCutter(t, "rate31")
	now := time.Unix(1, 0)
	for n := 1; n <= 32; n++ {
		size, delay := l.decide(now, now.UnixNano(), 0)
		if delay != 0 || (n < 32 && size != 10) || (n == 32 && size != 50) {
			t.Fatal(n, size, delay)
		}
	}
	l.observe(now.Add(1399 * time.Millisecond))
	if !l.high {
		t.Fatal("premature demotion")
	}
	l.observe(now.Add(1400 * time.Millisecond))
	if l.high {
		t.Fatal("expired samples retained")
	}
	for n := 0; n < 400; n++ {
		l.observe(now.Add(2 * time.Second))
	}
	if !l.high || len(l.recent) != 200 {
		t.Fatal("bounded history did not preserve pressure")
	}
}

func TestLocalV3SparseGate(t *testing.T) {
	l := testCutter(t, "rate3")
	now := time.Unix(1, 0)
	for n := 1; n <= 32; n++ {
		size, delay := l.decide(now, now.UnixNano(), 1)
		if (n < 12 && delay != 15) || (n >= 12 && delay != 0) ||
			(n < 32 && size != 10) || (n == 32 && size != 50) {
			t.Fatal(n, size, delay)
		}
		l.arrivals = append(l.arrivals, now.UnixNano())
		now = now.Add(time.Millisecond)
	}
}

func TestLocalFastPromotionBoundaries(t *testing.T) {
	for _, tc := range []struct {
		age, span, pressure int
		high                bool
	}{
		{100, 2, 0, false}, {500, 2, 0, false}, {30, 1, 0, false}, {29, 1, 0, true},
		{100, 1, 1, true}, {29, 25, 1, false}, {29, 24, 0, true},
	} {
		l := testCutter(t, "rate30")
		now := time.Unix(1, 0)
		l.lastCut = now.Add(-time.Duration(tc.age) * time.Millisecond).UnixNano()
		l.arrivals = make([]int64, 9)
		l.arrivals[0] = now.Add(-time.Duration(tc.span) * time.Millisecond).UnixNano()
		size, _ := l.decide(now, now.UnixNano(), tc.pressure)
		if l.high != tc.high || (size == 30) != tc.high {
			t.Fatal(tc, size)
		}
	}
}

func TestLocalBlockLockDeadline(t *testing.T) {
	clk := fakeclock.NewFakeClock(time.Unix(1, 0))
	c := &Chain{clock: clk}
	l := testCutter(t, "rate30")
	l.epoch = clk.Now()
	for i := 0; i < 32; i++ {
		l.observe(clk.Now())
	}
	for _, p := range []int{0, 2, 0} {
		l.received(c, 1, nil, true, p)
		clk.Increment(39 * time.Millisecond)
	}
	if !l.locked || l.targets[0] != 30 || l.targets[1] != 50 || l.targets[2] != 50 {
		t.Fatal(l.targets)
	}
	select {
	case <-l.alarm:
		t.Fatal("early timer")
	default:
	}
	clk.Increment(3 * time.Millisecond)
	select {
	case <-l.alarm:
		l.alarm = nil
	default:
		t.Fatal("deadline extended")
	}
	l.clear()
	if l.locked || l.protectUntil != 0 || l.alarm != nil {
		t.Fatal("stale guard")
	}
}
