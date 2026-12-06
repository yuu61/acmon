package spectrum

import (
	"math"
	"testing"
	"time"

	"acmon/internal/domain/dsp"
	"acmon/internal/testkit"
)

// t0 は時計に使う基準（2023-11-14）。
var t0 = time.Unix(1_700_000_000, 0)

func TestPseudoPst(t *testing.T) {
	t.Parallel()
	testkit.Approx(t, "pst short", pseudoPst([]float64{1, 1, 1}), 0, 1e-9) // len<4 → 0
	testkit.Approx(t, "pst constant", pseudoPst([]float64{1, 1, 1, 1}), 0, 1e-9)
	// 平均 1.0、相対変動 ±0.1 → RMS = 0.1。
	testkit.Approx(t, "pst variation", pseudoPst([]float64{0.9, 1.1, 0.9, 1.1}), 0.1, 1e-9)
}

// TestFindFundamental50Hz は 50Hz 系統（東日本）でも基本波ビンを正しく拾うことを確認する。
// fundLowHz を 55→45Hz に広げた回帰テスト。旧 55Hz 床では bin10(=50Hz) が探索帯から外れていた。
func TestFindFundamental50Hz(t *testing.T) {
	t.Parallel()

	const (
		rate  = 48000.0
		n     = 9600
		binHz = rate / n // 5.0 Hz/bin
		fund  = 50.0     // ちょうど bin 10
		want  = 10
	)

	amp := dsp.NewSpectrometer(n).Amplitudes(testkit.Sine(n, fund, rate))
	if got := findFundamentalBin(amp, binHz); got != want {
		t.Errorf("findFundamentalBin(50Hz) = %d, want %d", got, want)
	}
}

// TestSpectralHarmonics は基本波 + 既知の 3 次/5 次高調波を持つ合成信号を流し、
// 基本波ビン検出・高調波比・THD が理論値に一致することを確認する（PQ 計算の数学検証）。
func TestSpectralHarmonics(t *testing.T) {
	t.Parallel()

	const (
		rate     = 48000.0
		n        = 8000
		binHz    = rate / n // 6.0 Hz/bin
		fund     = 60.0     // bin 10
		h3Ratio  = 0.05     // 3 次 = 基本波の 5%
		h5Ratio  = 0.10     // 5 次 = 基本波の 10%
		wantFund = 10
	)

	buf := make([]float64, n)
	for i := range buf {
		buf[i] = math.Sin(2*math.Pi*fund*float64(i)/rate) +
			h3Ratio*math.Sin(2*math.Pi*3*fund*float64(i)/rate) +
			h5Ratio*math.Sin(2*math.Pi*5*fund*float64(i)/rate)
	}

	amp := dsp.NewSpectrometer(n).Amplitudes(buf)

	fundBin := findFundamentalBin(amp, binHz)
	if fundBin != wantFund {
		t.Fatalf("findFundamentalBin = %d, want %d", fundBin, wantFund)
	}

	f0 := float64(fundBin) * binHz
	fundAmp := dsp.ClusterAmplitude(amp, fundBin)

	harm := harmonicRatios(amp, f0, binHz, fundAmp)
	testkit.Approx(t, "harmonic[3]", harm[3], h3Ratio, 0.01)
	testkit.Approx(t, "harmonic[5]", harm[5], h5Ratio, 0.01)
	testkit.Approx(t, "harmonic[7]", harm[7], 0, 0.01)

	wantTHD := math.Sqrt(h3Ratio*h3Ratio + h5Ratio*h5Ratio)
	testkit.Approx(t, "THD", computeTHD(amp, f0, binHz, fundAmp), wantTHD, 0.01)
}

// TestAnalyzeWiring は合成信号を Analyze() に実際に通し、Snapshot の各フィールドが
// 正しい解析値へ結線されていることを検証する。フィールドの取り違えは個別 UT を全て
// 緑のまま通過しうるため、パイプライン再実装ではなく実配線を一度通して確認する。
func TestAnalyzeWiring(t *testing.T) {
	t.Parallel()

	const (
		rate    = 48000
		n       = 8000
		fund    = 60.0
		h3Ratio = 0.05
		h5Ratio = 0.10
	)

	buf := testkit.Sine(n, fund, rate)
	h3 := testkit.Sine(n, 3*fund, rate)
	h5 := testkit.Sine(n, 5*fund, rate)

	for i := range buf {
		buf[i] += h3Ratio*h3[i] + h5Ratio*h5[i]
	}

	wall := time.Date(2026, 12, 7, 12, 0, 0, 0, time.UTC)
	a := NewAnalyzer(
		Settings{SampleRate: rate, BlockSize: n, TransientK: 1.6, FlickerGain: 50.0},
		testkit.Clock(wall),
	)
	snap := a.Analyze(buf)

	wantTHD := math.Sqrt(h3Ratio*h3Ratio + h5Ratio*h5Ratio)
	testkit.Approx(t, "THD", snap.THD, wantTHD, 0.01)
	testkit.Approx(t, "Harmonics[3]", snap.Harmonics[3], h3Ratio, 0.01)
	testkit.Approx(t, "Harmonics[5]", snap.Harmonics[5], h5Ratio, 0.01)
	testkit.Approx(t, "SampleRate", snap.SampleRate, rate, 1e-9)

	// should-be-zero フィールドへの誤結線も検出する: 単発呼び出し→履歴長1→Pst=0、過渡/overrun無し。
	testkit.Approx(t, "FlickerPst", snap.FlickerPst, 0, 1e-9)

	if snap.Overruns != 0 || snap.TransientTotal != 0 {
		t.Errorf("Overruns=%d TransientTotal=%d, want 0/0", snap.Overruns, snap.TransientTotal)
	}

	if !snap.LastSample.Equal(wall) {
		t.Errorf("LastSample = %v, want wall clock %v", snap.LastSample, wall)
	}

	a.CountOverrun()

	if got := a.Analyze(buf).Overruns; got != 1 {
		t.Errorf("Overruns after CountOverrun = %d, want 1", got)
	}
}

// TestNewAnalyzerFlickerCapacity はフリッカ評価窓をブロック数に直す計算と、その下限を検証する。
func TestNewAnalyzerFlickerCapacity(t *testing.T) {
	t.Parallel()

	// 10 秒 / (8192 / 48000 秒) = 58.59 → 58 ブロック
	a := NewAnalyzer(Settings{SampleRate: 48000, BlockSize: 8192, FlickerWindow: 10 * time.Second}, testkit.Clock(t0))
	if a.flicker.capacity != 58 {
		t.Errorf("capacity = %d, want 58", a.flicker.capacity)
	}

	short := NewAnalyzer(Settings{SampleRate: 48000, BlockSize: 8192, FlickerWindow: time.Second}, testkit.Clock(t0))
	if short.flicker.capacity != minHistBlocks {
		t.Errorf("short window: capacity = %d, want minimum %d", short.flicker.capacity, minHistBlocks)
	}

	if a.transients.refractory != 48 {
		t.Errorf("refractory = %d, want 48 (1ms at 48kHz)", a.transients.refractory)
	}
}

// TestTransientDetector は 1ms 不感(refractory)の境界挙動を検証する。
// 同振幅スパイク2発が refractory 内なら2発目を抑制(計数1)、refractory 超なら両方計数(2)。
func TestTransientDetector(t *testing.T) {
	t.Parallel()

	const rate = 48000 // refractory = rate/1000 = 48 サンプル

	mkBuf := func(spikes ...int) []float64 {
		b := make([]float64, 1000)
		for _, p := range spikes {
			b[p] = 1.0
		}

		return b
	}

	far := newTransientDetector(rate, 1.6)
	far.count(mkBuf(100, 200), 0) // 間隔100 > 48 → 2発とも計数

	if far.total != 2 {
		t.Errorf("far spikes: got %d, want 2", far.total)
	}

	near := newTransientDetector(rate, 1.6)
	near.count(mkBuf(100, 120), 0) // 間隔20 ≤ 48 → 2発目を refractory で抑制

	if near.total != 1 {
		t.Errorf("near spikes: got %d, want 1", near.total)
	}
}

// TestFlickerMeter は履歴の capacity 切り詰め(最新 capacity 件のみ保持)と
// gain の乗算結線を検証する。
func TestFlickerMeter(t *testing.T) {
	t.Parallel()

	// capacity=4 に対し6件投入 → 直近4件 [3,4,5,6] のみ残る。
	f := newFlickerMeter(4, 1.0)
	for _, v := range []float64{1, 2, 3, 4, 5, 6} {
		f.update(v)
	}

	if len(f.hist) != 4 {
		t.Fatalf("capacity: len=%d, want 4", len(f.hist))
	}

	for i, want := range []float64{3, 4, 5, 6} {
		testkit.Approx(t, "hist", f.hist[i], want, 1e-9)
	}

	// pseudoPst([0.9,1.1,0.9,1.1]) = 0.1、× gain(50) = 5.0（乗算が掛かっていることを確認）。
	g := newFlickerMeter(8, 50.0)

	var pst float64
	for _, v := range []float64{0.9, 1.1, 0.9, 1.1} {
		pst = g.update(v)
	}

	testkit.Approx(t, "flicker gain", pst, 5.0, 1e-9)
}

// TestNoiseFloorDBFS はマスク外 bin の中央値 dBFS 変換と、候補ゼロ／中央値ゼロ時の
// -120 dBFS フォールバックを検証する(lowCut = ceil(noiseLowCutHz/binHz))。
func TestNoiseFloorDBFS(t *testing.T) {
	t.Parallel()

	const binHz = 6.0 // lowCut = ceil(10/6) = 2 → bin0,1 は低域カットで除外

	// 通常: マスク外(bin2..4)の中央値 0.1 → 20*log10(0.1) = -20 dBFS。先頭2 bin はカット対象。
	amp := []float64{9, 9, 0.1, 0.1, 0.1}
	testkit.Approx(t, "normal", noiseFloorDBFS(amp, make([]bool, len(amp)), binHz), -20, 1e-9)

	// 全 bin マスク → 候補ゼロ → -120 フォールバック。
	masked := make([]bool, len(amp))
	for i := range masked {
		masked[i] = true
	}

	testkit.Approx(t, "all-masked", noiseFloorDBFS(amp, masked, binHz), -120, 1e-9)

	// マスク外がすべて 0 → median 0 → -120 フォールバック。
	testkit.Approx(t, "zero-median", noiseFloorDBFS(make([]float64, 5), make([]bool, 5), binHz), -120, 1e-9)
}
