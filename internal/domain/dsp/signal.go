package dsp

import "math"

// 信号の有無と振り切れの判定の定数。
const (
	// ClipMargin は振り切れとみなす幅（フルスケール振幅に対する比）。値域の端からこの幅の内側に入ったサンプルを
	// 振り切れ（またはその寸前）と数える。前段のアンプが値域の端の少し手前で飽和しても拾えるよう、幅を持たせる。
	ClipMargin = 0.02
	// ZeroCrossHysteresis はゼロクロスのヒステリシス（RMS から求めた振幅に対する比）。
	ZeroCrossHysteresis = 0.1
)

// Range は入力の値域（MCP3208 なら 0〜4095 カウント、PCM なら -1〜1）。
type Range struct {
	Min, Max float64
}

// FullScale はフルスケールの振幅（値域の幅の半分）を返す。
func (r Range) FullScale() float64 {
	return (r.Max - r.Min) / 2
}

// NearLimit は v が値域の端から ClipMargin × フルスケール振幅の内側にあれば true を返す。
// 値域が未設定（Max <= Min）なら常に false。
func (r Range) NearLimit(v float64) bool {
	if r.Max <= r.Min {
		return false
	}

	m := ClipMargin * r.FullScale()

	return v <= r.Min+m || v >= r.Max-m
}

// CountNearLimit は x のうち NearLimit のサンプルの数を返す。
func (r Range) CountNearLimit(x []float64) uint64 {
	var n uint64

	for _, v := range x {
		if r.NearLimit(v) {
			n++
		}
	}

	return n
}

// HasSignal は RMS が rms の正弦波とみなした振幅（rms × √2）が、フルスケール振幅の minFrac 倍以上なら true を返す。
// 停電などで信号が無いとき、周波数や THD のように信号があって初めて意味を持つ値を出さないために使う。
// 値域が未設定（Max <= Min）なら常に true。
func (r Range) HasSignal(rms, minFrac float64) bool {
	return rms*math.Sqrt2 >= minFrac*r.FullScale()
}
