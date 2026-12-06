package spectrum

import (
	"math"

	"acmon/internal/domain/dsp"
)

// minHistBlocks はフリッカ評価に必要な最小ブロック数。
const minHistBlocks = 8

// flickerMeter は基本波振幅の履歴（直近 capacity ブロック）から簡易フリッカ指標を出す。
type flickerMeter struct {
	hist     []float64
	capacity int
	gain     float64
}

func newFlickerMeter(capacity int, gain float64) flickerMeter {
	return flickerMeter{capacity: capacity, gain: gain}
}

// update は基本波振幅の履歴を更新し、簡易フリッカ指標 Pst（近似）を返す。
func (f *flickerMeter) update(fundAmp float64) float64 {
	f.hist = append(f.hist, fundAmp)
	if len(f.hist) > f.capacity {
		f.hist = f.hist[len(f.hist)-f.capacity:]
	}

	return pseudoPst(f.hist) * f.gain
}

// pseudoPst は基本波振幅履歴の相対変動 RMS を返す（無次元）。
// 注意: IEC 61000-4-15 の正式 Pst ではない近似指標。
func pseudoPst(h []float64) float64 {
	if len(h) < 4 {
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
