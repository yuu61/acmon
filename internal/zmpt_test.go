package acmon

import (
	"math"
	"sync/atomic"
	"testing"
	"time"
)

func TestFreqDeviation(t *testing.T) {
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
		approx(t, tc.name, freqDeviation(tc.freq), tc.want, 1e-9)
	}
}

// TestUpdateSagSwell はしきい値とヒステリシスによるサグ/スウェルのエッジ計数を検証する。
func TestUpdateSagSwell(t *testing.T) {
	t.Parallel()

	z := &ZmptAnalyzer{cfg: &Config{SagVolts: 95, SwellVolts: 107, EventHystV: 1.0}}

	z.updateSagSwell(100) // 正常

	if z.sagTotal != 0 || z.swellTotal != 0 {
		t.Fatalf("normal: sag=%d swell=%d, want 0/0", z.sagTotal, z.swellTotal)
	}

	z.updateSagSwell(90) // サグ突入（エッジで +1）
	z.updateSagSwell(90) // ラッチ中は加算しない

	if z.sagTotal != 1 {
		t.Errorf("sag latch: got %d, want 1", z.sagTotal)
	}

	z.updateSagSwell(95.5) // ヒステリシス帯（95<v<96）内はラッチ継続

	if !z.inSag {
		t.Error("should remain in sag at 95.5")
	}

	z.updateSagSwell(97) // しきい値+ヒステリシス超で復帰

	if z.inSag {
		t.Error("should clear sag above 96")
	}

	z.updateSagSwell(90) // 再突入で +1

	if z.sagTotal != 2 {
		t.Errorf("second sag: got %d, want 2", z.sagTotal)
	}

	z.updateSagSwell(110) // スウェル突入

	if z.swellTotal != 1 {
		t.Errorf("swell: got %d, want 1", z.swellTotal)
	}
}

// TestZmptAnalyzerI2S は I2S（48kHz、正規化サンプル）の入力を合成正弦波で窓に流し、
// 校正係数の掛け方・周波数・実測レート・クレストファクタ・サグ判定を検証する。
func TestZmptAnalyzerI2S(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000.0
		amp  = 0.76 // フルスケール比（100V 相当）
		fund = 60.0
		cal  = 90.0 * math.Sqrt2 / amp // RMS 1 単位 → 90V になる係数（サグ域）
	)

	cfg := &Config{
		ZmptSource: ZmptSourceI2S,
		AudioRate:  rate,
		ZmptWindow: 200 * time.Millisecond,
		ZmptI2SCal: cal,
		SagVolts:   95,
		SwellVolts: 107,
		EventHystV: 1,
	}

	var out atomic.Pointer[ZmptSnapshot]

	z := NewZmptAnalyzer(cfg, &out)
	if z.winLen != 9600 {
		t.Fatalf("winLen = %d, want 9600 (200ms × 48kHz)", z.winLen)
	}

	t0 := time.Unix(1_700_000_000, 0)
	period := time.Duration(math.Round(float64(time.Second) / rate))
	z.reset(t0.Add(-period))

	wave := sine(z.winLen, fund, rate)
	for i, v := range wave {
		z.add(1.0+amp*v, t0.Add(time.Duration(float64(i)/rate*float64(time.Second)))) // DC は除去される
	}

	snap := out.Load()
	if snap == nil || !snap.Valid {
		t.Fatal("snapshot not stored after one window")
	}

	approx(t, "VoltageRMS", snap.VoltageRMS, 90, 0.01)
	approx(t, "FrequencyHz", snap.FrequencyHz, fund, 0.001)
	approx(t, "SampleRate", snap.SampleRate, rate, 0.01)
	approx(t, "CrestFactor", snap.CrestFactor, math.Sqrt2, 0.001)

	if snap.SagTotal != 1 || snap.SwellTotal != 0 {
		t.Errorf("sag=%d swell=%d, want 1/0", snap.SagTotal, snap.SwellTotal)
	}

	if len(z.raw) != 0 {
		t.Errorf("window not restarted: %d samples left", len(z.raw))
	}

	// サンプルの時刻（t0 = 2023 年）ではなく、処理した時点の壁時計になること
	if age := float64(time.Now().UnixNano())/1e9 - snap.LastSample; age < 0 || age > 5 {
		t.Errorf("LastSample is %.0fs from now, want wall clock", age)
	}
}

// TestZmptAnalyzerUncalibrated は校正係数が未設定（0）のとき電圧 0・サグ判定なしになることを検証する。
func TestZmptAnalyzerUncalibrated(t *testing.T) {
	t.Parallel()

	cfg := &Config{ZmptSource: ZmptSourceSPI, ZmptRate: 8000, ZmptWindow: 200 * time.Millisecond, SagVolts: 95}

	var out atomic.Pointer[ZmptSnapshot]

	z := NewZmptAnalyzer(cfg, &out)
	t0 := time.Unix(1_700_000_000, 0)
	z.reset(t0)

	for i, v := range sine(z.winLen, 60, 8000) {
		z.add(2048+1000*v, t0.Add(time.Duration(i+1)*time.Second/8000))
	}

	snap := out.Load()
	if snap == nil {
		t.Fatal("snapshot not stored")
	}

	if snap.VoltageRMS != 0 || snap.SagTotal != 0 {
		t.Errorf("uncalibrated: V=%v sag=%d, want 0/0", snap.VoltageRMS, snap.SagTotal)
	}
}
