// Package vmid は ZMPT 系統の前段のバイアス VMID の監視を受け持つ。HAT では VMID は VREF（REF2030 の 3.0 V）を
// 10 kΩ / 10 kΩ で分けた 1.5 V で、ZMPT の信号はこれを中心に振れる。U3B（MCP6002 のもう半分）のボルテージフォロワを
// 通して MCP3208 の CH1 に入っている。ADC の値を電圧に直し、約 1 秒の窓ごとの平均を出す。
//
// MCP3208 は VREF を基準に測るので、VREF の分圧である VMID の読みは VREF の誤差によらない。見えるのは分圧の比の
// ずれ、U3B のオフセット、部品の故障（分圧やバッファが切れると 0 V や VREF に張り付く）である。
package vmid

import (
	"time"

	"acmon/internal/domain/dsp"
)

// Settings は VMID の監視の設定。
type Settings struct {
	VoltsPerCount float64 // ADC の 1 カウントあたりの電圧[V]（VREF / フルスケール）
	Window        int     // 平均を出す窓のサンプル数
}

// Snapshot は VMID の監視の最新値。
type Snapshot struct {
	Volts      float64   // 直近の窓の平均[V]
	LastSample time.Time // 窓の最後のサンプルの時刻
}

// Monitor は ADC の値から VMID を求め、窓ごとの平均を出す。呼び出すのは ADC を読む 1 ゴルーチンだけ。
type Monitor struct {
	voltsPerCount float64
	mean          dsp.WindowMean
}

// NewMonitor は s の換算係数と窓で VMID の監視を生成する。
func NewMonitor(s Settings) *Monitor {
	return &Monitor{voltsPerCount: s.VoltsPerCount, mean: dsp.NewWindowMean(s.Window)}
}

// Add は ADC の値 1 個を電圧に直して窓に加える。窓が埋まったら平均を出して次の窓を始め、その結果と true を返す。
func (m *Monitor) Add(counts int, ts time.Time) (Snapshot, bool) {
	mean, ok := m.mean.Add(float64(counts) * m.voltsPerCount)
	if !ok {
		return Snapshot{}, false
	}

	return Snapshot{Volts: mean, LastSample: ts}, true
}
