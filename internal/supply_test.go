package acmon

import (
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
)

// TestSupplyMonitor は ADC 値から 5V への換算（VREF/4096 × 分圧比）、約 1 秒の窓の平均、
// ヒステリシス付きの低電圧イベントの計数を検証する。
func TestSupplyMonitor(t *testing.T) {
	t.Parallel()

	cfg := &Config{ADCVref: 3.0, SupplyDivider: 2.0, SupplyMinVolts: 4.8}

	var out atomic.Pointer[SupplySnapshot]

	m := NewSupplyMonitor(cfg, &out)
	approx(t, "volts per count", m.voltsPerCount, 3.0/4096*2, 1e-12)

	volts := func(v float64) int { return int(v/m.voltsPerCount + 0.5) }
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

	for _, s := range seq {
		for range s.n {
			m.add(volts(s.v), ts)
		}

		if m.low != s.wantLo {
			t.Errorf("after %.2fV: low=%t, want %t", s.v, m.low, s.wantLo)
		}
	}

	snap := out.Load()
	if snap == nil || !snap.Valid {
		t.Fatal("snapshot not stored after 1000 samples")
	}

	wantMean := (5.0*400 + 4.7*100 + 4.82*100 + 4.9*100 + 4.7*300) / 1000

	approx(t, "mean volts", snap.Volts, wantMean, 0.002)

	if snap.UndervoltageTotal != 2 {
		t.Errorf("undervoltage events = %d, want 2", snap.UndervoltageTotal)
	}

	if m.n != 0 {
		t.Errorf("window not restarted: n=%d", m.n)
	}
}

// gatherValues は Collector を PedanticRegistry で集め（Describe と Collect の食い違いも検査される）、
// 「名前{ラベル=値}」→ 値 の表にする。
func gatherValues(t *testing.T, c prometheus.Collector) map[string]float64 {
	t.Helper()

	reg := prometheus.NewPedanticRegistry()
	reg.MustRegister(c)

	mfs, err := reg.Gather()
	if err != nil {
		t.Fatalf("gather: %v", err)
	}

	got := map[string]float64{}

	for _, mf := range mfs {
		for _, m := range mf.GetMetric() {
			var key strings.Builder

			key.WriteString(mf.GetName())

			for _, l := range m.GetLabel() {
				key.WriteString("{" + l.GetName() + "=" + l.GetValue() + "}")
			}

			got[key.String()] = m.GetGauge().GetValue() + m.GetCounter().GetValue()
		}
	}

	return got
}

// TestCollectSupply は 5V 監視のメトリクス（電圧・低電圧回数・最終サンプル時刻）の出力を検証する。
func TestCollectSupply(t *testing.T) {
	t.Parallel()

	var sup atomic.Pointer[SupplySnapshot]

	sup.Store(&SupplySnapshot{Volts: 5.05, UndervoltageTotal: 3, LastSample: 1.7e9, Valid: true})

	got := gatherValues(t, NewCollector(nil, nil, &sup))
	want := map[string]float64{
		"acmon_supply_voltage_volts":                         5.05,
		"acmon_supply_undervoltage_events_total":             3,
		"acmon_last_sample_timestamp_seconds{source=supply}": 1.7e9,
	}

	for k, w := range want {
		g, ok := got[k]
		if !ok {
			t.Errorf("%s: not exported", k)

			continue
		}

		approx(t, k, g, w, 1e-9)
	}

	if _, ok := got["acmon_voltage_rms_volts{source=zmpt}"]; ok {
		t.Error("zmpt metrics exported without a zmpt snapshot")
	}
}
