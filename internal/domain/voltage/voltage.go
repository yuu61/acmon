// Package voltage は ZMPT 系統（ZMPT101B で降圧した系統電圧の波形）の解析を受け持つ。
// サンプルを窓に貯め、窓ごとに RMS・振幅比・周波数・クレストファクタを算出する。サグ・スウェル・停電は窓とは
// 別に、1 周期の RMS を半周期ごとに求めて数える（IEC 61000-4-30 の Urms(1/2) に倣う）。
// 入力元（MCP3208 を SPI で読むか、PCM1808 の R ch を I2S で読むか）にはよらない。
package voltage

import (
	"math"
	"time"

	"acmon/internal/domain/dsp"
	"acmon/internal/domain/threshold"
)

// 解析の定数。
const (
	minWindowSamples = 16   // 解析窓の最小サンプル数
	freq5060SplitHz  = 55.0 // これ未満なら 50Hz 系とみなす公称周波数の境界
	minLineHz        = 45.0 // 半周期 RMS の周期に使う周波数の下限[Hz]（これを外れた測定値は使わない）
	maxLineHz        = 65.0 // 同、上限[Hz]
)

// Thresholds はサグ・スウェル・停電の判定しきい値[V]。
type Thresholds struct {
	Sag          float64 // これを下回るとサグ
	Swell        float64 // これを上回るとスウェル
	Interruption float64 // これを下回ると停電（サグとしても数える）
	Hysteresis   float64 // 復帰に要する戻り幅
}

// Settings は電圧解析の設定。
type Settings struct {
	SampleRate  float64       // 入力元のサンプルレート[SPS]
	Window      time.Duration // 解析窓
	Calibration float64       // RMS 1 単位あたりの系統電圧[V]。0 以下は未校正（電圧 0、サグ・スウェル・停電の判定なし）
	Thresholds  Thresholds
	Input       dsp.Range // 入力の値域（SPI はカウント、I2S は -1〜1）。振り切れと信号の有無の判定に使う
	MinSignal   float64   // 信号ありとみなす最小の振幅（フルスケール振幅に対する比）
}

// Snapshot は直近の窓の解析結果と、それまでの累積カウンタ。
// SignalPresent が false（停電など）の窓では、CrestFactor・FrequencyHz・FreqDeviation は意味を持たないので 0。
type Snapshot struct {
	VoltageRMS          float64
	CrestFactor         float64
	FrequencyHz         float64
	FreqDeviation       float64
	SignalPresent       bool    // 窓の振幅が Settings.MinSignal 以上
	Amplitude           float64 // 窓の振幅（RMS × √2）のフルスケール振幅に対する比（SignalPresent の判定に使う値）
	SagTotal            uint64
	SwellTotal          uint64
	InterruptionTotal   uint64  // 停電（1 周期 RMS が Thresholds.Interruption を下回った）の回数
	InterruptionSeconds float64 // 停電の継続時間の合計[s]（続いている停電は窓の終わりまで）
	ClippedTotal        uint64  // 値域の端（振り切れ）に入ったサンプルの累計
	SampleRate          float64 // 実測達成レート
	Overruns            uint64
	LastSample          time.Time // 窓の解析を終えた時刻（壁時計）
}

// Analyzer は ZMPT 系統のサンプルを窓に貯め、窓が埋まるたびに解析結果を返す。
// 呼び出すのは入力元の 1 ゴルーチンだけ。
type Analyzer struct {
	// 設定から決まる値。
	cal       float64
	winLen    int
	input     dsp.Range
	minSignal float64
	now       func() time.Time // Snapshot.LastSample に使う壁時計

	// 貯めている窓。
	winStart time.Time
	raw      []float64
	tsec     []float64 // 各サンプルの winStart からの秒

	// 半周期ごとの 1 周期 RMS（サグ・スウェル・停電の判定）。DC と周期は直前の窓の値を使うので、最初の窓が
	// 埋まるまで（と、信号のある窓で周波数が測れるまで）は判定しない。
	cycle  dsp.CycleRMS
	dc     float64   // 直前の窓の平均
	haveDC bool      // dc が埋まっている
	epoch  time.Time // 半周期 RMS に渡す時刻の起点

	// 累積の判定とカウンタ。
	sag          threshold.Detector
	swell        threshold.Detector
	interruption interruptionMeter
	clipped      uint64
	overruns     uint64
}

// NewAnalyzer は s のサンプルレートと解析窓・校正係数で解析器を生成する。
// now は Snapshot.LastSample に入れる壁時計（通常は time.Now）。
func NewAnalyzer(s *Settings, now func() time.Time) *Analyzer {
	winLen := max(int(s.SampleRate*s.Window.Seconds()), minWindowSamples)

	return &Analyzer{
		cal:          s.Calibration,
		winLen:       winLen,
		input:        s.Input,
		minSignal:    s.MinSignal,
		now:          now,
		raw:          make([]float64, 0, winLen),
		tsec:         make([]float64, 0, winLen),
		sag:          threshold.Below(s.Thresholds.Sag, s.Thresholds.Hysteresis),
		swell:        threshold.Above(s.Thresholds.Swell, s.Thresholds.Hysteresis),
		interruption: newInterruptionMeter(s.Thresholds.Interruption, s.Thresholds.Hysteresis),
	}
}

// WindowSamples は解析窓のサンプル数を返す。
func (a *Analyzer) WindowSamples() int {
	return a.winLen
}

// Reset は貯めかけの窓と半周期を捨て、次の窓の起点時刻を start にする。
// start は次に Add するサンプルの 1 周期前（実測レートを正しく出すため）。
func (a *Analyzer) Reset(start time.Time) {
	a.startWindow(start)
	a.cycle.Reset()

	if a.epoch.IsZero() {
		a.epoch = start
	}
}

// CountOverrun は取りこぼし（SPI の遅延・失敗、arecord の再起動）を 1 回計上する。
func (a *Analyzer) CountOverrun() {
	a.overruns++
}

// Add はサンプル 1 個（値と取得時刻）を窓に加える。窓が埋まったら解析して次の窓を始め、
// その結果と true を返す。
func (a *Analyzer) Add(v float64, ts time.Time) (Snapshot, bool) {
	if a.input.NearLimit(v) {
		a.clipped++
	}

	a.addCycle(v, ts)

	a.raw = append(a.raw, v)
	a.tsec = append(a.tsec, ts.Sub(a.winStart).Seconds())

	if len(a.raw) < a.winLen {
		return Snapshot{}, false
	}

	snap := a.analyze(ts)
	a.startWindow(ts)

	return snap, true
}

// startWindow は貯めた窓を捨て、次の窓の起点時刻を start にする。半周期 RMS は窓と関係なく時刻で進むので、
// サンプルが続いている限り区切り直さない（窓ごとに区切り直すと、貯めかけの最後の半周期がどの 1 周期 RMS にも
// 入らず、窓の終わりの半周期の落ち込みを見逃していた）。
func (a *Analyzer) startWindow(start time.Time) {
	a.raw = a.raw[:0]
	a.tsec = a.tsec[:0]
	a.winStart = start
}

// addCycle はサンプルを半周期 RMS に流し、半周期が閉じたらサグ・スウェル・停電を判定する。
func (a *Analyzer) addCycle(v float64, ts time.Time) {
	if !a.haveDC {
		return
	}

	if a.epoch.IsZero() {
		a.epoch = ts
	}

	t := ts.Sub(a.epoch).Seconds()

	rms, ok := a.cycle.Add(v-a.dc, t)
	if ok && a.cal > 0 {
		a.judge(rms*a.cal, t)
	}
}

// analyze は埋まった窓を解析する。end は窓の最後のサンプルの時刻。
// 信号が無い窓（停電など）では、周波数とクレストファクタを出さず、半周期 RMS の周期も変えない。
// 電圧とサグ・スウェル・停電の判定は止めない（停電はサグとしても数える）。
func (a *Analyzer) analyze(end time.Time) Snapshot {
	a.dc, a.haveDC = dsp.Mean(a.raw), true

	s := dsp.RemoveDC(a.raw)
	rmsUnits := dsp.RMS(s)
	present := a.input.HasSignal(rmsUnits, a.minSignal)

	snap := Snapshot{
		VoltageRMS:          rmsUnits * a.cal,
		SignalPresent:       present,
		Amplitude:           a.input.Amplitude(rmsUnits),
		SagTotal:            a.sag.Total(),
		SwellTotal:          a.swell.Total(),
		InterruptionTotal:   a.interruption.total(),
		InterruptionSeconds: a.interruption.seconds(end.Sub(a.epoch).Seconds()),
		ClippedTotal:        a.clipped,
		SampleRate:          float64(len(a.raw)) / end.Sub(a.winStart).Seconds(),
		Overruns:            a.overruns,
		// I2S のサンプル時刻はサンプル番号から決めた値で、NTP の補正や発振器の偏差で壁時計から
		// ずれていく。停止検知（time() - last_sample）に使う値なので、ここだけは壁時計にする。
		LastSample: a.now(),
	}

	if !present || rmsUnits <= 0 {
		return snap
	}

	snap.CrestFactor = dsp.MaxAbs(s) / rmsUnits
	snap.FrequencyHz = dsp.ZeroCrossFrequency(s, a.tsec, dsp.ZeroCrossHysteresis*rmsUnits*math.Sqrt2)
	snap.FreqDeviation = frequencyDeviation(snap.FrequencyHz)

	if snap.FrequencyHz >= minLineHz && snap.FrequencyHz <= maxLineHz {
		a.cycle.SetPeriod(1 / snap.FrequencyHz)
	}

	return snap
}

// judge は時刻 t[s]（epoch から）に閉じた 1 周期 RMS の電圧で、サグ・スウェル・停電のエッジを判定する。
func (a *Analyzer) judge(volts, t float64) {
	a.sag.Update(volts)
	a.swell.Update(volts)
	a.interruption.update(volts, t)
}

// frequencyDeviation は検出周波数の公称値からの偏差を返す。西日本=60Hz を既定とし、
// 検出値が 50Hz 帯（東日本）なら自動で 50Hz 基準に切り替える。freq<=0 のときは 0。
func frequencyDeviation(freq float64) float64 {
	if freq <= 0 {
		return 0
	}

	nominalF := 60.0
	if freq < freq5060SplitHz {
		nominalF = 50.0
	}

	return freq - nominalF
}
