//go:build linux

package hrsleep

import (
	"runtime"
	"testing"
	"time"

	"golang.org/x/sys/unix"
)

func timerSlackNow(t *testing.T) int {
	t.Helper()

	v, err := unix.PrctlRetInt(unix.PR_GET_TIMERSLACK, 0, 0, 0, 0)
	if err != nil {
		t.Fatalf("PR_GET_TIMERSLACK: %v", err)
	}

	return v
}

// TestPinTimerSlack は Pin がスレッドの timer slack を timerSlack にし、解除で元に戻すことを検証する。
func TestPinTimerSlack(t *testing.T) {
	t.Parallel()

	// Pin を解いたあとも同じスレッドで timer slack を読むため、外側でも固定しておく。
	runtime.LockOSThread()

	defer runtime.UnlockOSThread()

	before := timerSlackNow(t)
	unpin := Sleeper{}.Pin()

	if got := timerSlackNow(t); got != timerSlack {
		t.Errorf("timer slack while pinned = %d ns, want %d", got, timerSlack)
	}

	unpin()

	if got := timerSlackNow(t); got != before {
		t.Errorf("timer slack after unpin = %d ns, want %d (restored)", got, before)
	}
}

// TestSleepUntilSubMillisecond は 125 µs 周期（8 kSPS）で眠ったとき、time.Sleep のように約 1 ms に
// 切り上がらないことを検証する。負荷で遅れることはあり得るので、半数以上が 500 µs 以内に起きれば良しとする。
func TestSleepUntilSubMillisecond(t *testing.T) {
	t.Parallel()

	const (
		period = 125 * time.Microsecond
		rounds = 400
		limit  = 500 * time.Microsecond
	)

	var s Sleeper

	unpin := s.Pin()
	defer unpin()

	prompt := 0
	next := time.Now()

	for range rounds {
		next = next.Add(period)
		s.SleepUntil(next)

		if late := time.Since(next); late <= limit {
			prompt++
		} else {
			next = time.Now() // 遅れを持ち越さない
		}
	}

	if prompt < rounds/2 {
		t.Errorf("woke within %v of the deadline %d/%d times, want at least half", limit, prompt, rounds)
	}
}
