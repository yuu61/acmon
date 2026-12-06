// Package acmon は ZMPT101B+MCP3208 電圧フロントエンドと USB サウンドカードの
// スペクトル・フロントエンドから電力品質メトリクスを収集し、Prometheus 形式で公開する。
package acmon

import (
	"errors"
	"flag"
	"fmt"
	"time"
)

// ZMPT 系統の入力元（-zmpt-source）。
const (
	ZmptSourceSPI = "spi" // MCP3208 を SPI で読む（既定）
	ZmptSourceI2S = "i2s" // PCM1808 の R ch（HAT の JP1 を 2-3 にしたとき）を arecord で読む
)

// 設定値の範囲。
const (
	mcp3208Channels   = 8 // MCP3208 のチャンネル数
	maxAudioChannels  = 2 // arecord で取り込むチャンネル数の上限（L/R）
	i2sZmptChannel    = 1 // ZMPT を I2S で取るときのチャンネル（0 始まり、1 = R）
	spectrumChannel   = 0 // スペクトル解析に使うチャンネル（0 = L）
	supplyDisabledCh  = -1
	defaultSupplyMinV = 4.8
)

// errConfig はフラグの組み合わせが不正なときのエラー。
var errConfig = errors.New("invalid flags")

// Config は実行時設定。flag で上書きする。
type Config struct {
	Listen               string
	AudioFormat          string
	SPIPort              string
	AudioDevice          string
	ZmptSource           string
	SagVolts             float64
	FFTSize              int
	ZmptWindow           time.Duration
	ZmptCalVoltsPerCount float64
	ZmptI2SCal           float64
	ADCChannel           int
	SwellVolts           float64
	EventHystV           float64
	PstGain              float64
	SPIHz                int
	AudioRate            int
	AudioChannels        int
	PstWindow            time.Duration
	ZmptRate             int
	TransientK           float64
	SupplyChannel        int
	SupplyDivider        float64
	SupplyMinVolts       float64
	ADCVref              float64
	EnableZMPT           bool
	EnableSoundcard      bool
}

// ParseFlags はコマンドライン引数を解釈し、確定した Config を返す。起動時に main から一度だけ呼ぶ。
// フラグの組み合わせの検査は Validate で行う。
func ParseFlags() *Config {
	c := &Config{}
	flag.StringVar(&c.Listen, "listen", ":9100", "HTTP listen address for /metrics")

	windowMs := c.zmptFlags()
	pstMs := c.soundcardFlags()
	c.supplyFlags()

	flag.Parse() //nolint:revive // deep-exit: 設定集約関数なので main 同様に flag.Parse をここで呼ぶ

	c.ZmptWindow = time.Duration(*windowMs) * time.Millisecond
	c.PstWindow = time.Duration(*pstMs) * time.Millisecond

	return c
}

// Validate はフラグの組み合わせを検査する。起動時に ParseFlags の直後に呼ぶ。
func (c *Config) Validate() error {
	if c.AudioChannels < 1 || c.AudioChannels > maxAudioChannels {
		return fmt.Errorf("%w: -audio-channels は 1 か 2（%d）", errConfig, c.AudioChannels)
	}

	if c.EnableZMPT && c.zmptRate() <= 0 {
		return fmt.Errorf("%w: ZMPT 系統のサンプルレートは正の値（%d）", errConfig, c.zmptRate())
	}

	if err := c.validateZmpt(); err != nil {
		return err
	}

	return c.validateSupply()
}

// ZmptOnSPI は ZMPT 系統を MCP3208（SPI）で読むとき true。
func (c *Config) ZmptOnSPI() bool {
	return c.EnableZMPT && c.ZmptSource == ZmptSourceSPI
}

// ZmptOnI2S は ZMPT 系統を PCM1808 の R ch（arecord）で読むとき true。
func (c *Config) ZmptOnI2S() bool {
	return c.EnableZMPT && c.ZmptSource == ZmptSourceI2S
}

// SupplyEnabled は Pi の 5V 監視を行うとき true。
func (c *Config) SupplyEnabled() bool {
	return c.SupplyChannel != supplyDisabledCh
}

// ZmptCal は選択中の入力元の校正係数（RMS 1 単位あたりの系統電圧 [V]）を返す。0 以下は未校正。
func (c *Config) ZmptCal() float64 {
	if c.ZmptSource == ZmptSourceI2S {
		return c.ZmptI2SCal
	}

	return c.ZmptCalVoltsPerCount
}

// ZmptCalFlag は選択中の入力元の校正係数のフラグ名を返す（警告表示用）。
func (c *Config) ZmptCalFlag() string {
	if c.ZmptSource == ZmptSourceI2S {
		return "-zmpt-i2s-cal"
	}

	return "-zmpt-cal"
}

// zmptFlags は ZMPT 系統と MCP3208（SPI）のフラグを登録し、解析窓[ms]のフラグを返す。
func (c *Config) zmptFlags() *int {
	flag.BoolVar(&c.EnableZMPT, "enable-zmpt", true, "enable ZMPT101B voltage front-end")
	flag.StringVar(
		&c.ZmptSource,
		"zmpt-source",
		ZmptSourceSPI,
		"ZMPT input: spi (MCP3208) | i2s (PCM1808 right channel, HAT JP1 = 2-3)",
	)
	flag.StringVar(&c.SPIPort, "spi-port", "", "SPI port (empty=first, or /dev/spidev0.0)")
	flag.IntVar(&c.SPIHz, "spi-hz", 1_000_000, "SPI clock [Hz]")
	flag.IntVar(&c.ADCChannel, "adc-channel", 0, "MCP3208 channel 0..7 of the ZMPT signal")
	flag.IntVar(&c.ZmptRate, "zmpt-rate", 8000, "ZMPT target sample rate with -zmpt-source spi [SPS]")
	flag.Float64Var(&c.ADCVref, "adc-vref", 3.0, "MCP3208 VREF [V] (used by the supply monitor)")

	windowMs := flag.Int("zmpt-window-ms", 200, "ZMPT analysis window [ms]")

	flag.Float64Var(
		&c.ZmptCalVoltsPerCount,
		"zmpt-cal",
		0.0,
		"calibration for -zmpt-source spi: line volts per RMS ADC count (must be set, see README)",
	)
	flag.Float64Var(
		&c.ZmptI2SCal,
		"zmpt-i2s-cal",
		0.0,
		"calibration for -zmpt-source i2s: line volts per RMS full-scale unit (must be set, see README)",
	)
	flag.Float64Var(&c.SagVolts, "sag-volts", 95.0, "sag threshold [V]")
	flag.Float64Var(&c.SwellVolts, "swell-volts", 107.0, "swell threshold [V]")
	flag.Float64Var(&c.EventHystV, "event-hyst", 1.0, "sag/swell recovery hysteresis [V]")

	return windowMs
}

// soundcardFlags はサウンドカード（ALSA）系統のフラグを登録し、フリッカ評価窓[ms]のフラグを返す。
func (c *Config) soundcardFlags() *int {
	flag.BoolVar(&c.EnableSoundcard, "enable-soundcard", true, "enable USB-soundcard / PCM1808 spectral front-end")
	flag.StringVar(&c.AudioDevice, "audio-device", "default", "arecord -D device")
	flag.IntVar(&c.AudioRate, "audio-rate", 48000, "audio sample rate [Hz]")
	flag.StringVar(&c.AudioFormat, "audio-format", "S32_LE", "audio format: S32_LE|S16_LE")
	flag.IntVar(
		&c.AudioChannels,
		"audio-channels",
		1,
		"arecord -c: 1, or 2 (left = spectrum, right = ZMPT with -zmpt-source i2s)",
	)
	flag.IntVar(&c.FFTSize, "fft-size", 8192, "FFT size (power of two)")
	flag.Float64Var(&c.TransientK, "transient-k", 1.6, "transient threshold as multiple of expected peak")

	pstMs := flag.Int("pst-window-ms", 10000, "flicker (Pst) evaluation window [ms]")

	flag.Float64Var(&c.PstGain, "pst-gain", 50.0, "scale factor for simplified flicker indicator")

	return pstMs
}

// supplyFlags は Pi の 5V 監視（MCP3208 の 1 チャンネル）のフラグを登録する。
func (c *Config) supplyFlags() {
	flag.IntVar(
		&c.SupplyChannel,
		"supply-channel",
		supplyDisabledCh,
		"MCP3208 channel of the Pi 5V monitor (HAT: 7, -1 = disabled)",
	)
	flag.Float64Var(&c.SupplyDivider, "supply-divider", 2.0, "5V monitor divider ratio (supply volts / ADC volts)")
	flag.Float64Var(
		&c.SupplyMinVolts,
		"supply-min-volts",
		defaultSupplyMinV,
		"5V monitor undervoltage threshold [V]",
	)
}

func (c *Config) validateZmpt() error {
	switch c.ZmptSource {
	case ZmptSourceSPI, ZmptSourceI2S:
	default:
		return fmt.Errorf("%w: -zmpt-source は spi か i2s（%q）", errConfig, c.ZmptSource)
	}

	if !c.ZmptOnI2S() {
		return nil
	}

	if !c.EnableSoundcard {
		return fmt.Errorf("%w: -zmpt-source i2s には -enable-soundcard が必要", errConfig)
	}

	if c.AudioChannels <= i2sZmptChannel {
		return fmt.Errorf("%w: -zmpt-source i2s には -audio-channels 2 が必要", errConfig)
	}

	// Pi の I2S は S32_LE 以外だとフレーム長が PCM1808（64BCK）と合わず、R ch がずれる
	if c.AudioFormat != formatS32 {
		return fmt.Errorf("%w: -zmpt-source i2s には -audio-format S32_LE が必要", errConfig)
	}

	return nil
}

func (c *Config) validateSupply() error {
	if c.SupplyChannel == supplyDisabledCh {
		return nil
	}

	if c.SupplyChannel < 0 || c.SupplyChannel >= mcp3208Channels {
		return fmt.Errorf("%w: -supply-channel は -1 か 0..7（%d）", errConfig, c.SupplyChannel)
	}

	if c.ZmptOnSPI() && c.SupplyChannel == c.ADCChannel {
		return fmt.Errorf("%w: -supply-channel が -adc-channel と同じ（%d）", errConfig, c.SupplyChannel)
	}

	if c.SupplyDivider <= 0 || c.ADCVref <= 0 {
		return fmt.Errorf("%w: -supply-divider と -adc-vref は正の値", errConfig)
	}

	return nil
}

// zmptRate は ZMPT 系統のサンプルレート[SPS]を返す。
func (c *Config) zmptRate() int {
	if c.ZmptSource == ZmptSourceI2S {
		return c.AudioRate
	}

	return c.ZmptRate
}
