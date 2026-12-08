package cli

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"time"

	"acmon/internal/config"
)

// ErrUsage はコマンドライン引数を解釈できなかったことを表す（理由と使い方は表示済み）。
var ErrUsage = errors.New("usage error")

// フラグの既定値。
const (
	defaultSupplyMinVolts = 4.8  // -supply-min-volts[V]
	defaultFFTSize        = 9600 // -fft-size（48 kHz で 0.2 秒、bin 5 Hz。IEC 61000-4-7 の窓と同じ長さ）
	// defaultInterruptionVolts は -interruption-volts[V]。IEC 61000-4-30 で中断のしきい値によく使う公称電圧の 10%
	// （AC100V で 10 V）。停電中に残る誘導などの大きさは実機で確かめる。
	defaultInterruptionVolts = 10.0
	// defaultSignalMin は -signal-min（フルスケール振幅に対する比）。HAT では 100 V のときの振幅が ZMPT 系統で
	// 約 0.7、9VAC 系統で約 0.56 なので、系統で約 7〜9 V にあたる。停電時に残る誘導などの大きさは実機で確かめる。
	defaultSignalMin = 0.05
)

// parseFlags はコマンドライン引数 args（args[0] はプログラム名）を解釈し、確定した Config を返す。
// 解釈の失敗と使い方（-h）は out に表示する。-h なら flag.ErrHelp、解釈できなければ ErrUsage を包んで返す。
// フラグの組み合わせの検査は config.Config.Validate で行う。
func parseFlags(args []string, out io.Writer) (*config.Config, error) {
	fs := flag.NewFlagSet(args[0], flag.ContinueOnError)
	fs.SetOutput(out)

	c := &config.Config{}
	fs.StringVar(&c.Listen, "listen", ":9100", "HTTP listen address for /metrics")
	fs.Float64Var(
		&c.SignalMin,
		"signal-min",
		defaultSignalMin,
		"minimum signal amplitude as a fraction of the input full scale; below it (e.g. an outage) "+
			"frequency, crest factor, THD, harmonics and flicker are not reported and transients are not counted",
	)

	windowMs := zmptFlags(fs, c)
	pstMs := soundcardFlags(fs, c)
	supplyFlags(fs, c)

	if err := fs.Parse(args[1:]); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil, fmt.Errorf("flags: %w", err)
		}

		return nil, fmt.Errorf("%w: %w", ErrUsage, err)
	}

	c.ZmptWindow = time.Duration(*windowMs) * time.Millisecond
	c.PstWindow = time.Duration(*pstMs) * time.Millisecond

	return c, nil
}

// zmptFlags は ZMPT 系統と MCP3208（SPI）のフラグを登録し、解析窓[ms]のフラグを返す。
func zmptFlags(fs *flag.FlagSet, c *config.Config) *int {
	fs.BoolVar(&c.EnableZMPT, "enable-zmpt", true, "enable ZMPT101B voltage front-end")
	fs.StringVar(
		&c.ZmptSource,
		"zmpt-source",
		config.ZmptSourceSPI,
		"ZMPT input: spi (MCP3208) | i2s (PCM1808 right channel, HAT JP1 = 2-3)",
	)
	fs.StringVar(&c.SPIPort, "spi-port", "", "SPI port (empty=first, or /dev/spidev0.0)")
	fs.IntVar(&c.SPIHz, "spi-hz", 1_000_000, "SPI clock [Hz]")
	fs.IntVar(&c.ADCChannel, "adc-channel", 0, "MCP3208 channel 0..7 of the ZMPT signal")
	fs.IntVar(&c.ZmptRate, "zmpt-rate", 8000, "ZMPT target sample rate with -zmpt-source spi [SPS]")
	fs.Float64Var(&c.ADCVref, "adc-vref", 3.0, "MCP3208 VREF [V] (converts the 5V and VMID monitors to volts)")

	windowMs := fs.Int("zmpt-window-ms", 200, "ZMPT analysis window [ms]")

	fs.Float64Var(
		&c.ZmptCalVoltsPerCount,
		"zmpt-cal",
		0.0,
		"calibration for -zmpt-source spi: line volts per RMS ADC count (must be set, see README)",
	)
	fs.Float64Var(
		&c.ZmptI2SCal,
		"zmpt-i2s-cal",
		0.0,
		"calibration for -zmpt-source i2s: line volts per RMS full-scale unit (must be set, see README)",
	)
	fs.Float64Var(&c.SagVolts, "sag-volts", 95.0, "sag threshold [V]")
	fs.Float64Var(&c.SwellVolts, "swell-volts", 107.0, "swell threshold [V]")
	fs.Float64Var(
		&c.InterruptionVolts,
		"interruption-volts",
		defaultInterruptionVolts,
		"interruption (outage) threshold [V], below -sag-volts; an interruption is also counted as a sag",
	)
	fs.Float64Var(&c.EventHystV, "event-hyst", 1.0, "sag/swell/interruption recovery hysteresis [V]")

	return windowMs
}

// soundcardFlags はサウンドカード（ALSA）系統のフラグを登録し、フリッカ評価窓[ms]のフラグを返す。
func soundcardFlags(fs *flag.FlagSet, c *config.Config) *int {
	fs.BoolVar(&c.EnableSoundcard, "enable-soundcard", true, "enable USB-soundcard / PCM1808 spectral front-end")
	fs.StringVar(&c.AudioDevice, "audio-device", "default", "arecord -D device")
	fs.IntVar(&c.AudioRate, "audio-rate", 48000, "audio sample rate [Hz]")
	fs.StringVar(&c.AudioFormat, "audio-format", config.AudioFormatS32, "audio format: S32_LE|S16_LE")
	fs.IntVar(
		&c.AudioChannels,
		"audio-channels",
		1,
		"arecord -c: 1, or 2 (left = spectrum, right = ZMPT with -zmpt-source i2s)",
	)
	fs.IntVar(
		&c.FFTSize,
		"fft-size",
		defaultFFTSize,
		"FFT size; a multiple of -audio-rate/10 so 50/60 Hz and harmonics fall on bins (48 kHz: 4800, 9600)",
	)
	fs.Float64Var(&c.TransientK, "transient-k", 1.6, "transient threshold as multiple of expected peak")

	pstMs := fs.Int("pst-window-ms", 10000, "flicker (Pst) evaluation window [ms]")

	fs.Float64Var(&c.PstGain, "pst-gain", 50.0, "scale factor for simplified flicker indicator")
	fs.BoolVar(
		&c.ZmptSpectrum,
		"zmpt-spectrum",
		false,
		"also run the spectral analysis on the ZMPT waveform (needs -zmpt-source i2s; source=\"zmpt\")",
	)

	return pstMs
}

// supplyFlags は Pi の 5V 監視と VMID の監視（それぞれ MCP3208 の 1 チャンネル）のフラグを登録する。
func supplyFlags(fs *flag.FlagSet, c *config.Config) {
	fs.IntVar(
		&c.SupplyChannel,
		"supply-channel",
		config.ChannelDisabled,
		"MCP3208 channel of the Pi 5V monitor (HAT: 7, -1 = disabled)",
	)
	fs.Float64Var(&c.SupplyDivider, "supply-divider", 2.0, "5V monitor divider ratio (supply volts / ADC volts)")
	fs.Float64Var(
		&c.SupplyMinVolts,
		"supply-min-volts",
		defaultSupplyMinVolts,
		"5V monitor undervoltage threshold [V]",
	)
	fs.IntVar(
		&c.VMIDChannel,
		"vmid-channel",
		config.ChannelDisabled,
		"MCP3208 channel of the ZMPT front-end bias VMID monitor (HAT: 1, -1 = disabled)",
	)
}
