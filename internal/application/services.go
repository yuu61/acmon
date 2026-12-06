package application

import (
	"time"

	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/supply"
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

// SupplyService は Pi の 5V 監視を受け持つ。ADC の値を受け取って監視に流し、窓ごとの結果を公開する。
type SupplyService struct {
	monitor *supply.Monitor
	out     Publisher[supply.Snapshot]
}

// NewSupplyService は 5V 監視 monitor の結果を out に公開する SupplyService を返す。
func NewSupplyService(monitor *supply.Monitor, out Publisher[supply.Snapshot]) *SupplyService {
	return &SupplyService{monitor: monitor, out: out}
}

// add は ADC の値 1 個を監視に流し、窓が埋まったら結果を公開する。
func (s *SupplyService) add(counts int, ts time.Time) {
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
