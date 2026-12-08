package supply

import (
	"testing"
	"time"

	"acmon/internal/testkit"
)

// feed は同じ ADC 値 counts を n 個流し、その間に埋まった窓の結果を返す。
func feed(m *Monitor, counts, n int, ts time.Time) []Snapshot {
	var snaps []Snapshot

	for range n {
		if snap, ok := m.Add(counts, ts); ok {
			snaps = append(snaps, snap)
		}
	}

	return snaps
}

// TestMonitor は窓（1000 サンプル）の平均と、ヒステリシス付きの低電圧イベントの計数を検証する。
func TestMonitor(t *testing.T) {
	t.Parallel()

	const voltsPerCount = 3.0 / 4096 * 2 // VREF 3.0V・12bit・分圧 1/2

	m := NewMonitor(Settings{VoltsPerCount: voltsPerCount, MinVolts: 4.8, Window: 1000})

	volts := func(v float64) int { return int(v/voltsPerCount + 0.5) }
	ts := time.Unix(1_700_000_000, 0)

	// 5.0V → 4.7V（低電圧 +1）→ 4.82V（ヒステリシス内で継続）→ 4.9V（復帰）→ 4.7V（+1）
	seq := []struct {
		v      float64
		n      int
		wantLo bool
	}{
		{5.0, 400, false},
		{4.7, 100, true},
		{4.82, 100, true},
		{4.9, 100, false},
		{4.7, 300, true},
	}

	snaps := make([]Snapshot, 0, 1) // 1000 サンプルで窓 1 つ

	for _, s := range seq {
		snaps = append(snaps, feed(m, volts(s.v), s.n, ts)...)

		if m.under.Active() != s.wantLo {
			t.Errorf("after %.2fV: low=%t, want %t", s.v, m.under.Active(), s.wantLo)
		}
	}

	if len(snaps) != 1 {
		t.Fatalf("windows completed = %d, want 1 after 1000 samples", len(snaps))
	}

	snap := snaps[0]
	wantMean := (5.0*400 + 4.7*100 + 4.82*100 + 4.9*100 + 4.7*300) / 1000

	testkit.Approx(t, "mean volts", snap.Volts, wantMean, 0.002)

	if snap.UndervoltageTotal != 2 {
		t.Errorf("undervoltage events = %d, want 2", snap.UndervoltageTotal)
	}

	if !snap.LastSample.Equal(ts) {
		t.Errorf("LastSample = %v, want sample time %v", snap.LastSample, ts)
	}

	// 次の窓は前の窓の値を持ち越さない
	next := feed(m, volts(5.0), 1000, ts)
	if len(next) != 1 {
		t.Fatalf("next windows = %d, want 1", len(next))
	}

	testkit.Approx(t, "next mean volts", next[0].Volts, 5.0, 0.002)
}
