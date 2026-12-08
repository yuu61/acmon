package voltage

import "acmon/internal/domain/threshold"

// interruptionMeter は停電（瞬断を含む）の回数と継続時間を数える。1 周期 RMS（半周期ごと）がしきい値を下回ったら
// 始まり、しきい値 + ヒステリシスを上回ったら終わる（IEC 61000-4-30 の電圧の中断に倣う）。継続時間は始まりと
// 終わりの判定の時刻の差。1 周期 RMS が下回るのは停電がほぼ 1 周期を覆ってからなので、実際より 0.4〜1.4 周期短く出る。
//
// 時刻は前に戻さずに使う。I2S の時刻はサンプル番号から決めるので、arecord を再起動して壁時計に付け直すと、発振器の
// 偏差がたまったぶん後ろへ飛ぶことがある。差をそのまま取ると counter が減るので、それまでで最も遅い時刻に
// 追いつくまでは時間を足さない（停電中に飛んだら、そのぶん短く出る）。
type interruptionMeter struct {
	det   threshold.Detector
	now   float64 // これまでで最も遅い時刻[s]
	since float64 // 続いている停電の始まりの時刻[s]
	done  float64 // 終わった停電の継続時間の合計[s]
}

func newInterruptionMeter(volts, hyst float64) interruptionMeter {
	return interruptionMeter{det: threshold.Below(volts, hyst)}
}

// update は時刻 t[s] に閉じた 1 周期 RMS（volts[V]）で判定する。
func (m *interruptionMeter) update(volts, t float64) {
	t = m.clock(t)
	was := m.det.Active()
	m.det.Update(volts)

	active := m.det.Active()
	if active && !was {
		m.since = t
	} else if was && !active {
		m.done += t - m.since
	}
}

// total はこれまでの停電の回数を返す。
func (m *interruptionMeter) total() uint64 {
	return m.det.Total()
}

// seconds は時刻 t[s] までの停電の継続時間の合計を返す（続いている停電は t までを足す）。t で時計も進める。
// 時計が戻らないので、返す値も減らない（浮動小数点の丸めを含めて。差を判定のたびに足していく形にすると、
// 丸めで 1e-16 ほど減ることがあり、Prometheus はそれを counter のリセットと見る）。
func (m *interruptionMeter) seconds(t float64) float64 {
	t = m.clock(t)
	if !m.det.Active() {
		return m.done
	}

	return m.done + (t - m.since)
}

// clock は時刻 t[s] を、これまでで最も遅い時刻より前に戻さずに返す。
func (m *interruptionMeter) clock(t float64) float64 {
	m.now = max(m.now, t)

	return m.now
}
