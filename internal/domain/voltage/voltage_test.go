package voltage

import (
	"fmt"
	"math"
	"testing"
	"time"

	"acmon/internal/domain/dsp"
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

// TestJudge はしきい値とヒステリシスによるサグ/スウェル/停電のエッジ計数と、停電の継続時間を検証する。
func TestJudge(t *testing.T) {
	t.Parallel()

	a := NewAnalyzer(
		&Settings{Thresholds: Thresholds{Sag: 95, Swell: 107, Interruption: 10, Hysteresis: 1.0}},
		testkit.Clock(t0),
	)

	a.judge(100, 0) // 正常

	if a.sag.Total() != 0 || a.swell.Total() != 0 {
		t.Fatalf("normal: sag=%d swell=%d, want 0/0", a.sag.Total(), a.swell.Total())
	}

	a.judge(90, 0.1) // サグ突入（エッジで +1）
	a.judge(90, 0.2) // ラッチ中は加算しない

	if a.sag.Total() != 1 {
		t.Errorf("sag latch: got %d, want 1", a.sag.Total())
	}

	a.judge(95.5, 0.3) // ヒステリシス帯（95<v<96）内はラッチ継続

	if !a.sag.Active() {
		t.Error("should remain in sag at 95.5")
	}

	a.judge(97, 0.4) // しきい値+ヒステリシス超で復帰

	if a.sag.Active() {
		t.Error("should clear sag above 96")
	}

	a.judge(90, 0.5) // 再突入で +1

	if a.sag.Total() != 2 {
		t.Errorf("second sag: got %d, want 2", a.sag.Total())
	}

	a.judge(110, 0.6) // スウェル突入

	if a.swell.Total() != 1 {
		t.Errorf("swell: got %d, want 1", a.swell.Total())
	}

	// 停電: 1.0 秒に 10 V を下回り（サグとしても +1）、10.5 V（ヒステリシス帯）を経て 11.2 V の 1.5 秒に復帰する
	a.judge(0.3, 1.0)
	a.judge(10.5, 1.2)
	testkit.Approx(t, "ongoing interruption", a.interruption.seconds(1.3), 0.3, 1e-12)
	a.judge(11.2, 1.5)
	a.judge(0, 2.0) // 2 回目は 0.25 秒
	a.judge(100, 2.25)

	if a.interruption.total() != 2 || a.sag.Total() != 3 {
		t.Errorf("interruptions=%d sags=%d, want 2/3", a.interruption.total(), a.sag.Total())
	}

	testkit.Approx(t, "interruption seconds", a.interruption.seconds(9), 0.75, 1e-12)
}

// TestAnalyzerI2S は I2S（48kHz、正規化サンプル）の入力を合成正弦波で窓に流し、
// 校正係数の掛け方・周波数・実測レート・クレストファクタ・サグ判定を検証する。
// サグは半周期ごとの 1 周期 RMS で数え、その DC と周期は直前の窓から取るので、2 つ目の窓から数える。
func TestAnalyzerI2S(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000.0
		amp  = 0.76 // フルスケール比（100V 相当）
		fund = 60.0
		cal  = 90.0 * math.Sqrt2 / amp // RMS 1 単位 → 90V になる係数（サグ域）
	)

	wall := time.Date(2026, 12, 7, 12, 0, 0, 0, time.UTC)
	a := NewAnalyzer(&Settings{
		SampleRate:  rate,
		Window:      200 * time.Millisecond,
		Calibration: cal,
		Thresholds:  Thresholds{Sag: 95, Swell: 107, Hysteresis: 1},
		Input:       dsp.Range{Min: -1, Max: 1},
		MinSignal:   0.05,
	}, testkit.Clock(wall))

	if a.WindowSamples() != 9600 {
		t.Fatalf("WindowSamples = %d, want 9600 (200ms × 48kHz)", a.WindowSamples())
	}

	period := time.Duration(math.Round(float64(time.Second) / rate))
	a.Reset(t0.Add(-period))

	// DC（0.1）は除去される
	samples := testkit.Sine(2*a.WindowSamples(), fund, rate)
	for i := range samples {
		samples[i] = 0.1 + amp*samples[i]
	}

	snaps := addAll(a, samples, rate)
	if len(snaps) != 2 {
		t.Fatalf("windows completed = %d, want 2", len(snaps))
	}

	snap := snaps[1]

	testkit.Approx(t, "VoltageRMS", snap.VoltageRMS, 90, 0.01)
	testkit.Approx(t, "FrequencyHz", snap.FrequencyHz, fund, 0.001)
	testkit.Approx(t, "SampleRate", snap.SampleRate, rate, 0.01)
	testkit.Approx(t, "CrestFactor", snap.CrestFactor, math.Sqrt2, 0.001)
	testkit.Approx(t, "Amplitude", snap.Amplitude, amp, 0.001)

	// 最初の窓では DC と周期が決まっていないので数えない
	if snaps[0].SagTotal != 0 || snap.SagTotal != 1 || snap.SwellTotal != 0 {
		t.Errorf("sag=%d→%d swell=%d, want 0→1/0", snaps[0].SagTotal, snap.SagTotal, snap.SwellTotal)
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

	a := NewAnalyzer(&Settings{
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

	a := NewAnalyzer(&Settings{SampleRate: 100, Window: 100 * time.Millisecond}, testkit.Clock(t0))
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

// addAll は samples を rate[SPS] の等間隔の時刻（t0 から）で a に流し、埋まった窓の結果を順に返す。
func addAll(a *Analyzer, samples []float64, rate float64) []Snapshot {
	var snaps []Snapshot

	for i, v := range samples {
		if s, ok := a.Add(v, t0.Add(time.Duration(float64(i)/rate*float64(time.Second)))); ok {
			snaps = append(snaps, s)
		}
	}

	return snaps
}

// SPI（MCP3208）の HAT の設計値: VMID 2048 カウント、100 V で 1020.4 カウント RMS（校正係数 0.098）。
const (
	spiMid     = 2048.0
	spiCal     = 0.098
	spiRate    = 8000.0
	i2sRate    = 48000.0
	i2sCal     = 187.0
	nominalRMS = 100.0
)

// lineSource は合成の系統電圧の入力元（SPI か I2S）。
type lineSource struct {
	name  string
	rate  float64
	cal   float64
	mid   float64
	input dsp.Range
}

var lineSources = []lineSource{
	{name: "spi", rate: spiRate, cal: spiCal, mid: spiMid, input: dsp.Range{Min: 0, Max: 4095}},
	{name: "i2s", rate: i2sRate, cal: i2sCal, mid: 0, input: dsp.Range{Min: -1, Max: 1}},
}

// newLineAnalyzer は src の入力元・既定のしきい値（95/107 V、停電 10 V、ヒステリシス 1 V）の解析器を返す。
func newLineAnalyzer(src lineSource) *Analyzer {
	a := NewAnalyzer(&Settings{
		SampleRate:  src.rate,
		Window:      200 * time.Millisecond,
		Calibration: src.cal,
		Thresholds:  Thresholds{Sag: 95, Swell: 107, Interruption: 10, Hysteresis: 1},
		Input:       src.input,
		MinSignal:   0.05,
	}, testkit.Clock(t0))
	a.Reset(t0.Add(-time.Duration(float64(time.Second) / src.rate)))

	return a
}

// feed は時刻 [0, dur) の系統電圧 volts(t)[V 瞬時値] を src の単位にして a に流し、最後の窓の結果を返す。
func feed(a *Analyzer, src lineSource, dur float64, volts func(t float64) float64) Snapshot {
	var last Snapshot

	n := int(dur * src.rate)
	for i := range n {
		ts := float64(i) / src.rate
		if s, ok := a.Add(src.mid+volts(ts)/src.cal, t0.Add(time.Duration(ts*float64(time.Second)))); ok {
			last = s
		}
	}

	return last
}

// sine は実効値 rms[V]・周波数 f の瞬時値。
func sine(rms, f float64) func(t float64) float64 {
	return func(t float64) float64 { return rms * math.Sqrt2 * math.Sin(2*math.Pi*f*t) }
}

// dip は sine(nominalRMS, f) を、t が [from, from+cycles/f) の間だけ depth 倍にした瞬時値。
func dip(f, from, cycles, depth float64) func(t float64) float64 {
	return func(t float64) float64 {
		v := sine(nominalRMS, f)(t)
		if t >= from && t < from+cycles/f {
			v *= depth
		}

		return v
	}
}

// TestShortDipsCounted は 200 ms の窓では薄まって見えない短いサグ（1 周期の 0%・50%）と、窓の境目をまたぐサグを、
// 半周期ごとの 1 周期 RMS で数えることを検証する（窓の RMS ではそれぞれ 95.7 V・96.8 V・93 V 台にしかならない）。
func TestShortDipsCounted(t *testing.T) {
	t.Parallel()

	cases := []struct {
		name         string
		from, cycles float64 // 落ち込みの始まり[s]（基本波の周期の倍数からずらす）と長さ[周期]
		depth        float64
		wantSag      uint64
		wantSwell    uint64
		f            float64
	}{
		{name: "1 cycle to 0%", from: 0.5013, cycles: 1, depth: 0, wantSag: 1, f: 60},
		{name: "1 cycle to 50%", from: 0.5037, cycles: 1, depth: 0.5, wantSag: 1, f: 50},
		{
			name:    "2 cycles to 50% across the window boundary",
			from:    0.6 - 1.0/60,
			cycles:  2,
			depth:   0.5,
			wantSag: 1,
			f:       60,
		},
		{
			// 窓の最後の半周期（窓を閉じたときに貯めかけの半周期を捨てていた間）
			name:    "half cycle to 0% just before the window boundary",
			from:    0.6 - 0.5/60,
			cycles:  0.5,
			depth:   0,
			wantSag: 1,
			f:       60,
		},
		{name: "1 cycle to 115%", from: 0.5021, cycles: 1, depth: 1.15, wantSwell: 1, f: 60},
		{name: "2 cycles to 0%", from: 0.5013, cycles: 2, depth: 0, wantSag: 1, f: 60},
		{name: "2 cycles to 0% at 50 Hz", from: 0.5013, cycles: 2, depth: 0, wantSag: 1, f: 50},
	}

	for _, src := range lineSources {
		for _, tc := range cases {
			name := fmt.Sprintf("%s %s", src.name, tc.name)
			a := newLineAnalyzer(src)
			snap := feed(a, src, 1.2, dip(tc.f, tc.from, tc.cycles, tc.depth))

			if snap.SagTotal != tc.wantSag || snap.SwellTotal != tc.wantSwell {
				t.Errorf(
					"%s: sag=%d swell=%d, want %d/%d",
					name,
					snap.SagTotal,
					snap.SwellTotal,
					tc.wantSag,
					tc.wantSwell,
				)
			}
		}
	}
}

// TestSteadyNoEvents は公称値からずれた周波数（±0.2 Hz）の正弦波で、半周期 RMS がしきい値（±5%・+7%）を誤って
// 越えないこと（窓の長さが系統の周期に合っていること）と、電圧・周波数を検証する。
func TestSteadyNoEvents(t *testing.T) {
	t.Parallel()

	for _, src := range lineSources {
		for _, f := range []float64{49.8, 50, 50.2, 59.8, 60, 60.2} {
			name := fmt.Sprintf("%s %.1fHz", src.name, f)
			a := newLineAnalyzer(src)
			snap := feed(a, src, 3, sine(nominalRMS, f))

			if snap.SagTotal != 0 || snap.SwellTotal != 0 || snap.InterruptionTotal != 0 || snap.ClippedTotal != 0 {
				t.Errorf(
					"%s: sag=%d swell=%d interruption=%d clipped=%d, want 0",
					name,
					snap.SagTotal,
					snap.SwellTotal,
					snap.InterruptionTotal,
					snap.ClippedTotal,
				)
			}

			if !snap.SignalPresent {
				t.Errorf("%s: SignalPresent = false", name)
			}

			testkit.Approx(t, name+" V", snap.VoltageRMS, nominalRMS, 0.3)
			// 振幅比: SPI は 100 V で 1020 カウント RMS → 0.705、I2S は RMS 0.535 → 0.756
			testkit.Approx(t, name+" amplitude", snap.Amplitude,
				nominalRMS/src.cal*math.Sqrt2/src.input.FullScale(), 0.002)
			testkit.Approx(t, name+" Hz", snap.FrequencyHz, f, 0.01)
			testkit.Approx(t, name+" period", a.cycle.Period(), 1/f, 1e-5)
		}
	}
}

// TestNoSignal は停電（信号が無く ±2 LSB の雑音だけ）の窓で、周波数・クレストファクタを出さず（0）、
// 電圧は出し続け、停電をサグとして 1 回数えることを検証する。ヒステリシスの無いゼロクロスでは
// 雑音を数えて周波数が約 1.9 kHz になっていた。
func TestNoSignal(t *testing.T) {
	t.Parallel()

	src := lineSources[0]
	a := newLineAnalyzer(src)
	feed(a, src, 1, sine(nominalRMS, 60))

	noise := []float64{2, -1, 0, 1, -2, 1, -1, 0, 2, -2, 0, 1}
	i := 0
	snap := feed(a, src, 1, func(float64) float64 {
		i++

		return noise[i%len(noise)] * src.cal
	})

	if snap.SignalPresent || snap.FrequencyHz != 0 || snap.FreqDeviation != 0 || snap.CrestFactor != 0 {
		t.Errorf("no signal: present=%t f=%v dev=%v crest=%v, want false/0/0/0",
			snap.SignalPresent, snap.FrequencyHz, snap.FreqDeviation, snap.CrestFactor)
	}

	if snap.VoltageRMS <= 0 || snap.VoltageRMS > 1 {
		t.Errorf("no signal: V = %v, want the residual (0 < V <= 1)", snap.VoltageRMS)
	}

	checkOutage(t, &snap)

	// 復帰したら周波数を出し直す
	snap = feed(a, src, 0.6, sine(nominalRMS, 60))
	if !snap.SignalPresent || math.Abs(snap.FrequencyHz-60) > 0.01 {
		t.Errorf("recovered: present=%t f=%v", snap.SignalPresent, snap.FrequencyHz)
	}
}

// checkOutage は停電（±2 LSB の雑音だけ）の窓の結果が、停電をサグとしても 1 回数え、振幅比を出し続ける
// （-signal-min と比べる値。±2 LSB の雑音は 0.1% 未満）ことを確かめる。
func checkOutage(t *testing.T, snap *Snapshot) {
	t.Helper()

	if snap.SagTotal != 1 || snap.InterruptionTotal != 1 {
		t.Errorf("interruption: sag=%d interruption=%d, want 1/1", snap.SagTotal, snap.InterruptionTotal)
	}

	if snap.Amplitude <= 0 || snap.Amplitude >= 0.001 {
		t.Errorf("no signal: amplitude = %v, want the residual (0 < a < 0.001)", snap.Amplitude)
	}
}

// TestInterruption は停電（0 V）を、長さや窓の境目をまたぐかによらず 1 回と数え（サグとしても 1 回）、
// 継続時間を 1 周期 RMS の判定どおりに出すことを検証する。1 周期 RMS が 10 V を下回るのはふつう停電が 1 周期を
// 覆ってから（ゼロクロスの近くで切れたときは少し早い）で、復帰は 1 周期を待たずに判定される。判定は半周期ごと
// なので、継続時間は実際より 0.4〜1.4 周期短く出る（切れる位相と長さを振った合成波形で確かめた範囲）。
func TestInterruption(t *testing.T) {
	t.Parallel()

	cases := []struct {
		from, dur, f float64 // 停電の始まり[s]・長さ[s]・系統周波数[Hz]
	}{
		{from: 0.5013, dur: 0.5, f: 60},
		{from: 0.5013, dur: 0.5, f: 50},
		{from: 0.59, dur: 0.12, f: 60}, // 窓の境目（0.6 秒）をまたぐ
		{from: 0.5013, dur: 3.0 / 60, f: 60},
		{from: 0.4, dur: 1.3, f: 50}, // 窓 6 つにわたる
	}

	for _, src := range lineSources {
		for _, tc := range cases {
			name := fmt.Sprintf("%s %.0fHz %.3fs from %.3fs", src.name, tc.f, tc.dur, tc.from)
			snap := feed(
				newLineAnalyzer(src),
				src,
				tc.from+tc.dur+0.6,
				dropTo0(sine(nominalRMS, tc.f), tc.from, tc.dur),
			)
			checkInterruption(t, name, &snap, tc.dur, tc.f)
		}
	}
}

// checkInterruption は長さ dur[s]（系統周波数 f）の停電を 1 回だけ流した結果が、停電とサグを 1 回ずつ数え、
// 継続時間を実際より 0.3〜1.5 周期短く出していることを確かめる。
func checkInterruption(t *testing.T, name string, snap *Snapshot, dur, f float64) {
	t.Helper()

	if snap.InterruptionTotal != 1 || snap.SagTotal != 1 || snap.SwellTotal != 0 {
		t.Errorf("%s: interruption=%d sag=%d swell=%d, want 1/1/0",
			name, snap.InterruptionTotal, snap.SagTotal, snap.SwellTotal)
	}

	if got := snap.InterruptionSeconds; got < dur-1.5/f || got > dur-0.3/f {
		t.Errorf("%s: seconds = %v, want %v minus 0.3〜1.5 cycles", name, got, dur)
	}
}

// TestInterruptionOngoing は続いている停電の継続時間を、窓の終わりまで足して出す（カウンタが停電中も増える）
// ことを検証する。
func TestInterruptionOngoing(t *testing.T) {
	t.Parallel()

	src := lineSources[0]
	a := newLineAnalyzer(src)

	var seconds []float64

	n := int(2 * src.rate)
	for i := range n {
		ts := float64(i) / src.rate

		v := 0.0
		if ts < 0.5 {
			v = sine(nominalRMS, 60)(ts)
		}

		if snap, ok := a.Add(src.mid+v/src.cal, t0.Add(time.Duration(ts*float64(time.Second)))); ok && ts > 0.6 {
			seconds = append(seconds, snap.InterruptionSeconds)
		}
	}

	for i := 1; i < len(seconds); i++ {
		testkit.Approx(t, fmt.Sprintf("window %d step", i), seconds[i]-seconds[i-1], 0.2, 1e-3)
	}

	if last := seconds[len(seconds)-1]; last < 1.4 || last > 1.5 {
		t.Errorf("seconds at 2 s = %v, want about 2 - 0.5 - 1/60", last)
	}
}

// TestInterruptionAcrossRestart は停電中に取り込みをやり直したとき（arecord の再起動）も停電を 1 回と数え、
// 継続時間の counter を減らさないことを検証する。I2S の時刻はサンプル番号から決めるので、再起動で壁時計に付け直すと
// 発振器の偏差がたまったぶん前後に飛ぶ。先へ飛んだら途切れの間も停電として足し、後ろへ飛んだら飛んだぶんは足さない。
func TestInterruptionAcrossRestart(t *testing.T) {
	t.Parallel()

	src := lineSources[1]
	outage := dropTo0(sine(nominalRMS, 60), 0.5, 1.5) // 0.5〜2.0 s。1 s で取り込みをやり直す

	for _, tc := range []struct{ shift, want float64 }{
		{shift: 1, want: 2.5},    // 1 s 先へ飛ぶ: 途切れの 1 s も足す
		{shift: -0.5, want: 1.0}, // 0.5 s 後ろへ飛ぶ: 飛んだ 0.5 s は足さない
	} {
		name := fmt.Sprintf("shift %+.1fs", tc.shift)
		a := newLineAnalyzer(src)
		snaps := feedSpan(a, src, 0, 1, 0, outage)
		a.Reset(t0.Add(time.Duration((1 + tc.shift - 1/src.rate) * float64(time.Second))))
		snaps = append(snaps, feedSpan(a, src, 1, 1.6, tc.shift, outage)...)

		for i := 1; i < len(snaps); i++ {
			if prev, got := snaps[i-1].InterruptionSeconds, snaps[i].InterruptionSeconds; got < prev {
				t.Errorf("%s: seconds went down at window %d: %v -> %v", name, i, prev, got)
			}
		}

		checkInterruption(t, name, &snaps[len(snaps)-1], tc.want, 60)
	}
}

// feedSpan は時刻 [from, from+dur) の系統電圧 volts(t)[V 瞬時値] を src の単位にし、取得時刻を shift[s] ずらして
// a に流し、閉じた窓の結果を返す。
func feedSpan(a *Analyzer, src lineSource, from, dur, shift float64, volts func(t float64) float64) []Snapshot {
	var snaps []Snapshot

	first := int(math.Round(from * src.rate))
	for i := range int(math.Round(dur * src.rate)) {
		ts := float64(first+i) / src.rate
		if s, ok := a.Add(src.mid+volts(ts)/src.cal, t0.Add(time.Duration((ts+shift)*float64(time.Second)))); ok {
			snaps = append(snaps, s)
		}
	}

	return snaps
}

// TestClipped は値域の端（SPI の上限 139.6 V 付近）を越える電圧でサンプルを振り切れとして数えることを検証する。
func TestClipped(t *testing.T) {
	t.Parallel()

	src := lineSources[0]
	a := newLineAnalyzer(src)
	clip := func(t float64) float64 {
		// ADC の値域（0〜4095）に収めたうえで、145 V の正弦波を流す
		c := spiMid + sine(145, 60)(t)/spiCal

		return (math.Max(0, math.Min(4095, c)) - spiMid) * spiCal
	}

	snap := feed(a, src, 0.2, clip)
	if snap.ClippedTotal == 0 {
		t.Error("145 V: ClippedTotal = 0, want > 0")
	}
}

// TestDipAwayFromNominal は、落ち込みでゼロクロスが欠けた窓の後も、しきい値の近く（97 V・104 V）で誤ってサグ・
// スウェルを数えないことを検証する。ゼロクロスの本数から周波数を出すと、1 周期の欠けで 55 Hz 前後に見え、
// その周期で 1 周期 RMS を取ると次の窓の値が ±5% ほど揺れる。
func TestDipAwayFromNominal(t *testing.T) {
	t.Parallel()

	type dipCase struct {
		src           lineSource
		base, f, size float64
	}

	cases := make([]dipCase, 0, 8*len(lineSources))

	for _, src := range lineSources {
		for _, base := range []float64{97, 104} {
			for _, f := range []float64{50, 60} {
				cases = append(cases, dipCase{src, base, f, 1}, dipCase{src, base, f, 2})
			}
		}
	}

	for _, tc := range cases {
		snap := feed(newLineAnalyzer(tc.src), tc.src, 1.6, dropTo0(sine(tc.base, tc.f), 0.5013, tc.size/tc.f))
		if snap.SagTotal != 1 || snap.SwellTotal != 0 {
			t.Errorf("%s %.0fV %.0fHz %.0f cycles to 0%%: sag=%d swell=%d, want 1/0",
				tc.src.name, tc.base, tc.f, tc.size, snap.SagTotal, snap.SwellTotal)
		}
	}
}

// dropTo0 は v を、t が [from, from+dur) の間だけ 0 にした瞬時値。
func dropTo0(v func(t float64) float64, from, dur float64) func(t float64) float64 {
	return func(t float64) float64 {
		if t >= from && t < from+dur {
			return 0
		}

		return v(t)
	}
}

// TestShortGapNoEvents は SPI のサンプルが数 ms 欠けても（半周期より短い途切れ）、誤ってサグ・スウェルを数えない
// ことを検証する。欠けを 1 本の台形でつなぐと、4 ms で 1 周期 RMS が ±7% ほどずれる。
func TestShortGapNoEvents(t *testing.T) {
	t.Parallel()

	for _, f := range []float64{50, 60} {
		for _, gap := range []int{7, 8, 16, 32, 48, 64} {
			if snap := feedWithGap(f, gap); snap.SagTotal != 0 || snap.SwellTotal != 0 {
				t.Errorf("%.0fHz gap %d samples: sag=%d swell=%d, want 0/0", f, gap, snap.SagTotal, snap.SwellTotal)
			}
		}
	}
}

// feedWithGap は SPI に 100 V・f の正弦波を 2 秒流し、0.5 秒から gap サンプル（gap × 125 µs）を欠かせて、
// 最後の窓の結果を返す。
func feedWithGap(f float64, gap int) Snapshot {
	src := lineSources[0]
	a := newLineAnalyzer(src)

	var snap Snapshot

	for i := range int(2 * src.rate) {
		if i >= 4000 && i < 4000+gap {
			continue
		}

		ts := float64(i) / src.rate

		s, ok := a.Add(src.mid+sine(nominalRMS, f)(ts)/src.cal, t0.Add(time.Duration(ts*float64(time.Second))))
		if ok {
			snap = s
		}
	}

	return snap
}
