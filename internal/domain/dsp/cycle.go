package dsp

import "math"

// MaxSampleGap はサンプルの間隔の上限[s]。これより長く途切れたら（SPI の読み取りの遅れ、取り込みの再起動など）、
// 途切れを補間でつながずに区切り直す。1 ms の途切れを直線でつないだときの 1 周期 RMS の誤差は最大約 0.13%（60 Hz）。
const MaxSampleGap = 1e-3

// CycleRMS は 1 周期の RMS を半周期ごとに出す（IEC 61000-4-30 の Urms(1/2) に倣う）。サグ・スウェル・停電の判定と
// フリッカの指標に使う。
//
// 区切りはサンプルの時刻で決め、半周期ごとに進める。周期の起点をゼロクロスに合わせないので、停電で
// ゼロクロスが無くても止まらない。2 乗値をサンプルの時刻で台形積分し、区切りの時刻で線形に分けるので、
// 半周期がサンプル数で割り切れなくても、SPI のように時刻が揺れたりサンプルが欠けたりしても、窓の長さはずれない。
// MaxSampleGap より長い途切れがあれば、そのサンプルから区切り直す（途切れをまたぐ 1 周期は出さない）。
//
// ゼロ値は止まった状態（SetPeriod で周期を与えるまで何も出さない）。
type CycleRMS struct {
	half     float64 // 半周期[s]。0 以下なら止まっている
	end      float64 // 今の半周期の終わりの時刻[s]
	lastT    float64 // 直前のサンプルの時刻[s]
	lastSq   float64 // 直前のサンプルの 2 乗
	cur      float64 // 今の半周期の 2 乗の時間積分
	prev     float64 // 1 つ前の半周期の 2 乗の時間積分
	started  bool    // 直前のサンプルがある
	havePrev bool    // prev が埋まっている
}

// SetPeriod は周期[s]を設定する。系統周波数の測定値が変わるたびに呼んでよい（今の区切りはそのまま進める）。
// 0 以下なら止め、次に正の周期を与えたときに区切り直す。
func (c *CycleRMS) SetPeriod(period float64) {
	if period <= 0 {
		c.half = 0
		c.Reset()

		return
	}

	c.half = period / 2
}

// Period は設定中の周期[s]を返す（止まっていれば 0）。
func (c *CycleRMS) Period() float64 {
	return 2 * c.half
}

// Reset は貯めかけの半周期を捨て、次のサンプルから区切り直す（周期はそのまま）。
func (c *CycleRMS) Reset() {
	c.started = false
	c.havePrev = false
	c.cur = 0
	c.prev = 0
}

// Add は時刻 t[s] のサンプル x（DC を除いた値）を加える。半周期が閉じたら、その半周期と 1 つ前の半周期を
// 合わせた 1 周期の RMS と true を返す。
func (c *CycleRMS) Add(x, t float64) (float64, bool) {
	if c.half <= 0 {
		return 0, false
	}

	sq := x * x

	if !c.started || t <= c.lastT || t-c.lastT > min(c.half, MaxSampleGap) {
		c.restartAt(t, sq)

		return 0, false
	}

	t0, a := c.lastT, c.lastSq
	c.lastT, c.lastSq = t, sq

	if t < c.end {
		c.cur += (a + sq) / 2 * (t - t0)

		return 0, false
	}

	// 半周期の終わりをまたいだ: 終わりの時刻の 2 乗値を補間して、そこで分ける。
	// t - t0 <= half なので、またぐ区切りは 1 つだけ。
	sqEnd := a + (sq-a)*(c.end-t0)/(t-t0)
	c.cur += (a + sqEnd) / 2 * (c.end - t0)

	rms, ok := 0.0, false
	if c.havePrev {
		rms, ok = math.Sqrt((c.prev+c.cur)/(2*c.half)), true
	}

	c.prev, c.havePrev = c.cur, true
	c.cur = (sqEnd + sq) / 2 * (t - c.end)
	c.end += c.half

	return rms, ok
}

// restartAt は時刻 t のサンプル（2 乗 sq）を起点に区切り直す。
func (c *CycleRMS) restartAt(t, sq float64) {
	c.Reset()
	c.started = true
	c.lastT = t
	c.lastSq = sq
	c.end = t + c.half
}
