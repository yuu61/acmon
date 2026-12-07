// Package spectrum はサウンドカード系統（9V の絶縁トランス経由の電圧波形を PCM で取り込んだもの）の
// スペクトル解析を受け持つ。FFT 1 ブロックごとに THD-V・各次高調波・ノイズ床・簡易フリッカ・過渡を算出する。
package spectrum

import (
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
}

// Snapshot は直近のブロックの解析結果と、それまでの累積カウンタ。
type Snapshot struct {
	Harmonics      map[int]float64 // 次数 → 基本波に対する振幅比
	THD            float64
	NoiseFloorDBFS float64
	FlickerPst     float64
	TransientTotal uint64
	SampleRate     float64
	Overruns       uint64
	LastSample     time.Time // ブロックの解析を終えた時刻（壁時計）
}

// Analyzer は FFT 1 ブロックごとにスペクトル解析を行う。過渡の回数とフリッカの履歴をブロック間で持ち越す。
// 呼び出すのは入力元の 1 ゴルーチンだけ。
type Analyzer struct {
	rate       float64
	now        func() time.Time // Snapshot.LastSample に使う壁時計
	spec       *dsp.Spectrometer
	transients transientDetector
	flicker    flickerMeter
	overruns   uint64
}

// NewAnalyzer は s のサンプルレート・FFT サイズ・しきい値で解析器を生成する。
// now は Snapshot.LastSample に入れる壁時計（通常は time.Now）。
func NewAnalyzer(s Settings, now func() time.Time) *Analyzer {
	blockDur := float64(s.BlockSize) / float64(s.SampleRate)

	return &Analyzer{
		rate:       float64(s.SampleRate),
		now:        now,
		spec:       dsp.NewSpectrometer(s.BlockSize),
		transients: newTransientDetector(s.SampleRate, s.TransientK),
		flicker:    newFlickerMeter(max(int(s.FlickerWindow.Seconds()/blockDur), minHistBlocks), s.FlickerGain),
	}
}

// CountOverrun は取りこぼし（arecord の再起動）を 1 回計上する。
func (a *Analyzer) CountOverrun() {
	a.overruns++
}

// Analyze は 1 ブロック（長さは Settings.BlockSize、値は [-1,1) に正規化済み）を解析して結果を返す。
func (a *Analyzer) Analyze(block []float64) Snapshot {
	binHz := a.rate / float64(len(block))

	a.transients.count(block, dsp.Mean(block))

	amp := a.spec.Amplitudes(block)
	fundBin := findFundamentalBin(amp, binHz)
	f0 := float64(fundBin) * binHz
	fundAmp := dsp.ClusterAmplitude(amp, fundBin)

	return Snapshot{
		Harmonics:      harmonicRatios(amp, f0, binHz, fundAmp),
		THD:            computeTHD(amp, f0, binHz, fundAmp),
		NoiseFloorDBFS: noiseFloorDBFS(amp, buildHarmonicMask(amp, fundBin, f0, binHz), binHz),
		FlickerPst:     a.flicker.update(fundAmp),
		TransientTotal: a.transients.total,
		SampleRate:     a.rate,
		Overruns:       a.overruns,
		LastSample:     a.now(),
	}
}
