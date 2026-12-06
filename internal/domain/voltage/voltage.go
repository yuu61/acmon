// Package voltage は ZMPT 系統（ZMPT101B で降圧した系統電圧の波形）の解析を受け持つ。
// サンプルを窓に貯め、窓ごとに RMS・周波数・クレストファクタを算出し、サグ・スウェルを数える。
// 入力元（MCP3208 を SPI で読むか、PCM1808 の R ch を I2S で読むか）にはよらない。
package voltage

import (
	"time"

	"acmon/internal/domain/dsp"
	"acmon/internal/domain/threshold"
)

// 解析の定数。
const (
	minWindowSamples = 16   // 解析窓の最小サンプル数
	freq5060SplitHz  = 55.0 // これ未満なら 50Hz 系とみなす公称周波数の境界
)

// Thresholds はサグ・スウェルの判定しきい値[V]。
type Thresholds struct {
	Sag        float64 // これを下回るとサグ
	Swell      float64 // これを上回るとスウェル
	Hysteresis float64 // 復帰に要する戻り幅
}

// Settings は電圧解析の設定。
type Settings struct {
	SampleRate  float64       // 入力元のサンプルレート[SPS]
	Window      time.Duration // 解析窓
	Calibration float64       // RMS 1 単位あたりの系統電圧[V]。0 以下は未校正（電圧 0、サグ・スウェル判定なし）
	Thresholds  Thresholds
}

// Snapshot は直近の窓の解析結果と、それまでの累積カウンタ。
type Snapshot struct {
	VoltageRMS    float64
	CrestFactor   float64
	FrequencyHz   float64
	FreqDeviation float64
	SagTotal      uint64
	SwellTotal    uint64
	SampleRate    float64 // 実測達成レート
	Overruns      uint64
	LastSample    time.Time // 窓の解析を終えた時刻（壁時計）
}

// Analyzer は ZMPT 系統のサンプルを窓に貯め、窓が埋まるたびに解析結果を返す。
// 呼び出すのは入力元の 1 ゴルーチンだけ。
type Analyzer struct {
	// 設定から決まる値。
	cal    float64
	winLen int
	now    func() time.Time // Snapshot.LastSample に使う壁時計

	// 貯めている窓。
	winStart time.Time
	raw      []float64
	tsec     []float64 // 各サンプルの winStart からの秒

	// 累積の判定とカウンタ。
	sag      threshold.Detector
	swell    threshold.Detector
	overruns uint64
}

// NewAnalyzer は s のサンプルレートと解析窓・校正係数で解析器を生成する。
// now は Snapshot.LastSample に入れる壁時計（通常は time.Now）。
func NewAnalyzer(s Settings, now func() time.Time) *Analyzer {
	winLen := max(int(s.SampleRate*s.Window.Seconds()), minWindowSamples)

	return &Analyzer{
		cal:    s.Calibration,
		winLen: winLen,
		now:    now,
		raw:    make([]float64, 0, winLen),
		tsec:   make([]float64, 0, winLen),
		sag:    threshold.Below(s.Thresholds.Sag, s.Thresholds.Hysteresis),
		swell:  threshold.Above(s.Thresholds.Swell, s.Thresholds.Hysteresis),
	}
}

// WindowSamples は解析窓のサンプル数を返す。
func (a *Analyzer) WindowSamples() int {
	return a.winLen
}

// Reset は貯めかけの窓を捨て、次の窓の起点時刻を start にする。
// start は次に Add するサンプルの 1 周期前（実測レートを正しく出すため）。
func (a *Analyzer) Reset(start time.Time) {
	a.raw = a.raw[:0]
	a.tsec = a.tsec[:0]
	a.winStart = start
}

// CountOverrun は取りこぼし（SPI の遅延・失敗、arecord の再起動）を 1 回計上する。
func (a *Analyzer) CountOverrun() {
	a.overruns++
}

// Add はサンプル 1 個（値と取得時刻）を窓に加える。窓が埋まったら解析して次の窓を始め、
// その結果と true を返す。
func (a *Analyzer) Add(v float64, ts time.Time) (Snapshot, bool) {
	a.raw = append(a.raw, v)
	a.tsec = append(a.tsec, ts.Sub(a.winStart).Seconds())

	if len(a.raw) < a.winLen {
		return Snapshot{}, false
	}

	snap := a.analyze(ts)
	a.Reset(ts)

	return snap, true
}

// analyze は埋まった窓を解析する。end は窓の最後のサンプルの時刻。
func (a *Analyzer) analyze(end time.Time) Snapshot {
	s := dsp.RemoveDC(a.raw)
	rmsUnits := dsp.RMS(s)
	peakUnits := dsp.MaxAbs(s)

	volts := rmsUnits * a.cal

	crest := 0.0
	if rmsUnits > 0 {
		crest = peakUnits / rmsUnits
	}

	freq := dsp.ZeroCrossFrequency(s, a.tsec)

	if a.cal > 0 {
		a.judge(volts)
	}

	return Snapshot{
		VoltageRMS:    volts,
		CrestFactor:   crest,
		FrequencyHz:   freq,
		FreqDeviation: frequencyDeviation(freq),
		SagTotal:      a.sag.Total(),
		SwellTotal:    a.swell.Total(),
		SampleRate:    float64(len(a.raw)) / end.Sub(a.winStart).Seconds(),
		Overruns:      a.overruns,
		// I2S のサンプル時刻はサンプル番号から決めた値で、NTP の補正や発振器の偏差で壁時計から
		// ずれていく。停止検知（time() - last_sample）に使う値なので、ここだけは壁時計にする。
		LastSample: a.now(),
	}
}

// judge は窓の電圧でサグ・スウェルのエッジを判定する。
func (a *Analyzer) judge(volts float64) {
	a.sag.Update(volts)
	a.swell.Update(volts)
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
