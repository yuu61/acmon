package acmon

import (
	"sync/atomic"
	"time"
)

// 5V 監視の定数。
const (
	supplyWindowSamples = supplyRateHz // 平均を出す窓（約 1 秒）
	supplyHystVolts     = 0.05         // 低電圧から復帰とみなすヒステリシス[V]
)

// SupplySnapshot は Pi の 5V 監視の最新値。
type SupplySnapshot struct {
	Volts             float64 // 直近の窓（約 1 秒）の平均[V]
	UndervoltageTotal uint64  // しきい値を下回った回数（ヒステリシス付きのエッジ）
	LastSample        float64 // unix 秒
	Valid             bool
}

// SupplyMonitor は MCP3208 の 1 チャンネル（HAT では CH7 = LDO 入力の 1/2 分圧）から
// Pi の 5V を求め、窓ごとの平均と低電圧のイベント数を出す。HAT の PCM1808 は 5V が約 4.7V を
// 下回ると LDO が効かず振幅が 5V に比例して変わるので、その区間を見分けるのに使う。
// 呼び出すのは AdcSampler の 1 ゴルーチンだけ。
type SupplyMonitor struct {
	out           *atomic.Pointer[SupplySnapshot]
	voltsPerCount float64
	minVolts      float64
	sum           float64
	n             int
	events        uint64
	low           bool
}

// NewSupplyMonitor は -adc-vref・-supply-divider・-supply-min-volts から 5V 監視を生成する。
func NewSupplyMonitor(cfg *Config, out *atomic.Pointer[SupplySnapshot]) *SupplyMonitor {
	return &SupplyMonitor{
		out:           out,
		voltsPerCount: cfg.ADCVref / mcp3208FullScale * cfg.SupplyDivider,
		minVolts:      cfg.SupplyMinVolts,
	}
}

// add は ADC の値 1 個を電圧に直して低電圧を判定し、窓が埋まったら平均を出す。
func (m *SupplyMonitor) add(counts int, ts time.Time) {
	v := float64(counts) * m.voltsPerCount

	if !m.low && v < m.minVolts {
		m.low = true
		m.events++
	} else if m.low && v > m.minVolts+supplyHystVolts {
		m.low = false
	}

	m.sum += v
	m.n++

	if m.n < supplyWindowSamples {
		return
	}

	m.out.Store(&SupplySnapshot{
		Volts:             m.sum / float64(m.n),
		UndervoltageTotal: m.events,
		LastSample:        float64(ts.UnixNano()) / 1e9,
		Valid:             true,
	})
	m.sum = 0
	m.n = 0
}
