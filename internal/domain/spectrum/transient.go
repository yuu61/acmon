package spectrum

import "math"

// transientDetector は期待ピークの k 倍を超えるサンプルを過渡として数える。
// refractory サンプル（1ms）の不感時間で連続検出を抑制する。
type transientDetector struct {
	k          float64
	refractory int
	total      uint64
}

func newTransientDetector(sampleRate int, k float64) transientDetector {
	return transientDetector{k: k, refractory: sampleRate / 1000} // 1ms 不感
}

// count は 1 ブロック分の過渡を数える。dc はブロックの平均。
func (d *transientDetector) count(buf []float64, dc float64) {
	var sq float64

	for _, v := range buf {
		x := v - dc
		sq += x * x
	}

	rmsT := math.Sqrt(sq / float64(len(buf)))
	expPeak := rmsT * math.Sqrt2
	thr := expPeak * d.k

	cool := 0
	for _, v := range buf {
		if cool > 0 {
			cool--

			continue
		}

		if math.Abs(v-dc) > thr && thr > 0 {
			d.total++
			cool = d.refractory
		}
	}
}
