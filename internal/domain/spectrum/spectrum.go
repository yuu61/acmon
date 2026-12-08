// Package spectrum はサウンドカード系統（9V の絶縁トランス経由の電圧波形を PCM で取り込んだもの）の
// スペクトル解析を受け持つ。FFT 1 ブロックごとに THD-V・各次高調波・ノイズ床・簡易フリッカ・過渡を算出する。
// 同じ解析を ZMPT 系統の波形（PCM1808 の R ch）にもかけられる。
package spectrum

import (
	"math"
	"time"

	"acmon/internal/domain/dsp"
)

// Settings はスペクトル解析の設定。
type Settings struct {
	SampleRate    int           // サンプルレート[Hz]
	BlockSize     int           // FFT サイズ（1 ブロックのサンプル数）
	TransientK    float64       // 過渡とみなすしきい値（期待ピークの倍率）
	FlickerWindow time.Duration // フリッカ（Pst）の評価窓
	FlickerGain   float64       // 簡易フリッカ指標に掛ける係数
	Input         dsp.Range     // 入力の値域（PCM は -1〜1）。振り切れと信号の有無の判定に使う
	MinSignal     float64       // 信号ありとみなす最小の振幅（フルスケール振幅に対する比）
}

// Snapshot は直近のブロックの解析結果と、それまでの累積カウンタ。
// SignalPresent が false（停電など）のブロックでは、Harmonics は nil、THD と FlickerPst は 0 で、過渡も数えない。
type Snapshot struct {
	Harmonics      map[int]float64 // 次数 → 基本波に対する振幅比
	THD            float64
	NoiseFloorDBFS float64
	FlickerPst     float64
	SignalPresent  bool    // ブロックの振幅が Settings.MinSignal 以上
	Amplitude      float64 // ブロックの振幅（RMS × √2）のフルスケール振幅に対する比（SignalPresent の判定に使う値）
	TransientTotal uint64
	ClippedTotal   uint64 // 値域の端（振り切れ）に入ったサンプルの累計
	SampleRate     float64
	Overruns       uint64
	LastSample     time.Time // ブロックの解析を終えた時刻（壁時計）
}

// Analyzer は FFT 1 ブロックごとにスペクトル解析を行う。過渡の回数とフリッカの履歴をブロック間で持ち越す。
// 呼び出すのは入力元の 1 ゴルーチンだけ。
type Analyzer struct {
	rate       float64
	now        func() time.Time // Snapshot.LastSample に使う壁時計
	input      dsp.Range
	minSignal  float64
	spec       *dsp.Spectrometer
	transients transientDetector
	flicker    flickerMeter
	tsec       []float64 // ブロック内の各サンプルの秒（ゼロクロスの周波数に使う）
	samples    int64     // これまでに解析したサンプル数（フリッカの半周期 RMS に渡す時刻）
	clipped    uint64
	overruns   uint64
}

// NewAnalyzer は s のサンプルレート・FFT サイズ・しきい値で解析器を生成する。
// now は Snapshot.LastSample に入れる壁時計（通常は time.Now）。
func NewAnalyzer(s Settings, now func() time.Time) *Analyzer {
	return &Analyzer{
		rate:       float64(s.SampleRate),
		now:        now,
		input:      s.Input,
		minSignal:  s.MinSignal,
		spec:       dsp.NewSpectrometer(s.BlockSize),
		transients: newTransientDetector(s.SampleRate, s.TransientK),
		flicker:    newFlickerMeter(s.FlickerWindow, s.FlickerGain),
	}
}

// CountOverrun は取りこぼし（arecord の再起動）を 1 回計上する。サンプルの並びが途切れたので、
// フリッカの半周期 RMS は区切り直す。
func (a *Analyzer) CountOverrun() {
	a.overruns++
	a.flicker.restart()
}

// Analyze は 1 ブロック（長さは Settings.BlockSize、値は [-1,1) に正規化済み）を解析して結果を返す。
// 信号が無いブロックでは、ノイズ床と累積カウンタだけを出し、フリッカの履歴を捨てる（復帰後の値に停電を混ぜない）。
func (a *Analyzer) Analyze(block []float64) Snapshot {
	binHz := a.rate / float64(len(block))
	start := float64(a.samples) / a.rate
	a.samples += int64(len(block))
	a.clipped += a.input.CountNearLimit(block)

	s := dsp.RemoveDC(block)
	rms := dsp.RMS(s)

	amp := a.spec.Amplitudes(block)
	fundBin := findFundamentalBin(amp, binHz)
	f0 := float64(fundBin) * binHz

	snap := Snapshot{
		NoiseFloorDBFS: noiseFloorDBFS(amp, buildHarmonicMask(amp, fundBin, f0, binHz), binHz),
		SignalPresent:  a.input.HasSignal(rms, a.minSignal),
		Amplitude:      a.input.Amplitude(rms),
		SampleRate:     a.rate,
		Overruns:       a.overruns,
		LastSample:     a.now(),
	}

	if snap.SignalPresent {
		a.transients.count(s, rms)

		fundAmp := dsp.ClusterAmplitude(amp, fundBin)
		snap.Harmonics = harmonicRatios(amp, f0, binHz, fundAmp)
		snap.THD = computeTHD(amp, f0, binHz, fundAmp)
		snap.FlickerPst = a.flicker.update(s, start, a.rate, a.lineFrequency(s, rms))
	} else {
		a.flicker.reset()
	}

	snap.TransientTotal = a.transients.total
	snap.ClippedTotal = a.clipped

	return snap
}

// lineFrequency はブロック（DC 除去済み、RMS は rms）のゼロクロスから系統周波数[Hz]を求める。
// FFT の bin（5 Hz 刻み）より細かく、フリッカの半周期 RMS の周期を系統に合わせるのに使う。
func (a *Analyzer) lineFrequency(s []float64, rms float64) float64 {
	if len(a.tsec) != len(s) {
		a.tsec = make([]float64, len(s))
		for i := range a.tsec {
			a.tsec[i] = float64(i) / a.rate
		}
	}

	return dsp.ZeroCrossFrequency(s, a.tsec, dsp.ZeroCrossHysteresis*rms*math.Sqrt2)
}
