package dsp

// WindowMean は決まった個数ずつのサンプルの平均を出す（5V・VMID の約 1 秒平均）。NewWindowMean で作る。
type WindowMean struct {
	size int     // 窓のサンプル数
	sum  float64 // 今の窓の合計
	n    int     // 今の窓のサンプル数
}

// NewWindowMean は size 個ずつ平均を出す WindowMean を返す（size が 1 未満なら 1 個ずつ）。
func NewWindowMean(size int) WindowMean {
	return WindowMean{size: max(size, 1)}
}

// Add は v を加え、size 個たまったらその平均と true を返して次の窓を始める。
func (w *WindowMean) Add(v float64) (float64, bool) {
	w.sum += v
	w.n++

	if w.n < w.size {
		return 0, false
	}

	mean := w.sum / float64(w.n)
	w.sum, w.n = 0, 0

	return mean, true
}
