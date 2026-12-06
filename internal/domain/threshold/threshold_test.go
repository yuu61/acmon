package threshold

import "testing"

// step は Update 後に期待する発生中フラグと累計回数。
type step struct {
	v      float64
	active bool
	total  uint64
}

func run(t *testing.T, name string, d Detector, steps []step) {
	t.Helper()

	for i, s := range steps {
		d.Update(s.v)

		if d.Active() != s.active || d.Total() != s.total {
			t.Errorf("%s step %d (v=%v): active=%t total=%d, want %t/%d",
				name, i, s.v, d.Active(), d.Total(), s.active, s.total)
		}
	}
}

// TestBelow は下回りのエッジ計数とヒステリシス（level+hyst を超えるまで復帰しない）を検証する。
func TestBelow(t *testing.T) {
	t.Parallel()

	run(t, "sag", Below(95, 1), []step{
		{v: 100},                          // 正常
		{v: 90, active: true, total: 1},   // 突入（エッジで +1）
		{v: 90, active: true, total: 1},   // ラッチ中は加算しない
		{v: 95.5, active: true, total: 1}, // ヒステリシス帯（95<v<96）内は継続
		{v: 96, active: true, total: 1},   // 境界ちょうどは復帰しない（厳密な不等号）
		{v: 97, total: 1},                 // しきい値+ヒステリシス超で復帰
		{v: 95, total: 1},                 // しきい値ちょうどは発生しない
		{v: 90, active: true, total: 2},   // 再突入で +1
	})
}

// TestAbove は上回りのエッジ計数とヒステリシス（level-hyst を下回るまで復帰しない）を検証する。
func TestAbove(t *testing.T) {
	t.Parallel()

	run(t, "swell", Above(107, 1), []step{
		{v: 100},
		{v: 107},                           // しきい値ちょうどは発生しない
		{v: 110, active: true, total: 1},   // 突入
		{v: 106.5, active: true, total: 1}, // ヒステリシス帯（106<v<107）内は継続
		{v: 106, active: true, total: 1},   // 境界ちょうどは復帰しない
		{v: 105, total: 1},                 // 復帰
		{v: 108, active: true, total: 2},   // 再突入
	})
}
