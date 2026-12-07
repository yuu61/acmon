package hrsleep

import (
	"testing"
	"time"
)

// TestSleepUntilNotEarly は、過ぎた期限ならすぐ戻り、先の期限なら期限より前には戻らないことを検証する。
func TestSleepUntilNotEarly(t *testing.T) {
	t.Parallel()

	var s Sleeper

	unpin := s.Pin()
	defer unpin()

	waits := []time.Duration{-time.Millisecond, 0, 50 * time.Microsecond, 300 * time.Microsecond, 2 * time.Millisecond}

	for _, d := range waits {
		deadline := time.Now().Add(d)
		s.SleepUntil(deadline)

		if now := time.Now(); now.Before(deadline) {
			t.Errorf("SleepUntil(now%+v) returned %v early", d, deadline.Sub(now))
		}
	}
}
