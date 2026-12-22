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
