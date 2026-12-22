// SPDX-License-Identifier: Apache-2.0
// Compiled only inside the pinned Fabric etcdraft package.
package etcdraft

import (
	"os"
	"time"

	"code.cloudfoundry.org/clock"
	"github.com/hyperledger/fabric-protos-go/common"
)

// Only the chain's run goroutine touches this state. Keep the latest 24
// arrivals: older samples cannot affect either threshold (24 up, 16 down).
type localCutter struct {
	mode     string
	recent   []time.Time
	high     bool
	epoch    time.Time
	idle     clock.Timer
	alarm    <-chan time.Time
	arrivals []int64
}

func (c *Chain) newLocalCutter() *localCutter {
	l := &localCutter{}
	if c.channelID != "mychannel" {
		return l
	}
	mode := os.Getenv("ADAPTIVE_MODE")
	switch mode {
	case "rate", "idle":
		l.mode = mode
	case "off", "":
	default:
		c.logger.Panicf("Unknown ADAPTIVE_MODE %q", mode)
	}
	c.logger.Infof("FC_MODE %s", mode)
	return l
}

func (l *localCutter) observe(t time.Time) {
	for len(l.recent) > 0 && t.Sub(l.recent[0]) >= 200*time.Millisecond {
		l.recent = l.recent[1:]
	}
	if len(l.recent) == 24 {
		l.recent = l.recent[1:]
	}
	l.recent = append(l.recent, t)
	l.high = len(l.recent) >= 24 || (l.high && len(l.recent) >= 16)
}

func (l *localCutter) disarm() {
	if l.alarm != nil && !l.idle.Stop() {
		<-l.alarm
	}
	l.alarm = nil
}

func (l *localCutter) clear() {
	l.disarm()
	l.arrivals, l.recent, l.high = nil, nil, false
}

func (l *localCutter) emit(c *Chain, height uint64, n int, reason string) {
	if l.mode == "" {
		return
	}
	c.logger.Infof("FC_CUT %s %d %d %s %t %v", l.mode, height, c.clock.Now().UnixNano(), reason, l.high, l.arrivals[:n])
	l.arrivals = l.arrivals[n:]
}

// Let the stock cutter handle count, byte overflow and isolated envelopes
// first. A byte cut can return one batch AND leave the new message pending.
func (l *localCutter) received(c *Chain, height uint64, batches [][]*common.Envelope, pending bool) ([][]*common.Envelope, bool) {
	l.disarm()
	now := c.clock.Now()
	if l.epoch.IsZero() {
		l.epoch = now
	}
	l.arrivals = append(l.arrivals, l.epoch.UnixNano()+now.Sub(l.epoch).Nanoseconds())
	if l.mode == "rate" {
		l.observe(now)
	}
	for _, batch := range batches {
		reason := "bytes"
		if len(batch) == int(c.support.SharedConfig().BatchSize().MaxMessageCount) {
			reason = "max"
		}
		l.emit(c, height, len(batch), reason)
		height++
	}
	if !pending || l.high {
		return batches, pending
	}
	if l.mode == "rate" && len(l.arrivals) >= 10 {
		batch := c.support.BlockCutter().Cut()
		l.emit(c, height, len(batch), "local10")
		return append(batches, batch), false
	}
	if l.idle == nil {
		l.idle = c.clock.NewTimer(15 * time.Millisecond)
	} else {
		l.idle.Reset(15 * time.Millisecond)
	}
	l.alarm = l.idle.C()
	return batches, true
}
