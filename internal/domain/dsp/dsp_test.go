package dsp

import (
	"math"
	"testing"

	"acmon/internal/testkit"
)

func TestMean(t *testing.T) {
	t.Parallel()
	testkit.Approx(t, "mean", Mean([]float64{1, 2, 3}), 2, 1e-9)
	testkit.Approx(t, "mean empty", Mean(nil), 0, 1e-9)
}

func TestRemoveDC(t *testing.T) {
	t.Parallel()

	got := RemoveDC([]float64{1, 2, 3})
	want := []float64{-1, 0, 1}

	for i := range want {
		testkit.Approx(t, "RemoveDC", got[i], want[i], 1e-9)
	}
}

func TestRMS(t *testing.T) {
	t.Parallel()
	testkit.Approx(t, "rms empty", RMS(nil), 0, 1e-9)

	// 振幅 1 の正弦波（整数周期）の RMS は 1/sqrt(2)。
	const rate = 8000.0

	s := testkit.Sine(8000, 50, rate) // 1 秒 = 50 周期ちょうど
	testkit.Approx(t, "rms sine", RMS(s), 1/math.Sqrt2, 1e-9)
}

func TestMaxAbs(t *testing.T) {
	t.Parallel()
	testkit.Approx(t, "MaxAbs", MaxAbs([]float64{-3, 2, 1.5}), 3, 1e-9)
	testkit.Approx(t, "MaxAbs empty", MaxAbs(nil), 0, 1e-9)
}

func TestZeroCrossFrequency(t *testing.T) {
	t.Parallel()

	const (
		rate = 8000.0
		freq = 60.0
		n    = 2000 // 0.25 秒 = 15 周期
	)

	s := testkit.Sine(n, freq, rate)

	tsec := make([]float64, n)
	for i := range tsec {
		tsec[i] = float64(i) / rate
	}

	testkit.Approx(t, "ZeroCrossFrequency 60Hz", ZeroCrossFrequency(s, tsec), freq, 0.2)

	// 異常系: 長さ不一致・短すぎる入力は 0。
	testkit.Approx(t, "len mismatch", ZeroCrossFrequency([]float64{1, -1, 1}, []float64{0}), 0, 1e-9)
	testkit.Approx(t, "too short", ZeroCrossFrequency([]float64{1}, []float64{0}), 0, 1e-9)
}

func TestHann(t *testing.T) {
	t.Parallel()

	if w := hann(1); len(w) != 1 || w[0] != 1 {
		t.Fatalf("hann(1) = %v, want [1]", w)
	}

	const n = 16

	w := hann(n)

	testkit.Approx(t, "hann start", w[0], 0, 1e-9)
	testkit.Approx(t, "hann end", w[n-1], 0, 1e-9)

	for i, v := range w {
		if v < 0 || v > 1 {
			t.Errorf("hann[%d] = %v, out of [0,1]", i, v)
		}

		testkit.Approx(t, "hann symmetry", v, w[n-1-i], 1e-9)
	}
}

func TestNearestBin(t *testing.T) {
	t.Parallel()

	if got := NearestBin(60, 6); got != 10 {
		t.Errorf("NearestBin(60,6) = %d, want 10", got)
	}

	if got := NearestBin(58, 6); got != 10 { // 9.67 → 10
		t.Errorf("NearestBin(58,6) = %d, want 10", got)
	}

	if got := NearestBin(0, 6); got != 0 {
		t.Errorf("NearestBin(0,6) = %d, want 0", got)
	}
}

func TestClusterAmplitude(t *testing.T) {
	t.Parallel()
	// 3-4-5: sqrt(3^2 + 4^2) のクラスタ合算。
	testkit.Approx(t, "ClusterAmplitude", ClusterAmplitude([]float64{0, 3, 4, 0}, 1), 5, 1e-9)
	// 左端クランプ: center=0 → bin0,bin1 のみ。
	testkit.Approx(t, "ClusterAmplitude clamp", ClusterAmplitude([]float64{0, 3, 4, 0}, 0), 3, 1e-9)
}

func TestMedian(t *testing.T) {
	t.Parallel()
	testkit.Approx(t, "median odd", Median([]float64{3, 1, 2}), 2, 1e-9)
	testkit.Approx(t, "median even", Median([]float64{4, 1, 3, 2}), 2.5, 1e-9)

	// 入力スライスを破壊しないこと（内部でコピーする前提）。
	in := []float64{3, 1, 2}
	_ = Median(in)

	if in[0] != 3 || in[1] != 1 || in[2] != 2 {
		t.Errorf("Median mutated input: %v", in)
	}
}

// TestSpectrometerFullScale はフルスケール正弦波（振幅 1.0）が
// オンビン時に振幅スペクトルでほぼ 1.0（= 0 dBFS）になることを確認する。
func TestSpectrometerFullScale(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000.0
		n    = 8000
		k0   = 60 // 60 ビン = 360Hz（オンビン）
	)

	buf := testkit.Sine(n, float64(k0)*rate/float64(n), rate)

	amp := NewSpectrometer(n).Amplitudes(buf)
	testkit.Approx(t, "spectrum center bin (0 dBFS)", amp[k0], 1.0, 0.02)

	if len(amp) != n/2+1 {
		t.Errorf("len(amp) = %d, want %d", len(amp), n/2+1)
	}
}
