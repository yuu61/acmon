// Package supply は Pi の 5V 監視を受け持つ。ADC の値を 5V に換算し、約 1 秒の窓ごとの平均と
// 低電圧のイベント数を出す。HAT の PCM1808 は 5V が約 4.58V（部品ばらつきの最悪で 4.63V）を下回ると
// LDO が効かず振幅が 5V に比例して変わるので、その区間を見分けるのに使う。
package supply

import (
	"time"

	"acmon/internal/domain/dsp"
	"acmon/internal/domain/threshold"
)

// HysteresisVolts は低電圧から復帰とみなすヒステリシス[V]。
const HysteresisVolts = 0.05

// Settings は 5V 監視の設定。
type Settings struct {
	VoltsPerCount float64 // ADC の 1 カウントあたりの 5V[V]（VREF / フルスケール × 分圧比）
	MinVolts      float64 // 低電圧のしきい値[V]
	Window        int     // 平均を出す窓のサンプル数
}

// Snapshot は 5V 監視の最新値。
type Snapshot struct {
	Volts             float64   // 直近の窓の平均[V]
	UndervoltageTotal uint64    // しきい値を下回った回数（ヒステリシス付きのエッジ）
	LastSample        time.Time // 窓の最後のサンプルの時刻
}

// Monitor は ADC の値から 5V を求め、窓ごとの平均と低電圧のイベント数を出す。
// 呼び出すのは ADC を読む 1 ゴルーチンだけ。
type Monitor struct {
	voltsPerCount float64
	mean          dsp.WindowMean
	under         threshold.Detector
}

// NewMonitor は s の換算係数・しきい値・窓で 5V 監視を生成する。
func NewMonitor(s Settings) *Monitor {
	return &Monitor{
		voltsPerCount: s.VoltsPerCount,
		mean:          dsp.NewWindowMean(s.Window),
		under:         threshold.Below(s.MinVolts, HysteresisVolts),
	}
}

// Add は ADC の値 1 個を電圧に直して低電圧を判定する。窓が埋まったら平均を出して次の窓を始め、
// その結果と true を返す。
func (m *Monitor) Add(counts int, ts time.Time) (Snapshot, bool) {
	v := float64(counts) * m.voltsPerCount

	m.under.Update(v)

	mean, ok := m.mean.Add(v)
	if !ok {
		return Snapshot{}, false
	}

	return Snapshot{Volts: mean, UndervoltageTotal: m.under.Total(), LastSample: ts}, true
}
