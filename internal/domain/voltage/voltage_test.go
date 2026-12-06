package voltage

import (
	"math"
	"testing"
	"time"

	"acmon/internal/testkit"
)

// t0 はサンプルの時刻と時計に使う基準（2023-11-14）。
var t0 = time.Unix(1_700_000_000, 0)

func TestFrequencyDeviation(t *testing.T) {
	t.Parallel()

	cases := []struct {
		name       string
		freq, want float64
	}{
		{"60Hz nominal", 60, 0},
		{"50Hz nominal", 50, 0},
		{"slight high", 60.2, 0.2},
		{"slight low", 49.8, -0.2},
		{"no signal", 0, 0},
		{"54Hz uses 50 base", 54, 4},
		{"56Hz uses 60 base", 56, -4},
	}

	for _, tc := range cases {
		testkit.Approx(t, tc.name, frequencyDeviation(tc.freq), tc.want, 1e-9)
	}
}

// TestJudge はしきい値とヒステリシスによるサグ/スウェルのエッジ計数を検証する。
func TestJudge(t *testing.T) {
	t.Parallel()

	a := NewAnalyzer(Settings{Thresholds: Thresholds{Sag: 95, Swell: 107, Hysteresis: 1.0}}, testkit.Clock(t0))

	a.judge(100) // 正常

	if a.sag.Total() != 0 || a.swell.Total() != 0 {
		t.Fatalf("normal: sag=%d swell=%d, want 0/0", a.sag.Total(), a.swell.Total())
	}

	a.judge(90) // サグ突入（エッジで +1）
	a.judge(90) // ラッチ中は加算しない

	if a.sag.Total() != 1 {
		t.Errorf("sag latch: got %d, want 1", a.sag.Total())
	}

	a.judge(95.5) // ヒステリシス帯（95<v<96）内はラッチ継続

	if !a.sag.Active() {
		t.Error("should remain in sag at 95.5")
	}

	a.judge(97) // しきい値+ヒステリシス超で復帰

	if a.sag.Active() {
		t.Error("should clear sag above 96")
	}

	a.judge(90) // 再突入で +1

	if a.sag.Total() != 2 {
		t.Errorf("second sag: got %d, want 2", a.sag.Total())
	}

	a.judge(110) // スウェル突入

	if a.swell.Total() != 1 {
		t.Errorf("swell: got %d, want 1", a.swell.Total())
	}
}

// TestAnalyzerI2S は I2S（48kHz、正規化サンプル）の入力を合成正弦波で窓に流し、
// 校正係数の掛け方・周波数・実測レート・クレストファクタ・サグ判定を検証する。
func TestAnalyzerI2S(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000.0
		amp  = 0.76 // フルスケール比（100V 相当）
		fund = 60.0
		cal  = 90.0 * math.Sqrt2 / amp // RMS 1 単位 → 90V になる係数（サグ域）
	)

	wall := time.Date(2026, 12, 7, 12, 0, 0, 0, time.UTC)
	a := NewAnalyzer(Settings{
		SampleRate:  rate,
		Window:      200 * time.Millisecond,
		Calibration: cal,
		Thresholds:  Thresholds{Sag: 95, Swell: 107, Hysteresis: 1},
	}, testkit.Clock(wall))

	if a.WindowSamples() != 9600 {
		t.Fatalf("WindowSamples = %d, want 9600 (200ms × 48kHz)", a.WindowSamples())
	}

	period := time.Duration(math.Round(float64(time.Second) / rate))
	a.Reset(t0.Add(-period))

	var (
		snap Snapshot
		done int
	)

	for i, v := range testkit.Sine(a.WindowSamples(), fund, rate) {
		// DC は除去される
		if s, ok := a.Add(1.0+amp*v, t0.Add(time.Duration(float64(i)/rate*float64(time.Second)))); ok {
			snap = s
			done++
		}
	}

	if done != 1 {
		t.Fatalf("windows completed = %d, want 1", done)
	}

	testkit.Approx(t, "VoltageRMS", snap.VoltageRMS, 90, 0.01)
	testkit.Approx(t, "FrequencyHz", snap.FrequencyHz, fund, 0.001)
	testkit.Approx(t, "SampleRate", snap.SampleRate, rate, 0.01)
	testkit.Approx(t, "CrestFactor", snap.CrestFactor, math.Sqrt2, 0.001)

	if snap.SagTotal != 1 || snap.SwellTotal != 0 {
		t.Errorf("sag=%d swell=%d, want 1/0", snap.SagTotal, snap.SwellTotal)
	}

	if len(a.raw) != 0 {
		t.Errorf("window not restarted: %d samples left", len(a.raw))
	}

	// サンプルの時刻（t0 = 2023 年）ではなく、注入した壁時計になること
	if !snap.LastSample.Equal(wall) {
		t.Errorf("LastSample = %v, want wall clock %v", snap.LastSample, wall)
	}
}

// TestAnalyzerUncalibrated は校正係数が未設定（0）のとき電圧 0・サグ判定なしになることを検証する。
func TestAnalyzerUncalibrated(t *testing.T) {
	t.Parallel()

	a := NewAnalyzer(Settings{
		SampleRate: 8000,
		Window:     200 * time.Millisecond,
		Thresholds: Thresholds{Sag: 95},
	}, testkit.Clock(t0))
	a.Reset(t0)

	var (
		snap Snapshot
		ok   bool
	)

	for i, v := range testkit.Sine(a.WindowSamples(), 60, 8000) {
		snap, ok = a.Add(2048+1000*v, t0.Add(time.Duration(i+1)*time.Second/8000))
	}

	if !ok {
		t.Fatal("window not completed")
	}

	if snap.VoltageRMS != 0 || snap.SagTotal != 0 {
		t.Errorf("uncalibrated: V=%v sag=%d, want 0/0", snap.VoltageRMS, snap.SagTotal)
	}
}

// TestAnalyzerOverrun は取りこぼしの計上が次の窓の結果に載り、窓の長さには影響しないことを検証する。
func TestAnalyzerOverrun(t *testing.T) {
	t.Parallel()

	a := NewAnalyzer(Settings{SampleRate: 100, Window: 100 * time.Millisecond}, testkit.Clock(t0))
	if a.WindowSamples() != minWindowSamples {
		t.Fatalf("WindowSamples = %d, want minimum %d", a.WindowSamples(), minWindowSamples)
	}

	a.Reset(t0)
	a.CountOverrun()
	a.CountOverrun()

	for i := range minWindowSamples - 1 {
		if _, ok := a.Add(0, t0.Add(time.Duration(i+1)*time.Millisecond)); ok {
			t.Fatalf("window completed early at sample %d", i+1)
		}
	}

	snap, ok := a.Add(0, t0.Add(minWindowSamples*time.Millisecond))
	if !ok || snap.Overruns != 2 {
		t.Errorf("ok=%t overruns=%d, want true/2", ok, snap.Overruns)
	}
}
