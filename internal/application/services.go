package application

import (
	"time"

	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/voltage"
)

// VoltageService は ZMPT 系統の電圧解析を受け持つ。入力元（ADCSampler か SoundcardSampler の一方）から
// サンプルを受け取って解析器に流し、窓ごとの結果を公開する。
type VoltageService struct {
	analyzer *voltage.Analyzer
	out      Publisher[voltage.Snapshot]
}

// NewVoltageService は解析器 analyzer の結果を out に公開する VoltageService を返す。
func NewVoltageService(analyzer *voltage.Analyzer, out Publisher[voltage.Snapshot]) *VoltageService {
	return &VoltageService{analyzer: analyzer, out: out}
}

// add はサンプル 1 個を解析器に流し、窓が埋まったら結果を公開する。
func (s *VoltageService) add(v float64, ts time.Time) {
	if snap, ok := s.analyzer.Add(v, ts); ok {
		s.out.Publish(snap)
	}
}

// restart は貯めかけの窓を捨て、次の窓の起点時刻を start にする。
func (s *VoltageService) restart(start time.Time) {
	s.analyzer.Reset(start)
}

// countOverrun は取りこぼしを 1 回計上する。
func (s *VoltageService) countOverrun() {
	s.analyzer.CountOverrun()
}

// ChannelMonitor は ADC の 1 チャンネルの値を 1 個ずつ受け取り、窓が埋まったらその結果と true を返す監視
// （domain の supply.Monitor と vmid.Monitor）。
type ChannelMonitor[S any] interface {
	Add(counts int, ts time.Time) (S, bool)
}

// ChannelService は ADC の 1 チャンネルの監視（Pi の 5V・VMID）を受け持つ。ADC の値を受け取って監視に流し、
// 窓ごとの結果を公開する。
type ChannelService[S any] struct {
	monitor ChannelMonitor[S]
	out     Publisher[S]
}

// NewChannelService は監視 monitor の結果を out に公開する ChannelService を返す。
func NewChannelService[S any](monitor ChannelMonitor[S], out Publisher[S]) *ChannelService[S] {
	return &ChannelService[S]{monitor: monitor, out: out}
}

// add は ADC の値 1 個を監視に流し、窓が埋まったら結果を公開する。
func (s *ChannelService[S]) add(counts int, ts time.Time) {
	if snap, ok := s.monitor.Add(counts, ts); ok {
		s.out.Publish(snap)
	}
}

// SpectrumService はサウンドカード系統のスペクトル解析を受け持つ。ブロックごとに解析して結果を公開する。
type SpectrumService struct {
	analyzer *spectrum.Analyzer
	out      Publisher[spectrum.Snapshot]
}

// NewSpectrumService は解析器 analyzer の結果を out に公開する SpectrumService を返す。
func NewSpectrumService(analyzer *spectrum.Analyzer, out Publisher[spectrum.Snapshot]) *SpectrumService {
	return &SpectrumService{analyzer: analyzer, out: out}
}

// analyze は 1 ブロックを解析して結果を公開する。
func (s *SpectrumService) analyze(block []float64) {
	s.out.Publish(s.analyzer.Analyze(block))
}

// countOverrun は取りこぼしを 1 回計上する。
func (s *SpectrumService) countOverrun() {
	s.analyzer.CountOverrun()
}
