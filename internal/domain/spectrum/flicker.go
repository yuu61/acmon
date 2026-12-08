package spectrum

import (
	"math"
	"time"

	"acmon/internal/domain/dsp"
)

// フリッカの解析の定数。
const (
	minHist    = 8 // フリッカ評価に残す 1 周期 RMS の最小個数
	minPstHist = 4 // pseudoPst を出すのに要る最小個数
)

// flickerMeter は半周期ごとの 1 周期 RMS（IEC 61000-4-30 の Urms(1/2) に倣う）の履歴から簡易フリッカ指標を出す。
// 系統の周期で RMS を取るので、IEC 61000-4-15 で感度が最も高い 8.8 Hz の変動も 96〜97% の大きさで拾う
// （FFT のブロックごとの振幅では毎秒 5 回しか値が無く、8.8 Hz は半分以下に見えていた）。
type flickerMeter struct {
	cycle  dsp.CycleRMS
	hist   []float64
	window time.Duration
	gain   float64
}

func newFlickerMeter(window time.Duration, gain float64) flickerMeter {
	return flickerMeter{window: window, gain: gain}
}

// update は DC 除去済みのブロック s（先頭のサンプルの時刻 start[s]、サンプルレート rate）を半周期 RMS に流して
// 履歴を更新し、簡易フリッカ指標 Pst（近似）を返す。lineHz はブロックで測った系統周波数で、半周期の長さに使う
// （基本波の探索帯を外れた値は使わず、直前の周期のままにする）。
func (f *flickerMeter) update(s []float64, start, rate, lineHz float64) float64 {
	if lineHz >= fundLowHz && lineHz <= fundHighHz {
		f.cycle.SetPeriod(1 / lineHz)
	}

	for i, x := range s {
		if rms, ok := f.cycle.Add(x, start+float64(i)/rate); ok {
			f.hist = append(f.hist, rms)
		}
	}

	if c := f.capacity(); len(f.hist) > c {
		f.hist = append(f.hist[:0], f.hist[len(f.hist)-c:]...)
	}

	return pseudoPst(f.hist) * f.gain
}

// capacity は評価窓に入る 1 周期 RMS の個数（半周期ごとに 1 個）を返す。周期が未定なら最小個数。
func (f *flickerMeter) capacity() int {
	half := f.cycle.Period() / 2
	if half <= 0 {
		return minHist
	}

	return max(int(math.Round(f.window.Seconds()/half)), minHist)
}

// restart は半周期 RMS を区切り直す（取り込みが途切れたとき。履歴は残す）。
func (f *flickerMeter) restart() {
	f.cycle.Reset()
}

// reset は半周期 RMS と履歴を捨てる（信号が無くなったとき）。
func (f *flickerMeter) reset() {
	f.cycle.Reset()
	f.hist = f.hist[:0]
}

// pseudoPst は 1 周期 RMS の履歴の相対変動 RMS を返す（無次元）。
// 注意: IEC 61000-4-15 の正式 Pst ではない近似指標。
func pseudoPst(h []float64) float64 {
	if len(h) < minPstHist {
		return 0
	}

	m := dsp.Mean(h)
	if m <= 0 {
		return 0
	}

	var sq float64

	for _, v := range h {
		r := (v - m) / m
		sq += r * r
	}

	return math.Sqrt(sq / float64(len(h)))
}
