// SPDX-License-Identifier: Apache-2.0
// Compiled only inside the pinned Fabric etcdraft package.
package etcdraft

import (
	"fmt"
	"os"
	"strconv"
	"time"

	"code.cloudfoundry.org/clock"
	"github.com/hyperledger/fabric-protos-go/common"
)

// Values are loaded once for the experiment channel, never from a future schedule.
type localSettings struct {
	window, up, down, fill, idleMS, sparseMS, downWindows int
}

func parseLocalSettings(mode string, get func(string) string) (localSettings, error) {
	cfg := localSettings{200, 120, 80, 0, 15, 0, 1}
	maxWindows := 2
	if mode == "rate31" {
		cfg = localSettings{200, 160, 115, 0, 0, 0, 7}
		maxWindows = 7
	}
	if mode == "rate2" || mode == "rate30" || mode == "rate50" || mode == "rate3" {
		cfg = localSettings{200, 160, 115, 100, 15, 0, 2}
		if mode != "rate2" {
			cfg.fill = 0
		}
	}
	for _, opt := range []struct {
		name   string
		value  *int
		lo, hi int
	}{
		{"WINDOW_MS", &cfg.window, 10, 1000},
		{"UP_TPS", &cfg.up, 1, 2000},
		{"DOWN_TPS", &cfg.down, 1, 2000},
		{"TARGET_FILL_MS", &cfg.fill, 0, 1000},
		{"IDLE_MS", &cfg.idleMS, 0, 1000},
		{"SPARSE_IDLE_MS", &cfg.sparseMS, 0, 1000},
		{"DOWN_WINDOWS", &cfg.downWindows, 1, maxWindows},
	} {
		key := "ADAPTIVE_" + opt.name
		if raw := get(key); raw != "" {
			n, err := strconv.Atoi(raw)
			if err != nil || n < opt.lo || n > opt.hi {
				return cfg, fmt.Errorf("invalid %s=%q", key, raw)
			}
			*opt.value = n
		}
	}
	if cfg.down >= cfg.up || cfg.sparseMS > cfg.idleMS ||
		cfg.window*cfg.up > 200*1000 || cfg.downWindows*cfg.window*cfg.down > 200*1000 ||
		(cfg.fill > 0 && cfg.fill*200 < cfg.window*50) {
		return cfg, fmt.Errorf("incompatible thresholds, idle time or sample bound: %+v", cfg)
	}
	return cfg, nil
}

// Only the chain's run goroutine accesses the windows, block counters and timer.
type localCutter struct {
	mode string
	localSettings
	recent                          []time.Time
	high                            bool
	epoch                           time.Time
	idle                            clock.Timer
	alarm                           <-chan time.Time
	arrivals                        []int64
	inflight, targets, delays       []int
	singles                         int
	pausedAt                        time.Time
	pausedNS, lastCut, protectUntil int64
	stalls                          []int64
	locked                          bool
}

func (c *Chain) newLocalCutter() *localCutter {
	l := &localCutter{}
	if c.channelID != "mychannel" {
		return l
	}
	mode := os.Getenv("ADAPTIVE_MODE")
	switch mode {
	case "rate", "rate2", "idle", "rate30", "rate50", "rate3", "rate31":
		l.mode = mode
		cfg, err := parseLocalSettings(mode, os.Getenv)
		if err != nil {
			c.logger.Panicf("Local cutter: %v", err)
		}
		l.localSettings = cfg
	case "off", "":
	default:
		c.logger.Panicf("Unknown ADAPTIVE_MODE %q", mode)
	}
	c.logger.Infof("FC_MODE %s %d %d %d %d %d %d %d", mode, l.window, l.up, l.down, l.fill, l.idleMS, l.sparseMS, l.downWindows)
	return l
}

// A high state ends only if every trailing, nonoverlapping window is low.
// With the configured bound, 200 arrivals already guarantee a non-low window.
func (l *localCutter) observe(t time.Time) int {
	w := time.Duration(l.window) * time.Millisecond
	for len(l.recent) > 0 && t.Sub(l.recent[0]) >= time.Duration(l.downWindows)*w {
		l.recent = l.recent[1:]
	}
	if len(l.recent) >= 200 {
		l.recent = l.recent[1:]
	}
	l.recent = append(l.recent, t)
	n := len(l.recent)
	for n > 0 && t.Sub(l.recent[len(l.recent)-n]) >= w {
		n--
	}
	if l.high && l.downWindows > 2 {
		var counts [7]int
		l.high = false
		for i := len(l.recent) - 1; i >= 0; i-- {
			bucket := int(t.Sub(l.recent[i]) / w)
			counts[bucket]++
			if counts[bucket]*1000 >= l.down*l.window {
				l.high = true
				break
			}
		}
	} else if l.high {
		l.high = n*1000 >= l.down*l.window || (len(l.recent)-n)*1000 >= l.down*l.window
	} else {
		l.high = n*1000 >= l.up*l.window
	}
	return n
}

func (l *localCutter) choice(n, inflight int) (int, int) {
	if l.mode == "idle" {
		return 50, l.idleMS
	}
	if !l.high {
		// Under a CPU quota, allow the short timer only for sparse arrivals.
		if l.mode == "rate3" && n*1000 >= 60*l.window {
			return 10, 0
		}
		if l.sparseMS > 0 && n*1000 < 40*l.window && l.singles >= 2 {
			return 10, l.sparseMS
		}
		return 10, l.idleMS
	}
	// This is Raft pressure, not the Peer validation backlog.
	if l.mode == "rate30" {
		l.locked = l.locked || inflight >= 2
		if !l.locked {
			return 30, 0
		}
		return 50, 0
	}
	if l.mode == "rate50" || l.mode == "rate3" || l.mode == "rate31" {
		return 50, 0
	}
	if inflight >= 2 || l.fill == 0 {
		return 50, 0
	}
	size := (n*l.fill + l.window - 1) / l.window
	if size < 20 {
		size = 20
	}
	if size > 50 {
		size = 50
	}
	return size, 0
}

// Measure only backpressure stops made by the Raft block limit. Time between
// arrivals also includes upstream idle time and is not a measure of this stop.
func (l *localCutter) pause(c *Chain) {
	if l.mode != "" && l.pausedAt.IsZero() {
		l.pausedAt = c.clock.Now()
	}
}

func (l *localCutter) resume(c *Chain) {
	if !l.pausedAt.IsZero() {
		l.pausedNS += c.clock.Now().Sub(l.pausedAt).Nanoseconds()
		l.pausedAt = time.Time{}
	}
}

func (l *localCutter) decide(now time.Time, stamp int64, inFlight int) (int, int) {
	if l.mode == "idle" {
		return l.choice(0, inFlight)
	}
	wasHigh := l.high
	w := int64(l.window) * int64(time.Millisecond)
	gap := len(l.recent) > 0 && now.Sub(l.recent[len(l.recent)-1]).Nanoseconds() >= w
	n := l.observe(now)
	if l.mode == "rate30" || l.mode == "rate50" || l.mode == "rate3" || l.mode == "rate31" {
		// V3 keeps restart protection but a short synchronous W1 wave alone
		// cannot promote the cutter, even with an outstanding block.
		restart := wasHigh && gap && (inFlight > 0 || l.pausedNS >= w)
		wave := (l.mode == "rate30" || l.mode == "rate50") && !l.high && len(l.arrivals) == 9 && stamp-l.arrivals[0] < int64(25*time.Millisecond) &&
			(inFlight > 0 || (l.lastCut != 0 && stamp-l.lastCut < int64(30*time.Millisecond)))
		if restart || wave {
			l.protectUntil = stamp + w
		}
		l.high = l.high || l.locked || stamp < l.protectUntil
	}
	return l.choice(n, inFlight)
}

// The deadline is relative to the first request, never extended on arrivals.
func (l *localCutter) guardWait(stamp int64) time.Duration {
	return 120*time.Millisecond - time.Duration(stamp-l.arrivals[0])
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
	l.inflight, l.targets, l.delays = nil, nil, nil
	l.pausedAt, l.stalls, l.locked = time.Time{}, nil, false
	l.pausedNS, l.lastCut, l.protectUntil = 0, 0, 0
	l.singles = 0
}

func (l *localCutter) emit(c *Chain, height uint64, n int, reason string) {
	if l.mode == "" {
		return
	}
	now := c.clock.Now()
	stamp := l.epoch.UnixNano() + now.Sub(l.epoch).Nanoseconds()
	c.logger.Infof("FC_CUT %s %d %d %s %t %v %v %v %v %v", l.mode, height, stamp, reason, l.high, l.arrivals[:n], l.inflight[:n], l.targets[:n], l.delays[:n], l.stalls[:n])
	l.lastCut, l.stalls, l.locked = stamp, l.stalls[n:], false
	if n == 1 && !l.high {
		l.singles++
	} else {
		l.singles = 0
	}
	l.arrivals = l.arrivals[n:]
	l.inflight, l.targets, l.delays = l.inflight[n:], l.targets[n:], l.delays[n:]
}

// Native count, byte overflow and configuration cuts retain priority.
func (l *localCutter) received(c *Chain, height uint64, batches [][]*common.Envelope, pending bool, inFlight int) ([][]*common.Envelope, bool) {
	l.disarm()
	now := c.clock.Now()
	if l.epoch.IsZero() || len(l.arrivals) == 0 && len(l.recent) > 0 && now.Sub(l.recent[len(l.recent)-1])-time.Duration(l.pausedNS) >= 2*time.Second && inFlight == 0 {
		// Re-anchor between trials, never in the middle of a pending block.
		l.epoch = now
		l.singles = 0
		l.lastCut, l.protectUntil = 0, 0
		l.pausedNS, l.high = 0, false
	}
	stamp := l.epoch.UnixNano() + now.Sub(l.epoch).Nanoseconds()
	target, delay := l.decide(now, stamp, inFlight)
	l.stalls = append(l.stalls, l.pausedNS)
	l.pausedNS = 0
	l.arrivals = append(l.arrivals, stamp)
	l.inflight = append(l.inflight, inFlight)
	l.targets = append(l.targets, target)
	l.delays = append(l.delays, delay)
	for _, batch := range batches {
		reason := "bytes"
		if len(batch) == int(c.support.SharedConfig().BatchSize().MaxMessageCount) {
			reason = "max"
		}
		l.emit(c, height, len(batch), reason)
		height++
	}
	if !pending {
		return batches, false
	}
	if len(l.arrivals) >= target {
		batch := c.support.BlockCutter().Cut()
		reason := "local10"
		if l.high {
			reason = "fill"
		}
		l.emit(c, height, len(batch), reason)
		return append(batches, batch), false
	}
	d := time.Duration(delay) * time.Millisecond
	if l.locked {
		d = l.guardWait(stamp)
		if d <= 0 {
			batch := c.support.BlockCutter().Cut()
			l.emit(c, height, len(batch), "pressure")
			return append(batches, batch), false
		}
	}
	if d > 0 {
		if l.idle == nil {
			l.idle = c.clock.NewTimer(d)
		} else {
			l.idle.Reset(d)
		}
		l.alarm = l.idle.C()
	}
	return batches, true
}
