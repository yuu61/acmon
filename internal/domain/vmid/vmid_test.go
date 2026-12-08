package vmid

import (
	"testing"
	"time"

	"acmon/internal/testkit"
)

// TestMonitor は窓（10 サンプル）ごとの平均を電圧に直して出すことを検証する。HAT の VMID は 1.5 V（2048 カウント）で、
// 1 LSB（0.73 mV）より細かい値は窓の平均で出る。
func TestMonitor(t *testing.T) {
	t.Parallel()

	const voltsPerCount = 3.0 / 4096

	m := NewMonitor(Settings{VoltsPerCount: voltsPerCount, Window: 10})
	ts := time.Unix(1_700_000_000, 0)

	var snaps []Snapshot

	for i := range 20 {
		counts := 2048
		if i < 10 && i%2 == 0 {
			counts = 2049 // 最初の窓は半分が 1 カウント上
		}

		if snap, ok := m.Add(counts, ts.Add(time.Duration(i)*100*time.Millisecond)); ok {
			snaps = append(snaps, snap)
		}
	}

	if len(snaps) != 2 {
		t.Fatalf("windows = %d, want 2", len(snaps))
	}

	testkit.Approx(t, "first window", snaps[0].Volts, 2048.5*voltsPerCount, 1e-12)
	testkit.Approx(t, "second window", snaps[1].Volts, 1.5, 1e-12)

	if want := ts.Add(1900 * time.Millisecond); !snaps[1].LastSample.Equal(want) {
		t.Errorf("LastSample = %v, want %v", snaps[1].LastSample, want)
	}
}
