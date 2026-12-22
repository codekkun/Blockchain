// SPDX-License-Identifier: Apache-2.0
package etcdraft

import (
	"testing"
	"time"

	"code.cloudfoundry.org/clock/fakeclock"
)

func TestLocalRateWindow(t *testing.T) {
	var l localCutter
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
	if len(l.recent) != 24 || !l.high {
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
	l := &localCutter{mode: "rate"}
	l.received(c, 1, nil, true)
	clk.Increment(10 * time.Millisecond)
	l.received(c, 1, nil, true)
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
	l.received(c, 2, nil, true)
	l.clear()
	clk.Increment(time.Second)
	if l.alarm != nil || len(l.arrivals) != 0 {
		t.Fatal("pending after clear")
	}
}
