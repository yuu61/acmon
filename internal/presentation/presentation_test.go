package presentation

import (
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"

	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/supply"
	"acmon/internal/domain/voltage"
	"acmon/internal/testkit"
)

// fixed は決めた値（nil なら未公開）を返す Latest。
type fixed[T any] struct {
	v *T
}

func (f fixed[T]) Load() *T { return f.v }

// thermo は決めた温度を返す Thermometer（ok=false なら読めない）。
type thermo struct {
	c  float64
	ok bool
}

func (t thermo) Celsius() (float64, bool) { return t.c, t.ok }

// t0 は解析結果の時刻に使う基準（Unix 秒 1.7e9）。
var t0 = time.Unix(1_700_000_000, 0)

// newFullCollector は 3 系統すべてに解析結果がある Collector を返す。
func newFullCollector(cpu Thermometer) *Collector {
	return NewCollector(
		fixed[voltage.Snapshot]{&voltage.Snapshot{
			VoltageRMS: 101, CrestFactor: 1.41, FrequencyHz: 60.01, FreqDeviation: 0.01,
			SagTotal: 2, SwellTotal: 3, SampleRate: 8000, Overruns: 4, LastSample: t0,
		}},
		fixed[spectrum.Snapshot]{&spectrum.Snapshot{
			Harmonics: map[int]float64{3: 0.05, 5: 0.1}, THD: 0.11, NoiseFloorDBFS: -90, FlickerPst: 0.3,
			TransientTotal: 5, SampleRate: 48000, Overruns: 6, LastSample: t0.Add(time.Second),
		}},
		fixed[supply.Snapshot]{
			&supply.Snapshot{Volts: 5.05, UndervoltageTotal: 7, LastSample: t0.Add(2 * time.Second)},
		},
		cpu,
	)
}

// gatherLines は Collector を PedanticRegistry で集め（Describe と Collect の食い違いも検査される）、
// 「名前|型|HELP|{ラベル}|値」の行を整列して返す。
func gatherLines(t *testing.T, c prometheus.Collector) []string {
	t.Helper()

	reg := prometheus.NewPedanticRegistry()
	reg.MustRegister(c)

	mfs, err := reg.Gather()
	if err != nil {
		t.Fatalf("gather: %v", err)
	}

	var lines []string

	for _, mf := range mfs {
		for _, m := range mf.GetMetric() {
			labels := make([]string, 0, len(m.GetLabel()))
			for _, l := range m.GetLabel() {
				labels = append(labels, l.GetName()+"="+l.GetValue())
			}

			v := m.GetGauge().GetValue() + m.GetCounter().GetValue()
			lines = append(lines, fmt.Sprintf("%s|%s|%s|{%s}|%v",
				mf.GetName(), mf.GetType(), mf.GetHelp(), strings.Join(labels, ","), v))
		}
	}

	slices.Sort(lines)

	return lines
}

// TestCollectContract は全系統に解析結果があるときのメトリクス（名前・型・HELP・ラベル・値）を、
// 再構築前の実装から採取した一覧と突き合わせる（外部契約が変わっていないことの確認）。
func TestCollectContract(t *testing.T) {
	t.Parallel()

	want := []string{
		"acmon_buffer_overruns_total|COUNTER|Sampling overruns / capture restarts|{source=soundcard}|6",
		"acmon_buffer_overruns_total|COUNTER|Sampling overruns / capture restarts|{source=zmpt}|4",
		"acmon_crest_factor|GAUGE|Voltage crest factor (peak/RMS)|{source=zmpt}|1.41",
		"acmon_flicker_pst|GAUGE|Simplified short-term flicker indicator (approx, not IEC-certified)|" +
			"{source=soundcard}|0.3",
		"acmon_frequency_deviation_hertz|GAUGE|Frequency deviation from nominal [Hz]|{source=zmpt}|0.01",
		"acmon_frequency_hertz|GAUGE|Line frequency [Hz]|{source=zmpt}|60.01",
		"acmon_harmonic_ratio|GAUGE|Per-order voltage harmonic ratio|{order=3,source=soundcard}|0.05",
		"acmon_harmonic_ratio|GAUGE|Per-order voltage harmonic ratio|{order=5,source=soundcard}|0.1",
		"acmon_last_sample_timestamp_seconds|GAUGE|Unix time of last completed analysis window|" +
			"{source=soundcard}|1.700000001e+09",
		"acmon_last_sample_timestamp_seconds|GAUGE|Unix time of last completed analysis window|" +
			"{source=supply}|1.700000002e+09",
		"acmon_last_sample_timestamp_seconds|GAUGE|Unix time of last completed analysis window|{source=zmpt}|1.7e+09",
		"acmon_noise_floor_dbfs|GAUGE|Spectral noise floor [dBFS]|{source=soundcard}|-90",
		"acmon_sag_events_total|COUNTER|Sag events detected|{source=zmpt}|2",
		"acmon_sample_rate_hertz|GAUGE|Achieved sample rate [Hz]|{source=soundcard}|48000",
		"acmon_sample_rate_hertz|GAUGE|Achieved sample rate [Hz]|{source=zmpt}|8000",
		"acmon_supply_undervoltage_events_total|COUNTER|Times the 5V supply fell below -supply-min-volts|{}|7",
		"acmon_supply_voltage_volts|GAUGE|" +
			"Pi 5V supply voltage, mean of the last ~1s (HAT: LDO input after the ferrite bead) [V]|{}|5.05",
		"acmon_swell_events_total|COUNTER|Swell events detected|{source=zmpt}|3",
		"acmon_thd_ratio|GAUGE|Total harmonic distortion of voltage (ratio)|{source=soundcard}|0.11",
		"acmon_transient_events_total|COUNTER|Transient/notch events detected|{source=soundcard}|5",
		"acmon_voltage_rms_volts|GAUGE|Line voltage RMS [V]|{source=zmpt}|101",
	}

	got := gatherLines(t, newFullCollector(thermo{}))
	if !slices.Equal(got, want) {
		t.Errorf("metrics differ\n got: %s\nwant: %s", strings.Join(got, "\n      "), strings.Join(want, "\n      "))
	}
}

// TestCollectSupplyOnly は 5V 監視だけに解析結果があるとき、ほかの系統のメトリクスを出さないことを検証する。
func TestCollectSupplyOnly(t *testing.T) {
	t.Parallel()

	c := NewCollector(
		fixed[voltage.Snapshot]{},
		fixed[spectrum.Snapshot]{},
		fixed[supply.Snapshot]{&supply.Snapshot{Volts: 5.05, UndervoltageTotal: 3, LastSample: t0}},
		thermo{},
	)

	want := []string{
		"acmon_last_sample_timestamp_seconds|GAUGE|Unix time of last completed analysis window|{source=supply}|1.7e+09",
		"acmon_supply_undervoltage_events_total|COUNTER|Times the 5V supply fell below -supply-min-volts|{}|3",
		"acmon_supply_voltage_volts|GAUGE|" +
			"Pi 5V supply voltage, mean of the last ~1s (HAT: LDO input after the ferrite bead) [V]|{}|5.05",
	}

	if got := gatherLines(t, c); !slices.Equal(got, want) {
		t.Errorf("metrics differ\n got: %v\nwant: %v", got, want)
	}
}

// TestCollectCPUTemp は SoC 温度が読めるときだけ acmon_cpu_temp_celsius を出すことを検証する。
func TestCollectCPUTemp(t *testing.T) {
	t.Parallel()

	const name = "acmon_cpu_temp_celsius|GAUGE|SoC temperature [C]|{}|48.3"

	if got := gatherLines(t, newFullCollector(thermo{c: 48.3, ok: true})); !slices.Contains(got, name) {
		t.Errorf("cpu temp not exported: %v", got)
	}

	for _, l := range gatherLines(t, newFullCollector(thermo{})) {
		if strings.HasPrefix(l, "acmon_cpu_temp_celsius") {
			t.Errorf("cpu temp exported while unreadable: %s", l)
		}
	}
}

// get は Server のハンドラに GET を 1 回投げ、ステータスと本文を返す。
func get(t *testing.T, s *Server, path string) (int, string) {
	t.Helper()

	req := httptest.NewRequestWithContext(t.Context(), http.MethodGet, path, http.NoBody)
	rec := httptest.NewRecorder()
	s.srv.Handler.ServeHTTP(rec, req)

	body, err := io.ReadAll(rec.Result().Body)
	if err != nil {
		t.Fatal(err)
	}

	return rec.Code, string(body)
}

// TestServerRoutes は / の案内文と、/metrics に acmon と Go ランタイムのメトリクスが出ることを検証する。
func TestServerRoutes(t *testing.T) {
	t.Parallel()

	s := NewServer("127.0.0.1:0", newFullCollector(thermo{}))

	if code, body := get(t, s, "/"); code != http.StatusOK || body != "acmon power quality exporter\n/metrics\n" {
		t.Errorf("/: %d %q", code, body)
	}

	code, body := get(t, s, "/metrics")
	if code != http.StatusOK {
		t.Fatalf("/metrics: status %d", code)
	}

	for _, want := range []string{`acmon_voltage_rms_volts{source="zmpt"} 101`, "go_goroutines "} {
		if !strings.Contains(body, want) {
			t.Errorf("/metrics lacks %q", want)
		}
	}

	if s.srv.ReadTimeout != httpReadTimeout || s.srv.WriteTimeout != httpWriteTimeout {
		t.Errorf("timeouts = %v/%v", s.srv.ReadTimeout, s.srv.WriteTimeout)
	}

	testkit.Approx(t, "unixSeconds", unixSeconds(t0.Add(1500*time.Millisecond)), 1.7e9+1.5, 1e-6)
}
