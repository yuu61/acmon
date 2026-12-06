package spectrum

import (
	"math"

	"acmon/internal/domain/dsp"
)

// 出力する高調波の次数（電圧高調波は奇数が主役）。
var harmonicOrders = []int{3, 5, 7, 9, 11, 13, 15}

// 高調波・ノイズ床の解析の定数。
const (
	fundLowHz     = 45.0 // 基本波探索帯の下限[Hz]（50Hz/60Hz 両系統を覆う）
	fundHighHz    = 65.0 // 基本波探索帯の上限[Hz]
	noiseLowCutHz = 10.0 // ノイズ床推定で除外する低域カットオフ[Hz]
	dbfsRefScale  = 20.0 // 振幅→dBFS 変換係数 (20*log10)
)

// findFundamentalBin は基本波探索帯（fundLowHz..fundHighHz）で最大振幅の bin を返す。
func findFundamentalBin(amp []float64, binHz float64) int {
	loB := dsp.NearestBin(fundLowHz, binHz)
	hiB := dsp.NearestBin(fundHighHz, binHz)

	if loB < 1 {
		loB = 1
	}

	if hiB >= len(amp) {
		hiB = len(amp) - 1
	}

	fundBin := loB
	for k := loB; k <= hiB; k++ {
		if amp[k] > amp[fundBin] {
			fundBin = k
		}
	}

	return fundBin
}

// harmonicRatios は各次高調波の基本波に対する振幅比を返す。
func harmonicRatios(amp []float64, f0, binHz, fundAmp float64) map[int]float64 {
	harm := make(map[int]float64, len(harmonicOrders))
	for _, ord := range harmonicOrders {
		b := dsp.NearestBin(f0*float64(ord), binHz)
		if b >= len(amp) {
			harm[ord] = 0

			continue
		}

		if fundAmp > 0 {
			harm[ord] = dsp.ClusterAmplitude(amp, b) / fundAmp
		}
	}

	return harm
}

// computeTHD は 2..最大次（Nyquist 以下）の高調波パワー総和の平方根を基本波で割った THD-V を返す。
func computeTHD(amp []float64, f0, binHz, fundAmp float64) float64 {
	maxOrder := harmonicOrders[len(harmonicOrders)-1]

	var hsq float64

	for ord := 2; ord <= maxOrder; ord++ {
		b := dsp.NearestBin(f0*float64(ord), binHz)
		if b >= len(amp) {
			break
		}

		a := dsp.ClusterAmplitude(amp, b)
		hsq += a * a
	}

	if fundAmp <= 0 {
		return 0
	}

	return math.Sqrt(hsq) / fundAmp
}

// buildHarmonicMask は基本波・各高調波クラスタを真にしたマスクを返す（ノイズ床推定で除外する）。
func buildHarmonicMask(amp []float64, fundBin int, f0, binHz float64) []bool {
	maxOrder := harmonicOrders[len(harmonicOrders)-1]
	mask := make([]bool, len(amp))
	markCluster(mask, fundBin, 2)

	for ord := 2; ord <= maxOrder; ord++ {
		markCluster(mask, dsp.NearestBin(f0*float64(ord), binHz), 2)
	}

	return mask
}

func markCluster(mask []bool, center, span int) {
	for k := center - span; k <= center+span; k++ {
		if k >= 0 && k < len(mask) {
			mask[k] = true
		}
	}
}

// noiseFloorDBFS はマスク外 bin（DC 近傍と数 Hz 以下も除外）の中央値を dBFS で返す。
func noiseFloorDBFS(amp []float64, mask []bool, binHz float64) float64 {
	lowCut := int(math.Ceil(noiseLowCutHz / binHz)) // 低域は除外

	vals := make([]float64, 0, len(amp))
	for k := lowCut; k < len(amp); k++ {
		if !mask[k] {
			vals = append(vals, amp[k])
		}
	}

	if len(vals) == 0 {
		return -120
	}

	m := dsp.Median(vals)
	if m <= 0 {
		return -120
	}

	return dbfsRefScale * math.Log10(m)
}
