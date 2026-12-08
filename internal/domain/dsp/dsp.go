// Package dsp は電力品質の解析に使う信号処理の基本演算（平均・RMS・ゼロクロス・窓掛け FFT など）を提供する。
// 入出力を持たない純粋な計算だけを置き、電圧解析（voltage）とスペクトル解析（spectrum）が共有する。
package dsp

import (
	"math"
	"math/cmplx"
	"slices"

	"gonum.org/v1/gonum/dsp/fourier"
)

// Mean は平均を返す。
func Mean(x []float64) float64 {
	if len(x) == 0 {
		return 0
	}

	var s float64
	for _, v := range x {
		s += v
	}

	return s / float64(len(x))
}

// RemoveDC は DC 成分（窓内平均）を引いた信号を返す。
func RemoveDC(raw []float64) []float64 {
	dc := Mean(raw)

	s := make([]float64, len(raw))
	for i, v := range raw {
		s[i] = v - dc
	}

	return s
}

// RMS は RMS を返す（DC 除去済みの信号を渡す前提）。
func RMS(s []float64) float64 {
	if len(s) == 0 {
		return 0
	}

	var acc float64
	for _, v := range s {
		acc += v * v
	}

	return math.Sqrt(acc / float64(len(s)))
}

// MaxAbs は絶対値の最大（波高値）を返す。
func MaxAbs(s []float64) float64 {
	var m float64
	for _, v := range s {
		if a := math.Abs(v); a > m {
			m = a
		}
	}

	return m
}

// ZeroCrossFrequency は立ち上がりゼロクロスのタイムスタンプを線形補間して周波数を出す。
// s は DC 除去済み信号、tsec は各サンプルの単調増加秒タイムスタンプ。
// hyst はヒステリシス（s の単位、0 以上）: 一度 -hyst を下回るまで次の立ち上がりを数えない。ゼロ付近の雑音で
// 1 周期に何度も横切っても 1 回と数える。
// 周期の数はクロスの本数ではなく、最初と最後のクロスの間隔をクロスの間隔の中央値で割って決める。瞬停などで
// クロスが欠けても（あるいは余分に出ても、半数未満なら）周波数がずれない。検出不能時は 0 を返す。
func ZeroCrossFrequency(s, tsec []float64, hyst float64) float64 {
	if len(s) != len(tsec) || len(s) < 2 {
		return 0
	}

	tc := crossings(s, tsec, hyst)
	if len(tc) < 2 {
		return 0
	}

	dt := tc[len(tc)-1] - tc[0]

	spacing := make([]float64, len(tc)-1)
	for i := range spacing {
		spacing[i] = tc[i+1] - tc[i]
	}

	med := Median(spacing)
	if dt <= 0 || med <= 0 {
		return 0
	}

	return math.Round(dt/med) / dt
}

// crossings は立ち上がりゼロクロスの時刻を返す。各クロスは s[i-1]→s[i] の間で線形補間する。
// -hyst を下回ってからの最初のクロスだけを数える。
func crossings(s, tsec []float64, hyst float64) []float64 {
	var tc []float64

	armed := s[0] < -hyst

	for i := 1; i < len(s); i++ {
		if s[i] < -hyst {
			armed = true
		}

		if !armed || s[i-1] >= 0 || s[i] < 0 {
			continue
		}

		armed = false

		denom := s[i] - s[i-1]

		frac := 0.0
		if denom != 0 {
			frac = -s[i-1] / denom
		}

		tc = append(tc, tsec[i-1]+frac*(tsec[i]-tsec[i-1]))
	}

	return tc
}

// ClusterAmplitude は中心 bin とその左右 ±1 bin のパワーを合算した振幅を返す。
// Hann 窓のスペクトル漏れ（±1 bin への分散）をまとめて拾うため。
func ClusterAmplitude(amp []float64, center int) float64 {
	lo := center - 1
	hi := center + 1

	if lo < 0 {
		lo = 0
	}

	if hi >= len(amp) {
		hi = len(amp) - 1
	}

	var p float64
	for k := lo; k <= hi; k++ {
		p += amp[k] * amp[k]
	}

	return math.Sqrt(p)
}

// NearestBin は周波数 f に最も近い bin 番号を返す。
func NearestBin(f, binHz float64) int {
	return int(math.Round(f / binHz))
}

// Median は中央値を返す。x は書き換えない。
func Median(x []float64) float64 {
	c := make([]float64, len(x))
	copy(c, x)
	slices.Sort(c)

	n := len(c)
	if n%2 == 1 {
		return c[n/2]
	}

	return (c[n/2-1] + c[n/2]) / 2
}

// Spectrometer は長さ n のブロックを DC 除去・Hann 窓掛けして FFT し、片側振幅スペクトルを出す。
// FFT の作業領域を持つので、1 つのゴルーチンからだけ使う。
type Spectrometer struct {
	fft    *fourier.FFT
	win    []float64
	winSum float64 // 窓のコヒーレントゲイン補正に使う窓係数の総和
}

// NewSpectrometer はブロック長 n（FFT サイズ）の Spectrometer を生成する。
func NewSpectrometer(n int) *Spectrometer {
	win := hann(n)

	var winSum float64
	for _, w := range win {
		winSum += w
	}

	return &Spectrometer{fft: fourier.NewFFT(n), win: win, winSum: winSum}
}

// Amplitudes は block（長さ n）の片側振幅スペクトル（長さ n/2+1）を返す。
// amp[k] は周波数 k*binHz の振幅推定（フルスケール正弦波 ≒ 1.0）。
func (s *Spectrometer) Amplitudes(block []float64) []float64 {
	dc := Mean(block)

	windowed := make([]float64, len(block))
	for i := range block {
		windowed[i] = (block[i] - dc) * s.win[i]
	}

	coeff := s.fft.Coefficients(nil, windowed)

	amp := make([]float64, len(coeff))
	for k := range coeff {
		// 片側振幅: 2*|X|/sum(w)。DC/Nyquist は本来 1 倍だが PQ 用途では無視できる。
		amp[k] = 2 * cmplx.Abs(coeff[k]) / s.winSum
	}

	return amp
}

// hann は長さ n の Hann 窓を返す。
func hann(n int) []float64 {
	w := make([]float64, n)
	if n == 1 {
		w[0] = 1

		return w
	}

	for i := range w {
		w[i] = 0.5 - 0.5*math.Cos(2*math.Pi*float64(i)/float64(n-1))
	}

	return w
}
