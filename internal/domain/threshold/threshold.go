// Package threshold はヒステリシス付きのしきい値検出を提供する。系統電圧のサグ（下回り）・スウェル（上回り）と
// Pi の 5V の低電圧（下回り）は、いずれも「しきい値を越えたエッジを 1 回と数え、しきい値からヒステリシス分
// 戻るまでは数え直さない」という同じ規則で数える。
package threshold

// Detector はしきい値を越えたエッジを数える。しきい値の越え方（下回り・上回り）は Below / Above で決める。
// ゼロ値は使わない。
type Detector struct {
	level  float64 // しきい値（sign を掛けた値）
	hyst   float64 // 復帰に要する戻り幅（正の値）
	sign   float64 // 下回りで発生なら +1、上回りで発生なら -1
	total  uint64  // 発生回数（エッジの数）
	active bool    // 発生中（復帰していない）
}

// Below は値が level を下回ったら発生し、level+hyst を上回ったら復帰する Detector を返す（サグ・低電圧）。
func Below(level, hyst float64) Detector {
	return Detector{level: level, hyst: hyst, sign: 1}
}

// Above は値が level を上回ったら発生し、level-hyst を下回ったら復帰する Detector を返す（スウェル）。
func Above(level, hyst float64) Detector {
	return Detector{level: -level, hyst: hyst, sign: -1}
}

// Update は値 v を 1 つ評価する。発生のエッジでだけ回数を 1 増やす。
func (d *Detector) Update(v float64) {
	x := d.sign * v

	if !d.active && x < d.level {
		d.active = true
		d.total++
	} else if d.active && x > d.level+d.hyst {
		d.active = false
	}
}

// Active は発生中（しきい値を越えたまま復帰していない）なら true を返す。
func (d *Detector) Active() bool {
	return d.active
}

// Total はこれまでの発生回数を返す。
func (d *Detector) Total() uint64 {
	return d.total
}
