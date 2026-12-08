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
	"acmon/internal/domain/vmid"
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

// 長い HELP。
const (
	signalHelp = "1 if the input carries a signal above -signal-min (0 e.g. during an outage: " +
		"frequency, crest factor, THD, harmonics and flicker are then omitted)"
	clippedHelp   = "Samples within 2% of full scale from the input range limits (clipping or about to clip)"
	amplitudeHelp = "Input amplitude (RMS x sqrt(2)) as a fraction of the input full-scale amplitude " +
		"(1 = a full-scale sine); the value compared with -signal-min, reported also without a signal"
	interruptHelp    = "Interruptions: 1-cycle RMS below -interruption-volts (each is also counted as a sag)"
	interruptSecHelp = "Total duration of interruptions [s], judged on the 1-cycle RMS " +
		"(about one cycle shorter than the outage)"
	sampleRateHelp = "Sample rate [Hz]: measured for the ZMPT input on SPI, nominal (-audio-rate) for inputs read " +
		"with arecord"
	lastSampleHelp = "Unix time of last completed analysis window"
	supplyHelp     = "Pi 5V supply voltage, mean of the last ~1s (HAT: LDO input after the ferrite bead) [V]"
	supplyLowHelp  = "Times the 5V supply fell below -supply-min-volts"
	vmidHelp       = "ZMPT front-end bias VMID, mean of the last ~1s (HAT: MCP3208 CH1 via a buffer; " +
		"measured against VREF, so VREF errors do not show) [V]"
)

// sources は各系統の解析結果（nil なら未公開）と温度計から Sources を作る。
func sources(
	v *voltage.Snapshot,
	s, zs *spectrum.Snapshot,
	sup *supply.Snapshot,
	m *vmid.Snapshot,
	cpu Thermometer,
) *Sources {
	return &Sources{
		Voltage:      fixed[voltage.Snapshot]{v},
		Spectrum:     fixed[spectrum.Snapshot]{s},
		ZmptSpectrum: fixed[spectrum.Snapshot]{zs},
		Supply:       fixed[supply.Snapshot]{sup},
		VMID:         fixed[vmid.Snapshot]{m},
		CPU:          cpu,
	}
}

// newFullCollector は全系統（ZMPT 系統のスペクトルを含む）に信号のある解析結果がある Collector を返す。
func newFullCollector(cpu Thermometer) *Collector {
	return NewCollector(sources(
		&voltage.Snapshot{
			VoltageRMS: 101, CrestFactor: 1.41, FrequencyHz: 60.01, FreqDeviation: 0.01, SignalPresent: true,
			Amplitude: 0.71, SagTotal: 2, SwellTotal: 3, InterruptionTotal: 1, InterruptionSeconds: 2.5,
			ClippedTotal: 8, SampleRate: 8000, Overruns: 4, LastSample: t0,
		},
		&spectrum.Snapshot{
			Harmonics: map[int]float64{3: 0.05, 5: 0.1}, THD: 0.11, NoiseFloorDBFS: -90, FlickerPst: 0.3,
			SignalPresent: true, Amplitude: 0.55, TransientTotal: 5, ClippedTotal: 9, SampleRate: 48000,
			Overruns: 6, LastSample: t0.Add(time.Second),
		},
		// 振幅比・信号の有無などは電圧解析と同じ名前・ラベルになるので出さない（値を変えて見分ける）
		&spectrum.Snapshot{
			Harmonics: map[int]float64{3: 0.015}, THD: 0.02, NoiseFloorDBFS: -100, FlickerPst: 0.1,
			SignalPresent: true, Amplitude: 0.99, TransientTotal: 1, ClippedTotal: 10, SampleRate: 48000,
			Overruns: 6, LastSample: t0.Add(time.Second),
		},
		&supply.Snapshot{Volts: 5.05, UndervoltageTotal: 7, LastSample: t0.Add(2 * time.Second)},
		&vmid.Snapshot{Volts: 1.502, LastSample: t0.Add(3 * time.Second)},
		cpu,
	))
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

// TestCollectContract は全系統に解析結果があるときのメトリクス（名前・型・HELP・ラベル・値）を一覧と突き合わせる
// （外部契約の確認）。ZMPT 系統のスペクトル（-zmpt-spectrum）はスペクトル由来の値だけを source="zmpt" で出し、
// 電圧解析と同じ名前・ラベルの値（信号の有無・振り切れ・サンプルレートなど）は出さない。
func TestCollectContract(t *testing.T) {
	t.Parallel()

	want := []string{
		"acmon_buffer_overruns_total|COUNTER|Sampling overruns / capture restarts|{source=soundcard}|6",
		"acmon_buffer_overruns_total|COUNTER|Sampling overruns / capture restarts|{source=zmpt}|4",
		"acmon_clipped_samples_total|COUNTER|" + clippedHelp + "|{source=soundcard}|9",
		"acmon_clipped_samples_total|COUNTER|" + clippedHelp + "|{source=zmpt}|8",
		"acmon_crest_factor|GAUGE|Voltage crest factor (peak/RMS)|{source=zmpt}|1.41",
		"acmon_flicker_pst|GAUGE|Simplified short-term flicker indicator (approx, not IEC-certified)|" +
			"{source=soundcard}|0.3",
		"acmon_flicker_pst|GAUGE|Simplified short-term flicker indicator (approx, not IEC-certified)|" +
			"{source=zmpt}|0.1",
		"acmon_frequency_deviation_hertz|GAUGE|Frequency deviation from nominal [Hz]|{source=zmpt}|0.01",
		"acmon_frequency_hertz|GAUGE|Line frequency [Hz]|{source=zmpt}|60.01",
		"acmon_harmonic_ratio|GAUGE|Per-order voltage harmonic ratio|{order=3,source=soundcard}|0.05",
		"acmon_harmonic_ratio|GAUGE|Per-order voltage harmonic ratio|{order=3,source=zmpt}|0.015",
		"acmon_harmonic_ratio|GAUGE|Per-order voltage harmonic ratio|{order=5,source=soundcard}|0.1",
		"acmon_input_amplitude_ratio|GAUGE|" + amplitudeHelp + "|{source=soundcard}|0.55",
		"acmon_input_amplitude_ratio|GAUGE|" + amplitudeHelp + "|{source=zmpt}|0.71",
		"acmon_interruption_events_total|COUNTER|" + interruptHelp + "|{source=zmpt}|1",
		"acmon_interruption_seconds_total|COUNTER|" + interruptSecHelp + "|{source=zmpt}|2.5",
		"acmon_last_sample_timestamp_seconds|GAUGE|" + lastSampleHelp + "|{source=soundcard}|1.700000001e+09",
		"acmon_last_sample_timestamp_seconds|GAUGE|" + lastSampleHelp + "|{source=supply}|1.700000002e+09",
		"acmon_last_sample_timestamp_seconds|GAUGE|" + lastSampleHelp + "|{source=vmid}|1.700000003e+09",
		"acmon_last_sample_timestamp_seconds|GAUGE|" + lastSampleHelp + "|{source=zmpt}|1.7e+09",
		"acmon_noise_floor_dbfs|GAUGE|Spectral noise floor [dBFS]|{source=soundcard}|-90",
		"acmon_noise_floor_dbfs|GAUGE|Spectral noise floor [dBFS]|{source=zmpt}|-100",
		"acmon_sag_events_total|COUNTER|Sag events detected|{source=zmpt}|2",
		"acmon_sample_rate_hertz|GAUGE|" + sampleRateHelp + "|{source=soundcard}|48000",
		"acmon_sample_rate_hertz|GAUGE|" + sampleRateHelp + "|{source=zmpt}|8000",
		"acmon_signal_present|GAUGE|" + signalHelp + "|{source=soundcard}|1",
		"acmon_signal_present|GAUGE|" + signalHelp + "|{source=zmpt}|1",
		"acmon_supply_undervoltage_events_total|COUNTER|" + supplyLowHelp + "|{}|7",
		"acmon_supply_voltage_volts|GAUGE|" + supplyHelp + "|{}|5.05",
		"acmon_swell_events_total|COUNTER|Swell events detected|{source=zmpt}|3",
		"acmon_thd_ratio|GAUGE|Total harmonic distortion of voltage (ratio)|{source=soundcard}|0.11",
		"acmon_thd_ratio|GAUGE|Total harmonic distortion of voltage (ratio)|{source=zmpt}|0.02",
		"acmon_transient_events_total|COUNTER|Transient/notch events detected|{source=soundcard}|5",
		"acmon_transient_events_total|COUNTER|Transient/notch events detected|{source=zmpt}|1",
		"acmon_vmid_volts|GAUGE|" + vmidHelp + "|{}|1.502",
		"acmon_voltage_rms_volts|GAUGE|Line voltage RMS [V]|{source=zmpt}|101",
	}

	got := gatherLines(t, newFullCollector(thermo{}))
	if !slices.Equal(got, want) {
		t.Errorf("metrics differ\n got: %s\nwant: %s", strings.Join(got, "\n      "), strings.Join(want, "\n      "))
	}
}

// TestCollectNoSignal は信号が無い（停電など）ときに、信号があって初めて意味を持つ値（周波数・偏差・クレスト
// ファクタ・THD・高調波・フリッカ）を出さず、電圧・振幅比・カウンタ・時刻と signal_present=0 は出し続けることを
// 検証する。
func TestCollectNoSignal(t *testing.T) {
	t.Parallel()

	c := NewCollector(sources(
		&voltage.Snapshot{
			VoltageRMS: 0.2, Amplitude: 0.002, SagTotal: 1, InterruptionTotal: 1, InterruptionSeconds: 3.25,
			SampleRate: 8000, LastSample: t0,
		},
		&spectrum.Snapshot{
			NoiseFloorDBFS: -140, Amplitude: 0.0001, TransientTotal: 5, SampleRate: 48000, LastSample: t0,
		},
		&spectrum.Snapshot{NoiseFloorDBFS: -150},
		nil,
		nil,
		thermo{},
	))

	got := gatherLines(t, c)

	names := make([]string, 0, len(got))
	for _, l := range got {
		name, rest, _ := strings.Cut(l, "|")
		_, rest, _ = strings.Cut(rest, "|")
		_, rest, _ = strings.Cut(rest, "|")
		names = append(names, name+rest)
	}

	want := []string{
		"acmon_buffer_overruns_total{source=soundcard}|0",
		"acmon_buffer_overruns_total{source=zmpt}|0",
		"acmon_clipped_samples_total{source=soundcard}|0",
		"acmon_clipped_samples_total{source=zmpt}|0",
		"acmon_input_amplitude_ratio{source=soundcard}|0.0001",
		"acmon_input_amplitude_ratio{source=zmpt}|0.002",
		"acmon_interruption_events_total{source=zmpt}|1",
		"acmon_interruption_seconds_total{source=zmpt}|3.25",
		"acmon_last_sample_timestamp_seconds{source=soundcard}|1.7e+09",
		"acmon_last_sample_timestamp_seconds{source=zmpt}|1.7e+09",
		"acmon_noise_floor_dbfs{source=soundcard}|-140",
		"acmon_noise_floor_dbfs{source=zmpt}|-150",
		"acmon_sag_events_total{source=zmpt}|1",
		"acmon_sample_rate_hertz{source=soundcard}|48000",
		"acmon_sample_rate_hertz{source=zmpt}|8000",
		"acmon_signal_present{source=soundcard}|0",
		"acmon_signal_present{source=zmpt}|0",
		"acmon_swell_events_total{source=zmpt}|0",
		"acmon_transient_events_total{source=soundcard}|5",
		"acmon_transient_events_total{source=zmpt}|0",
		"acmon_voltage_rms_volts{source=zmpt}|0.2",
	}
	if !slices.Equal(names, want) {
		t.Errorf("metrics differ\n got: %s\nwant: %s", strings.Join(names, "\n      "), strings.Join(want, "\n      "))
	}
}

// TestCollectMonitorsOnly は 5V と VMID の監視だけに解析結果があるとき、ほかの系統のメトリクスを出さないことを
// 検証する（-zmpt-source i2s で -enable-soundcard の取り込みがまだ始まっていないときなど）。
func TestCollectMonitorsOnly(t *testing.T) {
	t.Parallel()

	c := NewCollector(sources(
		nil,
		nil,
		nil,
		&supply.Snapshot{Volts: 5.05, UndervoltageTotal: 3, LastSample: t0},
		&vmid.Snapshot{Volts: 1.499, LastSample: t0.Add(time.Second)},
		thermo{},
	))

	want := []string{
		"acmon_last_sample_timestamp_seconds|GAUGE|" + lastSampleHelp + "|{source=supply}|1.7e+09",
		"acmon_last_sample_timestamp_seconds|GAUGE|" + lastSampleHelp + "|{source=vmid}|1.700000001e+09",
		"acmon_supply_undervoltage_events_total|COUNTER|" + supplyLowHelp + "|{}|3",
		"acmon_supply_voltage_volts|GAUGE|" + supplyHelp + "|{}|5.05",
		"acmon_vmid_volts|GAUGE|" + vmidHelp + "|{}|1.499",
	}

	if got := gatherLines(t, c); !slices.Equal(got, want) {
		t.Errorf("metrics differ\n got: %s\nwant: %s", strings.Join(got, "\n      "), strings.Join(want, "\n      "))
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
