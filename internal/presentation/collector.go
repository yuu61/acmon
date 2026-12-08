// Package presentation は acmon の外部への表現を受け持つ。最新の解析結果を Prometheus のメトリクスにし、
// HTTP サーバの /metrics で出す。
package presentation

import (
	"strconv"
	"time"

	"github.com/prometheus/client_golang/prometheus"

	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/supply"
	"acmon/internal/domain/vmid"
	"acmon/internal/domain/voltage"
)

// gaugeOf は真偽の gauge の値（1 / 0）。
var gaugeOf = map[bool]float64{false: 0, true: 1}

// sourceLabel は各メトリクスに付与する系統識別ラベルの名前。
const sourceLabel = "source"

// 系統識別ラベルの値。
const (
	sourceZMPT      = "zmpt"
	sourceSoundcard = "soundcard"
	sourceSupply    = "supply"
	sourceVMID      = "vmid"
)

// ----- ディスクリプタ -----.
var (
	dVrms    = prometheus.NewDesc("acmon_voltage_rms_volts", "Line voltage RMS [V]", []string{sourceLabel}, nil)
	dCrest   = prometheus.NewDesc("acmon_crest_factor", "Voltage crest factor (peak/RMS)", []string{sourceLabel}, nil)
	dFreq    = prometheus.NewDesc("acmon_frequency_hertz", "Line frequency [Hz]", []string{sourceLabel}, nil)
	dFreqDev = prometheus.NewDesc(
		"acmon_frequency_deviation_hertz",
		"Frequency deviation from nominal [Hz]",
		[]string{sourceLabel},
		nil,
	)
	dTHD = prometheus.NewDesc(
		"acmon_thd_ratio",
		"Total harmonic distortion of voltage (ratio)",
		[]string{sourceLabel},
		nil,
	)
	dHarm = prometheus.NewDesc(
		"acmon_harmonic_ratio",
		"Per-order voltage harmonic ratio",
		[]string{sourceLabel, "order"},
		nil,
	)
	dNoise = prometheus.NewDesc("acmon_noise_floor_dbfs", "Spectral noise floor [dBFS]", []string{sourceLabel}, nil)
	dPst   = prometheus.NewDesc(
		"acmon_flicker_pst",
		"Simplified short-term flicker indicator (approx, not IEC-certified)",
		[]string{sourceLabel},
		nil,
	)

	dAmplitude = prometheus.NewDesc(
		"acmon_input_amplitude_ratio",
		"Input amplitude (RMS x sqrt(2)) as a fraction of the input full-scale amplitude (1 = a full-scale sine); "+
			"the value compared with -signal-min, reported also without a signal",
		[]string{sourceLabel},
		nil,
	)
	dSignal = prometheus.NewDesc(
		"acmon_signal_present",
		"1 if the input carries a signal above -signal-min (0 e.g. during an outage: "+
			"frequency, crest factor, THD, harmonics and flicker are then omitted)",
		[]string{sourceLabel},
		nil,
	)
	dClipped = prometheus.NewDesc(
		"acmon_clipped_samples_total",
		"Samples within 2% of full scale from the input range limits (clipping or about to clip)",
		[]string{sourceLabel},
		nil,
	)

	dSag       = prometheus.NewDesc("acmon_sag_events_total", "Sag events detected", []string{sourceLabel}, nil)
	dSwell     = prometheus.NewDesc("acmon_swell_events_total", "Swell events detected", []string{sourceLabel}, nil)
	dInterrupt = prometheus.NewDesc(
		"acmon_interruption_events_total",
		"Interruptions: 1-cycle RMS below -interruption-volts (each is also counted as a sag)",
		[]string{sourceLabel},
		nil,
	)
	dInterruptSec = prometheus.NewDesc(
		"acmon_interruption_seconds_total",
		"Total duration of interruptions [s], judged on the 1-cycle RMS (about one cycle shorter than the outage)",
		[]string{sourceLabel},
		nil,
	)
	dTransient = prometheus.NewDesc(
		"acmon_transient_events_total",
		"Transient/notch events detected",
		[]string{sourceLabel},
		nil,
	)

	dLastSample = prometheus.NewDesc(
		"acmon_last_sample_timestamp_seconds",
		"Unix time of last completed analysis window",
		[]string{sourceLabel},
		nil,
	)
	dSampleRate = prometheus.NewDesc(
		"acmon_sample_rate_hertz",
		"Sample rate [Hz]: measured for the ZMPT input on SPI, nominal (-audio-rate) for inputs read with arecord",
		[]string{sourceLabel},
		nil,
	)
	dOverruns = prometheus.NewDesc(
		"acmon_buffer_overruns_total",
		"Sampling overruns / capture restarts",
		[]string{sourceLabel},
		nil,
	)
	dCPUTemp = prometheus.NewDesc("acmon_cpu_temp_celsius", "SoC temperature [C]", nil, nil)

	dSupply = prometheus.NewDesc(
		"acmon_supply_voltage_volts",
		"Pi 5V supply voltage, mean of the last ~1s (HAT: LDO input after the ferrite bead) [V]",
		nil,
		nil,
	)
	dSupplyLow = prometheus.NewDesc(
		"acmon_supply_undervoltage_events_total",
		"Times the 5V supply fell below -supply-min-volts",
		nil,
		nil,
	)

	dVMID = prometheus.NewDesc(
		"acmon_vmid_volts",
		"ZMPT front-end bias VMID, mean of the last ~1s (HAT: MCP3208 CH1 via a buffer; measured against VREF, "+
			"so VREF errors do not show) [V]",
		nil,
		nil,
	)
)

// Latest は最新の解析結果を読むポート。
type Latest[T any] interface {
	// Load は最新の解析結果を返す。まだなければ nil。返した値は書き換えない。
	Load() *T
}

// Thermometer は SoC の温度を読むポート。
type Thermometer interface {
	// Celsius は温度[℃]を返す。読めないときは ok=false。
	Celsius() (float64, bool)
}

// Sources は Collector が読む解析結果の置き場所と SoC の温度計。どれも nil にはしない（動かしていない系統は、
// 結果が公開されないので Load が nil を返す）。
type Sources struct {
	Voltage      Latest[voltage.Snapshot]  // ZMPT 系統の電圧解析
	Spectrum     Latest[spectrum.Snapshot] // サウンドカード系統（9VAC）のスペクトル解析
	ZmptSpectrum Latest[spectrum.Snapshot] // ZMPT 系統のスペクトル解析（-zmpt-spectrum）
	Supply       Latest[supply.Snapshot]   // Pi の 5V 監視
	VMID         Latest[vmid.Snapshot]     // ZMPT 系統のバイアス VMID の監視
	CPU          Thermometer
}

// Collector は 2 系統と 5V・VMID の監視の最新の解析結果と SoC 温度を emit する（prometheus.Collector 実装）。
// 解析結果がまだない系統は何も出さない。信号が無い窓・ブロックでは、信号があって初めて意味を持つ値を出さない。
type Collector struct {
	src Sources
}

// NewCollector は s の解析結果の置き場所と温度計を読む Collector を返す。
func NewCollector(s *Sources) *Collector {
	return &Collector{src: *s}
}

// Describe は公開する全メトリクスのディスクリプタを送出する（prometheus.Collector 実装）。
func (*Collector) Describe(ch chan<- *prometheus.Desc) {
	ch <- dVrms

	ch <- dCrest

	ch <- dFreq

	ch <- dFreqDev

	ch <- dTHD

	ch <- dHarm

	ch <- dNoise

	ch <- dPst

	ch <- dAmplitude

	ch <- dSignal

	ch <- dClipped

	ch <- dSag

	ch <- dSwell

	ch <- dInterrupt

	ch <- dInterruptSec

	ch <- dTransient

	ch <- dLastSample

	ch <- dSampleRate

	ch <- dOverruns

	ch <- dCPUTemp

	ch <- dSupply

	ch <- dSupplyLow

	ch <- dVMID
}

// Collect は両系統と 5V・VMID の監視の最新の解析結果と SoC 温度を送出する（prometheus.Collector 実装）。
func (c *Collector) Collect(ch chan<- prometheus.Metric) {
	c.collectVoltage(ch)
	c.collectSpectrum(ch)
	c.collectZmptSpectrum(ch)
	c.collectSupply(ch)
	c.collectVMID(ch)

	if t, ok := c.src.CPU.Celsius(); ok {
		gauge(ch, dCPUTemp, t)
	}
}

func (c *Collector) collectVoltage(ch chan<- prometheus.Metric) {
	z := c.src.Voltage.Load()
	if z == nil {
		return
	}

	const src = sourceZMPT

	gauge(ch, dVrms, z.VoltageRMS, src)
	gauge(ch, dSignal, gaugeOf[z.SignalPresent], src)
	gauge(ch, dAmplitude, z.Amplitude, src)

	if z.SignalPresent {
		gauge(ch, dCrest, z.CrestFactor, src)
		gauge(ch, dFreq, z.FrequencyHz, src) // 周波数は ZMPT を正とする
		gauge(ch, dFreqDev, z.FreqDeviation, src)
	}

	gauge(ch, dSampleRate, z.SampleRate, src)
	counter(ch, dSag, float64(z.SagTotal), src)
	counter(ch, dSwell, float64(z.SwellTotal), src)
	counter(ch, dInterrupt, float64(z.InterruptionTotal), src)
	counter(ch, dInterruptSec, z.InterruptionSeconds, src)
	counter(ch, dClipped, float64(z.ClippedTotal), src)
	counter(ch, dOverruns, float64(z.Overruns), src)
	gauge(ch, dLastSample, unixSeconds(z.LastSample), src)
}

func (c *Collector) collectSpectrum(ch chan<- prometheus.Metric) {
	s := c.src.Spectrum.Load()
	if s == nil {
		return
	}

	const src = sourceSoundcard

	spectral(ch, s, src)
	gauge(ch, dSignal, gaugeOf[s.SignalPresent], src)
	gauge(ch, dAmplitude, s.Amplitude, src)
	gauge(ch, dSampleRate, s.SampleRate, src)
	counter(ch, dClipped, float64(s.ClippedTotal), src)
	counter(ch, dOverruns, float64(s.Overruns), src)
	gauge(ch, dLastSample, unixSeconds(s.LastSample), src)
}

// collectZmptSpectrum は ZMPT 系統（R ch）のスペクトル解析の結果を source="zmpt" で出す（-zmpt-spectrum のとき）。
// 信号の有無・振幅比・サンプルレート・取りこぼし・時刻・振り切れは同じ R ch を読む電圧解析が同じラベルで出すので、
// スペクトル由来の値だけを出す。
func (c *Collector) collectZmptSpectrum(ch chan<- prometheus.Metric) {
	s := c.src.ZmptSpectrum.Load()
	if s == nil {
		return
	}

	spectral(ch, s, sourceZMPT)
}

// spectral はスペクトル解析由来の値（THD・高調波・フリッカは信号があるときだけ、ノイズ床・過渡は常に）を出す。
func spectral(ch chan<- prometheus.Metric, s *spectrum.Snapshot, src string) {
	if s.SignalPresent {
		gauge(ch, dTHD, s.THD, src)
		gauge(ch, dPst, s.FlickerPst, src)

		for ord, ratio := range s.Harmonics {
			gauge(ch, dHarm, ratio, src, strconv.Itoa(ord))
		}
	}

	gauge(ch, dNoise, s.NoiseFloorDBFS, src)
	counter(ch, dTransient, float64(s.TransientTotal), src)
}

func (c *Collector) collectSupply(ch chan<- prometheus.Metric) {
	s := c.src.Supply.Load()
	if s == nil {
		return
	}

	gauge(ch, dSupply, s.Volts)
	counter(ch, dSupplyLow, float64(s.UndervoltageTotal))
	gauge(ch, dLastSample, unixSeconds(s.LastSample), sourceSupply)
}

func (c *Collector) collectVMID(ch chan<- prometheus.Metric) {
	m := c.src.VMID.Load()
	if m == nil {
		return
	}

	gauge(ch, dVMID, m.Volts)
	gauge(ch, dLastSample, unixSeconds(m.LastSample), sourceVMID)
}

func gauge(ch chan<- prometheus.Metric, d *prometheus.Desc, v float64, labels ...string) {
	ch <- prometheus.MustNewConstMetric(d, prometheus.GaugeValue, v, labels...)
}

func counter(ch chan<- prometheus.Metric, d *prometheus.Desc, v float64, labels ...string) {
	ch <- prometheus.MustNewConstMetric(d, prometheus.CounterValue, v, labels...)
}

// unixSeconds は時刻を Unix 秒（小数つき）にする。
func unixSeconds(t time.Time) float64 {
	return float64(t.UnixNano()) / 1e9
}
