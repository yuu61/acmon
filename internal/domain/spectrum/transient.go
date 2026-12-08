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

// count は 1 ブロック分の過渡を数える。s は DC 除去済みのブロック、rms はその RMS。
// しきい値はブロックの RMS から決めるので、信号の無いブロック（雑音だけ）を渡すと雑音を数えてしまう。
// 呼び出し側で信号の有無を確かめてから渡す。
func (d *transientDetector) count(s []float64, rms float64) {
	thr := rms * math.Sqrt2 * d.k
	if thr <= 0 {
		return
	}

	cool := 0
	for _, v := range s {
		if cool > 0 {
			cool--

			continue
		}

		if math.Abs(v) > thr {
			d.total++
			cool = d.refractory
		}
	}
}
