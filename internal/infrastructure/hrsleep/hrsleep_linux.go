//go:build linux

package hrsleep

import (
	"errors"
	"log"
	"runtime"
	"time"

	"golang.org/x/sys/unix"
)

// timerSlack は眠りに許す遅れ[ns]。Linux の既定は 50 µs で、125 µs 周期では取りこぼしが増える。
const timerSlack = 1

// Pin は呼び出したゴルーチンを今の OS スレッドに固定し、そのスレッドの timer slack を timerSlack にする。
// timer slack はスレッドごとの設定なので、固定しないと別のスレッドに移ったときに効かなくなる。
// 戻り値の関数で timer slack を戻し、固定を解く。設定できなければ警告し、既定の timer slack のまま眠る。
func (Sleeper) Pin() func() {
	runtime.LockOSThread()

	prev, err := unix.PrctlRetInt(unix.PR_GET_TIMERSLACK, 0, 0, 0, 0)
	if err == nil {
		err = unix.Prctl(unix.PR_SET_TIMERSLACK, timerSlack, 0, 0, 0)
	}

	if err != nil {
		log.Printf("hrsleep: timer slack unchanged, sleeps may wake up to 50us late: %v", err)

		return runtime.UnlockOSThread
	}

	return func() {
		if err := unix.Prctl(unix.PR_SET_TIMERSLACK, uintptr(max(prev, 0)), 0, 0, 0); err != nil {
			log.Printf("hrsleep: restore timer slack: %v", err)
		}

		runtime.UnlockOSThread()
	}
}

// SleepUntil は deadline まで clock_nanosleep（CLOCK_MONOTONIC。Go の単調時計と同じ時計）で眠る。
// シグナルで起こされたら残りを眠り直すので、早く戻ることはない。
func (Sleeper) SleepUntil(deadline time.Time) {
	for {
		d := time.Until(deadline)
		if d <= 0 {
			return
		}

		ts := unix.NsecToTimespec(d.Nanoseconds())

		err := unix.ClockNanosleep(unix.CLOCK_MONOTONIC, 0, &ts, nil)
		switch {
		case err == nil:
			return
		case errors.Is(err, unix.EINTR):
			// シグナルで起こされた。残りを眠り直す。
		default:
			// 想定外の失敗。早く戻らないよう、残りを time.Sleep で待つ。
			time.Sleep(time.Until(deadline))

			return
		}
	}
}
