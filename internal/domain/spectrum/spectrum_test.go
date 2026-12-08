package spectrum

import (
	"fmt"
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

	// should-be-zero フィールドへの誤結線も検出する: 定常の正弦波→Pst≈0、過渡/overrun無し。
	testkit.Approx(t, "FlickerPst", snap.FlickerPst, 0, 1e-3)

	if !snap.SignalPresent || snap.ClippedTotal != 0 {
		t.Errorf("SignalPresent=%t ClippedTotal=%d, want true/0", snap.SignalPresent, snap.ClippedTotal)
	}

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

// TestFlickerCapacity はフリッカの評価窓を 1 周期 RMS の個数（半周期ごとに 1 個）に直す計算と、その下限を検証する。
func TestFlickerCapacity(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000
		n    = 9600
	)

	// 10 秒 × 120 個/秒 = 1200 個
	a := NewAnalyzer(Settings{SampleRate: rate, BlockSize: n, FlickerWindow: 10 * time.Second}, testkit.Clock(t0))
	block := testkit.Sine(n, 60, rate)

	for range 11 * rate / n {
		a.Analyze(block)
	}

	if len(a.flicker.hist) != 1200 {
		t.Errorf("hist = %d, want 1200 (10 s at 60 Hz)", len(a.flicker.hist))
	}

	short := NewAnalyzer(Settings{SampleRate: rate, BlockSize: n, FlickerWindow: time.Millisecond}, testkit.Clock(t0))
	short.Analyze(block)

	if len(short.flicker.hist) != minHist {
		t.Errorf("short window: hist = %d, want minimum %d", len(short.flicker.hist), minHist)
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
	farBuf := mkBuf(100, 200)
	far.count(farBuf, dsp.RMS(farBuf)) // 間隔100 > 48 → 2発とも計数

	if far.total != 2 {
		t.Errorf("far spikes: got %d, want 2", far.total)
	}

	near := newTransientDetector(rate, 1.6)
	nearBuf := mkBuf(100, 120)
	near.count(nearBuf, dsp.RMS(nearBuf)) // 間隔20 ≤ 48 → 2発目を refractory で抑制

	if near.total != 1 {
		t.Errorf("near spikes: got %d, want 1", near.total)
	}
}

// TestFlickerMeter は履歴の切り詰め（評価窓に入る直近の個数だけ残す）と gain の乗算結線を検証する。
func TestFlickerMeter(t *testing.T) {
	t.Parallel()

	const rate = 48000.0

	// 1% の 2 Hz の振幅変調を 1 秒
	am := make([]float64, int(rate))
	for i := range am {
		ts := float64(i) / rate
		am[i] = (1 + 0.01*math.Sin(2*math.Pi*2*ts)) * math.Sin(2*math.Pi*60*ts)
	}

	// 評価窓 0.1 秒 = 12 個
	f := newFlickerMeter(100*time.Millisecond, 1.0)
	one := f.update(am, 0, rate, 60)

	if len(f.hist) != 12 {
		t.Fatalf("capacity: len=%d, want 12", len(f.hist))
	}

	g := newFlickerMeter(100*time.Millisecond, 50.0)
	testkit.Approx(t, "flicker gain", g.update(am, 0, rate, 60), 50*one, 1e-12)

	// 信号が無くなったら履歴を捨てる
	g.reset()

	if len(g.hist) != 0 {
		t.Errorf("reset: len=%d, want 0", len(g.hist))
	}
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

// distorted は振幅 0.5 の基本波 f0 に、基本波比 h[次数] の高調波（位相は次数ごとにずらす）を足した n サンプルを返す。
func distorted(n int, rate, f0 float64, h map[int]float64) []float64 {
	buf := make([]float64, n)
	for i := range buf {
		t := float64(i) / rate
		v := math.Sin(2 * math.Pi * f0 * t)

		for ord, r := range h {
			v += r * math.Sin(2*math.Pi*float64(ord)*f0*t+0.3*float64(ord))
		}

		buf[i] = 0.5 * v
	}

	return buf
}

// offNominal は高調波の取りこぼしを調べる FFT サイズごとの条件。
type offNominal struct {
	n       int
	pureTHD float64 // 純正弦波で出る THD の上限（Hann 窓の漏れ）
	harmTol float64 // 各次の高調波比の許容誤差
	thdTol  float64
}

// offNominalHarmonics は検査に使う高調波（基本波比）。
var offNominalHarmonics = map[int]float64{3: 0.03, 5: 0.02, 7: 0.01, 9: 0.005, 11: 0.005, 13: 0.003, 15: 0.002}

// TestHarmonicsOffNominal は系統周波数が公称値から ±0.2 Hz ずれても、3〜15 次の高調波比と THD を取りこぼさない
// ことを検証する。-fft-size は bin 幅が 10 Hz を割り切る大きさ（48 kHz で 4800・9600）に限る（config で検査）。
// bin の間に基本波が落ちる大きさ（旧既定の 8192 など）では、ずれが次数倍に広がって高い次数ほど過小に出る
// （8192 の 50 Hz で 7 次 1% が 0.02%、THD 3.8% が 2.3%）。
func TestHarmonicsOffNominal(t *testing.T) {
	t.Parallel()

	cases := []offNominal{
		{n: 9600, pureTHD: 0.0001, harmTol: 0.00005, thdTol: 0.00005},
		{n: 4800, pureTHD: 0.0005, harmTol: 0.00002, thdTol: 0.00002},
	}

	for _, tc := range cases {
		for _, f0 := range []float64{49.8, 50, 50.2, 59.8, 60, 60.2} {
			checkOffNominal(t, tc, f0)
		}
	}
}

// checkOffNominal は基本波 f0 の歪んだ波形と純正弦波を tc の FFT サイズで解析し、基本波の bin・高調波比・THD を確かめる。
func checkOffNominal(t *testing.T, tc offNominal, f0 float64) {
	t.Helper()

	const rate = 48000

	var sq float64
	for _, r := range offNominalHarmonics {
		sq += r * r
	}

	name := fmt.Sprintf("n=%d f0=%.1f", tc.n, f0)
	s := Settings{SampleRate: rate, BlockSize: tc.n, TransientK: 1.6, FlickerGain: 50}
	binHz := float64(rate) / float64(tc.n)

	amp := dsp.NewSpectrometer(tc.n).Amplitudes(distorted(tc.n, rate, f0, offNominalHarmonics))
	if got, want := findFundamentalBin(amp, binHz), dsp.NearestBin(f0, binHz); got != want {
		t.Errorf("%s: fundamental bin = %d, want %d", name, got, want)
	}

	snap := NewAnalyzer(s, testkit.Clock(t0)).Analyze(distorted(tc.n, rate, f0, offNominalHarmonics))
	testkit.Approx(t, name+" THD", snap.THD, math.Sqrt(sq), tc.thdTol)

	for ord, r := range offNominalHarmonics {
		testkit.Approx(t, fmt.Sprintf("%s h%d", name, ord), snap.Harmonics[ord], r, tc.harmTol)
	}

	pure := NewAnalyzer(s, testkit.Clock(t0)).Analyze(distorted(tc.n, rate, f0, nil))
	if pure.THD > tc.pureTHD {
		t.Errorf("%s: pure sine THD = %.5f%%, want <= %.5f%%", name, 100*pure.THD, 100*tc.pureTHD)
	}
}

// amBlocks は振幅 0.5・周波数 f0 の正弦波を相対振幅 depth・周波数 fm で振幅変調した信号を、n サンプルの
// ブロックに分けて dur 秒ぶん返す。
func amBlocks(rate, n int, f0, fm, depth, dur float64) [][]float64 {
	blocks := make([][]float64, int(dur*float64(rate))/n)
	for b := range blocks {
		blk := make([]float64, n)
		for i := range blk {
			ts := float64(b*n+i) / float64(rate)
			blk[i] = 0.5 * (1 + depth*math.Sin(2*math.Pi*fm*ts)) * math.Sin(2*math.Pi*f0*ts)
		}

		blocks[b] = blk
	}

	return blocks
}

// TestFlickerResponse は簡易フリッカ指標の周波数特性を検証する。1% の正弦波の振幅変調の相対変動 RMS は 0.707% で、
// 1 周期 RMS は変動を 1 周期で平均するので、ほぼ sinc(fm/f0) 倍になる（60 Hz の 8.8 Hz で 96.5%。15 Hz では
// 半周期ごとの値の取り方で 2% ほど大きく出る）。
// FFT のブロックごとの基本波振幅（旧実装、毎秒 5.86 個）では、8.8 Hz が 49%、15 Hz が 3% にしか見えていなかった。
// 変調の無い正弦波（系統周波数が ±0.2 Hz ずれていても）の値は 0.01% 未満。
func TestFlickerResponse(t *testing.T) {
	t.Parallel()

	const depth = 0.01

	for _, f0 := range []float64{49.8, 50, 60, 60.2} {
		if pst := flickerAfter(f0, 0, depth); pst > 0.0001 {
			t.Errorf("f0=%.1f: steady sine Pst = %.4f%%, want < 0.01%%", f0, 100*pst)
		}

		for _, fm := range []float64{0.5, 4, 8.8, 15} {
			x := math.Pi * fm / f0
			want := depth / math.Sqrt2 * math.Sin(x) / x
			testkit.Approx(t, fmt.Sprintf("f0=%.1f fm=%.1f", f0, fm), flickerAfter(f0, fm, depth), want, 0.03*want)
		}
	}
}

// flickerAfter は基本波 f0 を fm・depth で振幅変調した信号を 12 秒流し、最後の簡易フリッカ指標（gain 1）を返す。
func flickerAfter(f0, fm, depth float64) float64 {
	const (
		rate = 48000
		n    = 9600
	)

	a := NewAnalyzer(Settings{
		SampleRate: rate, BlockSize: n, FlickerWindow: 10 * time.Second, FlickerGain: 1,
		Input: dsp.Range{Min: -1, Max: 1}, MinSignal: 0.05,
	}, testkit.Clock(t0))

	var pst float64
	for _, blk := range amBlocks(rate, n, f0, fm, depth, 12) {
		pst = a.Analyze(blk).FlickerPst
	}

	return pst
}

// TestSpectrumNoSignal は信号の無いブロック（停電で雑音だけ）で、THD・高調波・フリッカを出さず、過渡を数えず、
// フリッカの履歴を捨てることを検証する。ブロックの RMS から決める過渡のしきい値は雑音だけだと縮むので、
// 旧実装では雑音を毎秒 500 回以上の過渡と数え、THD は 500% を超えていた。
func TestSpectrumNoSignal(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000
		n    = 9600
	)

	a := NewAnalyzer(Settings{
		SampleRate: rate, BlockSize: n, TransientK: 1.6, FlickerWindow: 10 * time.Second, FlickerGain: 50,
		Input: dsp.Range{Min: -1, Max: 1}, MinSignal: 0.05,
	}, testkit.Clock(t0))

	for _, blk := range amBlocks(rate, n, 60, 0, 0, 2) {
		a.Analyze(blk)
	}

	// ±3 LSB（24 bit）の雑音
	noise := make([]float64, n)
	for i := range noise {
		noise[i] = float64((i*7919)%7-3) / (1 << 23)
	}

	snap := a.Analyze(noise)
	checkNoSignal(t, &snap)

	if len(a.flicker.hist) != 0 {
		t.Errorf("flicker history kept through the outage: %d", len(a.flicker.hist))
	}

	// 復帰後は解析を再開する
	snap = a.Analyze(amBlocks(rate, n, 60, 0, 0, 0.2)[0])
	if !snap.SignalPresent || snap.Harmonics == nil {
		t.Errorf("recovered: present=%t harm=%v", snap.SignalPresent, snap.Harmonics)
	}

	testkit.Approx(t, "recovered amplitude", snap.Amplitude, 0.5, 1e-3)
}

// checkNoSignal は信号の無いブロックの結果が、THD・高調波・フリッカを持たず、過渡を数えず、ノイズ床は出すことを確かめる。
func checkNoSignal(t *testing.T, snap *Snapshot) {
	t.Helper()

	if snap.SignalPresent || snap.Harmonics != nil || snap.THD != 0 || snap.FlickerPst != 0 {
		t.Errorf("no signal: present=%t harm=%v THD=%v Pst=%v, want false/nil/0/0",
			snap.SignalPresent, snap.Harmonics, snap.THD, snap.FlickerPst)
	}

	if snap.TransientTotal != 0 {
		t.Errorf("no signal: transients = %d, want 0", snap.TransientTotal)
	}

	if snap.NoiseFloorDBFS > -100 {
		t.Errorf("noise floor = %v dBFS, want the residual noise (< -100)", snap.NoiseFloorDBFS)
	}

	// 振幅比は信号が無くても出す（-signal-min と比べる値）
	if snap.Amplitude <= 0 || snap.Amplitude >= 0.05 {
		t.Errorf("no signal: amplitude = %v, want the residual (0 < a < 0.05)", snap.Amplitude)
	}
}

// TestSpectrumClipped は値域の端（|x| >= 0.98）に入ったサンプルを振り切れとして数えることを検証する。
func TestSpectrumClipped(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000
		n    = 9600
	)

	a := NewAnalyzer(Settings{SampleRate: rate, BlockSize: n, Input: dsp.Range{Min: -1, Max: 1}}, testkit.Clock(t0))

	blk := testkit.Sine(n, 60, rate)
	for i := range blk {
		blk[i] = math.Max(-0.999, math.Min(0.999, 1.2*blk[i]))
	}

	want := dsp.Range{Min: -1, Max: 1}.CountNearLimit(blk)
	if want == 0 {
		t.Fatal("test signal does not reach the limits")
	}

	if got := a.Analyze(blk).ClippedTotal; got != want {
		t.Errorf("ClippedTotal = %d, want %d", got, want)
	}

	if got := a.Analyze(blk).ClippedTotal; got != 2*want {
		t.Errorf("ClippedTotal after 2 blocks = %d, want %d", got, 2*want)
	}
}
