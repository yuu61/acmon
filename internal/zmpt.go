package acmon

import (
	"sync/atomic"
	"time"
)

// ZMPT 系統の解析の定数。
const (
	minWindowSamples = 16   // 解析窓の最小サンプル数
	freq5060SplitHz  = 55.0 // これ未満なら 50Hz 系とみなす公称周波数の境界
)

// ZmptAnalyzer は ZMPT 系統のサンプルを窓に貯め、窓ごとに
// RMS / 周波数 / クレストファクタ / サグ・スウェルを算出してスナップショットを差し替える。
// 入力元（MCP3208 を SPI で読む AdcSampler、または PCM1808 の R ch を読む SoundcardSampler）
// によらず共通。呼び出すのは入力元の 1 ゴルーチンだけ。
type ZmptAnalyzer struct {
	cfg      *Config
	out      *atomic.Pointer[ZmptSnapshot]
	winStart time.Time
	raw      []float64
	tsec     []float64
	cal      float64
	winLen   int

	// 累積カウンタ（このゴルーチンのみが書く）
	sagTotal   uint64
	swellTotal uint64
	overruns   uint64

	inSag   bool
	inSwell bool
}

// NewZmptAnalyzer は選択中の入力元（cfg.ZmptSource）のサンプルレートと校正係数で解析器を生成する。
func NewZmptAnalyzer(cfg *Config, out *atomic.Pointer[ZmptSnapshot]) *ZmptAnalyzer {
	winLen := max(int(float64(cfg.zmptRate())*cfg.ZmptWindow.Seconds()), minWindowSamples)

	return &ZmptAnalyzer{
		cfg:    cfg,
		out:    out,
		cal:    cfg.ZmptCal(),
		winLen: winLen,
		raw:    make([]float64, 0, winLen),
		tsec:   make([]float64, 0, winLen),
	}
}

// reset は貯めかけの窓を捨て、次の窓の起点時刻を start にする。
// start は次に add するサンプルの 1 周期前（実測レートを正しく出すため）。
func (z *ZmptAnalyzer) reset(start time.Time) {
	z.raw = z.raw[:0]
	z.tsec = z.tsec[:0]
	z.winStart = start
}

// countOverrun は取りこぼし（SPI の遅延・失敗、arecord の再起動）を 1 回計上する。
func (z *ZmptAnalyzer) countOverrun() {
	z.overruns++
}

// add はサンプル 1 個（値と取得時刻）を窓に加え、窓が埋まったら解析して次の窓を始める。
func (z *ZmptAnalyzer) add(v float64, ts time.Time) {
	z.raw = append(z.raw, v)
	z.tsec = append(z.tsec, ts.Sub(z.winStart).Seconds())

	if len(z.raw) >= z.winLen {
		z.process(ts)
		z.reset(ts)
	}
}

func (z *ZmptAnalyzer) process(now time.Time) {
	s := removeDC(z.raw)
	rmsUnits := rmsValue(s)
	peakUnits := maxAbs(s)

	voltage := rmsUnits * z.cal

	crest := 0.0
	if rmsUnits > 0 {
		crest = peakUnits / rmsUnits
	}

	freq := zeroCrossFreq(s, z.tsec)
	dev := freqDeviation(freq)

	if z.cal > 0 {
		z.updateSagSwell(voltage)
	}

	achieved := float64(len(z.raw)) / now.Sub(z.winStart).Seconds()

	snap := &ZmptSnapshot{
		VoltageRMS:    voltage,
		CrestFactor:   crest,
		FrequencyHz:   freq,
		FreqDeviation: dev,
		SagTotal:      z.sagTotal,
		SwellTotal:    z.swellTotal,
		SampleRate:    achieved,
		Overruns:      z.overruns,
		// I2S のサンプル時刻はサンプル番号から決めた値で、NTP の補正や発振器の偏差で壁時計から
		// ずれていく。停止検知（time() - last_sample）に使う値なので、ここだけは壁時計にする。
		LastSample: float64(time.Now().UnixNano()) / 1e9,
		Valid:      true,
	}
	z.out.Store(snap)
}

// freqDeviation は検出周波数の公称値からの偏差を返す。西日本=60Hz を既定とし、
// 検出値が 50Hz 帯（東日本）なら自動で 50Hz 基準に切り替える。freq<=0 のときは 0。
func freqDeviation(freq float64) float64 {
	if freq <= 0 {
		return 0
	}

	nominalF := 60.0
	if freq < freq5060SplitHz {
		nominalF = 50.0
	}

	return freq - nominalF
}

// updateSagSwell は電圧しきい値とヒステリシスでサグ/スウェルのエッジを検出し計数する。
func (z *ZmptAnalyzer) updateSagSwell(voltage float64) {
	hyst := z.cfg.EventHystV

	if !z.inSag && voltage < z.cfg.SagVolts {
		z.inSag = true
		z.sagTotal++
	} else if z.inSag && voltage > z.cfg.SagVolts+hyst {
		z.inSag = false
	}

	if !z.inSwell && voltage > z.cfg.SwellVolts {
		z.inSwell = true
		z.swellTotal++
	} else if z.inSwell && voltage < z.cfg.SwellVolts-hyst {
		z.inSwell = false
	}
}
