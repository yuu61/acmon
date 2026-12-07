//go:build !linux

package hrsleep

import "time"

// Pin は何もしない（Linux 以外では time.Sleep で眠る）。
func (Sleeper) Pin() func() {
	return func() {}
}

// SleepUntil は deadline まで time.Sleep で眠る。
func (Sleeper) SleepUntil(deadline time.Time) {
	time.Sleep(time.Until(deadline))
}
