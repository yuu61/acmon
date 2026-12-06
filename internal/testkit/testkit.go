// Package testkit は各パッケージのテストで共有する小さなヘルパ（近似比較・合成正弦波）を提供する。
// 本体のコードからは使わない。
package testkit

import (
	"math"
	"testing"
	"time"
)

// Approx は got が want から tol 以内にあることを表明する。
func Approx(t *testing.T, name string, got, want, tol float64) {
	t.Helper()

	if math.Abs(got-want) > tol {
		t.Errorf("%s: got %v, want %v (tol %v)", name, got, want, tol)
	}
}

// Sine は振幅 1・周波数 freq[Hz] の正弦波を rate[SPS] で n サンプル生成する。
func Sine(n int, freq, rate float64) []float64 {
	s := make([]float64, n)
	for i := range s {
		s[i] = math.Sin(2 * math.Pi * freq * float64(i) / rate)
	}

	return s
}

// Clock は常に t を返す時計（解析器に注入する now の代わり）を返す。
func Clock(t time.Time) func() time.Time {
	return func() time.Time { return t }
}
