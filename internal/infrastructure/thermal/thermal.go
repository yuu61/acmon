// Package thermal は SoC の温度を Linux の sysfs（/sys/class/thermal）から読む。
package thermal

import (
	"os"
	"strconv"
	"strings"
)

// cpuZone は SoC の温度（ミリ℃の整数）を出す sysfs のファイル。
const cpuZone = "/sys/class/thermal/thermal_zone0/temp"

// Sensor は sysfs の温度ファイル（ミリ℃の整数）を読む。
type Sensor struct {
	path string
}

// CPU は SoC（thermal_zone0）の温度を読む Sensor を返す。
func CPU() Sensor {
	return Sensor{path: cpuZone}
}

// Celsius は温度[℃]を返す。読めないとき（Linux 以外を含む）は ok=false。
func (s Sensor) Celsius() (float64, bool) {
	b, err := os.ReadFile(s.path)
	if err != nil {
		return 0, false
	}

	milli, err := strconv.Atoi(strings.TrimSpace(string(b)))
	if err != nil {
		return 0, false
	}

	return float64(milli) / 1000.0, true
}
