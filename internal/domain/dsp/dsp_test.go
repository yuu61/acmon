package dsp

import (
	"fmt"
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

	testkit.Approx(t, "ZeroCrossFrequency 60Hz", ZeroCrossFrequency(s, tsec, 0), freq, 0.2)

	// 異常系: 長さ不一致・短すぎる入力は 0。
	testkit.Approx(t, "len mismatch", ZeroCrossFrequency([]float64{1, -1, 1}, []float64{0}, 0), 0, 1e-9)
	testkit.Approx(t, "too short", ZeroCrossFrequency([]float64{1}, []float64{0}, 0), 0, 1e-9)
}

// TestZeroCrossMissing は瞬停でゼロクロスが欠けても（1 周期・2 周期）周波数がずれないことを検証する。
// クロスの本数で割ると、1 周期の欠けで 60 Hz が約 55 Hz に見えていた。
func TestZeroCrossMissing(t *testing.T) {
	t.Parallel()

	const (
		rate = 8000.0
		freq = 60.0
		n    = 1600 // 0.2 秒 = 12 周期
	)

	for _, cycles := range []float64{1, 2} {
		s := testkit.Sine(n, freq, rate)
		tsec := make([]float64, n)

		for i := range s {
			tsec[i] = float64(i) / rate
			if tsec[i] >= 0.0813 && tsec[i] < 0.0813+cycles/freq {
				s[i] = 0
			}
		}

		testkit.Approx(t, fmt.Sprintf("%v cycles missing", cycles),
			ZeroCrossFrequency(s, tsec, ZeroCrossHysteresis), freq, 0.01)
	}
}

// TestZeroCrossHysteresis はゼロ付近の雑音で 1 周期に何度も横切っても、ヒステリシスがあれば 1 回と数えることを
// 検証する（ヒステリシスが無いと周波数が何倍にも出る）。
func TestZeroCrossHysteresis(t *testing.T) {
	t.Parallel()

	const (
		rate = 8000.0
		freq = 60.0
		n    = 1600 // 0.2 秒 = 12 周期
	)

	s := testkit.Sine(n, freq, rate)
	tsec := make([]float64, n)

	for i := range s {
		tsec[i] = float64(i) / rate
		// 振幅の 5% の ±交互の雑音（1 サンプルの傾き 4.7% より大きい）: ゼロ付近で符号が何度も変わる
		if i%2 == 0 {
			s[i] += 0.05
		} else {
			s[i] -= 0.05
		}
	}

	if got := ZeroCrossFrequency(s, tsec, 0); got < 2*freq {
		t.Errorf("without hysteresis: got %v, want spurious crossings (> %v)", got, 2*freq)
	}

	testkit.Approx(t, "with hysteresis", ZeroCrossFrequency(s, tsec, ZeroCrossHysteresis), freq, 0.2)
}

// cycleCase は CycleRMS に流す正弦波（振幅 1）の条件。
type cycleCase struct {
	name   string
	rate   float64
	freq   float64
	jitter float64 // サンプル周期に対する時刻の揺れ（±、交互）
	drop   int     // この数ごとに 1 サンプル捨てる（0 なら捨てない）
	tol    float64
}

// runCycleRMS は tc の正弦波を 1 秒ぶん CycleRMS に流し、出てきた 1 周期 RMS を返す。
func runCycleRMS(tc cycleCase) []float64 {
	var (
		c   CycleRMS
		out []float64
	)

	c.SetPeriod(1 / tc.freq)

	for i := range int(tc.rate) {
		if tc.drop > 0 && i%tc.drop == 0 {
			continue
		}

		ts := float64(i) / tc.rate
		if i%2 == 1 {
			ts += tc.jitter / tc.rate
		}

		if rms, ok := c.Add(math.Sin(2*math.Pi*tc.freq*ts), ts); ok {
			out = append(out, rms)
		}
	}

	return out
}

// TestCycleRMS は 1 周期 RMS が半周期ごとに出ること、サンプル数で割り切れない周期・時刻の揺れ・欠けたサンプルでも
// 正弦波の RMS（振幅 / √2）になることを検証する。
func TestCycleRMS(t *testing.T) {
	t.Parallel()

	cases := []cycleCase{
		{name: "48k 60Hz", rate: 48000, freq: 60, tol: 1e-6},
		{name: "48k 49.8Hz", rate: 48000, freq: 49.8, tol: 1e-6},
		{name: "8k 60.2Hz", rate: 8000, freq: 60.2, tol: 1e-4},
		{name: "8k 50Hz jitter+drops", rate: 8000, freq: 50, jitter: 0.3, drop: 97, tol: 2e-3},
	}

	for _, tc := range cases {
		out := runCycleRMS(tc)

		// 1 秒で半周期は 2×freq 個。最初の 1 周期は出ないので 2 個少ない
		if want := int(2*tc.freq) - 2; len(out) < want-1 || len(out) > want+1 {
			t.Errorf("%s: emitted %d, want about %d", tc.name, len(out), want)
		}

		for _, rms := range out {
			testkit.Approx(t, tc.name, rms, 1/math.Sqrt2, tc.tol)
		}
	}
}

// TestCycleRMSStop は周期が未設定・0 のときに何も出さないこと、半周期より長い途切れで区切り直すことを検証する。
func TestCycleRMSStop(t *testing.T) {
	t.Parallel()

	var idle CycleRMS
	if _, ok := idle.Add(1, 0); ok {
		t.Error("zero value must not emit")
	}

	var c CycleRMS
	c.SetPeriod(1.0 / 60)

	if c.Period() != 1.0/60 {
		t.Errorf("Period = %v", c.Period())
	}

	for i := range 400 {
		c.Add(1, float64(i)/8000)
	}

	// 途切れをまたいだ 1 周期は出さない
	if _, ok := c.Add(1, 1.0); ok {
		t.Error("must restart after a gap")
	}

	c.SetPeriod(0)

	if _, ok := c.Add(1, 1.001); ok || c.Period() != 0 {
		t.Error("stopped CycleRMS must not emit")
	}
}

// TestRange は振り切れの判定と信号の有無の判定を検証する。
func TestRange(t *testing.T) {
	t.Parallel()

	spi := Range{Min: 0, Max: 4095}
	testkit.Approx(t, "FullScale", spi.FullScale(), 2047.5, 1e-9)

	// 端から 2% × 2047.5 = 40.95 カウントの内側を数える
	for _, tc := range []struct {
		v    float64
		want bool
	}{{0, true}, {40, true}, {41, false}, {2048, false}, {4054, false}, {4055, true}, {4095, true}} {
		if got := spi.NearLimit(tc.v); got != tc.want {
			t.Errorf("NearLimit(%v) = %t, want %t", tc.v, got, tc.want)
		}
	}

	if got := (Range{Min: -1, Max: 1}).CountNearLimit([]float64{-1, -0.99, -0.97, 0, 0.97, 0.985}); got != 3 {
		t.Errorf("CountNearLimit = %d, want 3", got)
	}

	if (Range{}).NearLimit(0) {
		t.Error("unset range must not report clipping")
	}

	// 振幅 = rms × √2 がフルスケール振幅の 5% 以上か
	pcm := Range{Min: -1, Max: 1}
	if !pcm.HasSignal(0.05/math.Sqrt2, 0.05) || pcm.HasSignal(0.049/math.Sqrt2, 0.05) {
		t.Error("HasSignal threshold")
	}

	if !(Range{}).HasSignal(0, 0.05) {
		t.Error("unset range must report a signal")
	}

	// 振幅比: HAT の ZMPT 系統（SPI）は 100 V で ADC 入力 0.748 Vrms（約 1021 カウント RMS）なので約 0.705
	testkit.Approx(t, "spi amplitude", spi.Amplitude(1021), 0.70521, 1e-5)
	testkit.Approx(t, "pcm full-scale sine", pcm.Amplitude(1/math.Sqrt2), 1, 1e-12)

	if got := (Range{}).Amplitude(0.5); got != 0 {
		t.Errorf("unset range amplitude = %v, want 0", got)
	}
}

// TestWindowMean は size 個ごとに平均を出して次の窓を始めること（前の窓を持ち越さない）と、size が 1 未満なら
// 1 個ずつ出すことを検証する。
func TestWindowMean(t *testing.T) {
	t.Parallel()

	w := NewWindowMean(3)

	var got []float64

	for _, v := range []float64{1, 2, 6, 10, 10, 13, 7} {
		if m, ok := w.Add(v); ok {
			got = append(got, m)
		}
	}

	if len(got) != 2 || got[0] != 3 || got[1] != 11 {
		t.Errorf("means = %v, want [3 11]", got)
	}

	one := NewWindowMean(0)
	if m, ok := one.Add(4); !ok || m != 4 {
		t.Errorf("size 0: %v %t, want 4 true", m, ok)
	}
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
