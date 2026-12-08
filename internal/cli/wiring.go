package cli

import (
	"acmon/internal/application"
	"acmon/internal/config"
	"acmon/internal/domain/dsp"
	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/supply"
	"acmon/internal/domain/vmid"
	"acmon/internal/domain/voltage"
	"acmon/internal/infrastructure/alsa"
	"acmon/internal/infrastructure/mcp3208"
)

// 設定（config.Config）から各層の部品の設定への写像。部品の組み立て（run.go）から切り離して、
// 取り違えをテストで確かめられるようにしておく。

// 入力の値域。振り切れ（値域の端から 2% の内側）と信号の有無の判定に使う。
var (
	// spiRange は MCP3208 のカウントの値域。HAT の ZMPT 系統は OP アンプが GND から約 25 mV（約 34 カウント）で
	// 先に飽和するが、それも端から 2%（40 カウント以下）の内側に入る。
	spiRange = dsp.Range{Min: 0, Max: mcp3208.FullScale - 1}
	// pcmRange は arecord の PCM を正規化した値域。
	pcmRange = dsp.Range{Min: -1, Max: 1}
)

// voltageSettings は ZMPT 系統の解析の設定を、選んだ入力元（-zmpt-source）のサンプルレート・校正係数・値域で作る。
func voltageSettings(cfg *config.Config) voltage.Settings {
	input := spiRange
	if cfg.ZmptOnI2S() {
		input = pcmRange
	}

	return voltage.Settings{
		SampleRate:  float64(cfg.ZmptSampleRate()),
		Window:      cfg.ZmptWindow,
		Calibration: cfg.ZmptCal(),
		Thresholds: voltage.Thresholds{
			Sag:          cfg.SagVolts,
			Swell:        cfg.SwellVolts,
			Interruption: cfg.InterruptionVolts,
			Hysteresis:   cfg.EventHystV,
		},
		Input:     input,
		MinSignal: cfg.SignalMin,
	}
}

// supplySettings は 5V 監視の設定を作る。1 カウントあたりの 5V は VREF / 4096 × 分圧比、窓は約 1 秒。
func supplySettings(cfg *config.Config) supply.Settings {
	return supply.Settings{
		VoltsPerCount: cfg.ADCVref / mcp3208.FullScale * cfg.SupplyDivider,
		MinVolts:      cfg.SupplyMinVolts,
		Window:        application.SupplySampleRate,
	}
}

// vmidSettings は VMID の監視の設定を作る。1 カウントあたりの電圧は VREF / 4096、窓は約 1 秒。
func vmidSettings(cfg *config.Config) vmid.Settings {
	return vmid.Settings{
		VoltsPerCount: cfg.ADCVref / mcp3208.FullScale,
		Window:        application.VMIDSampleRate,
	}
}

// spectrumSettings はサウンドカードのスペクトル解析の設定を作る（L ch の 9VAC 系統と、-zmpt-spectrum のときの
// R ch の ZMPT 系統で共通）。
func spectrumSettings(cfg *config.Config) spectrum.Settings {
	return spectrum.Settings{
		SampleRate:    cfg.AudioRate,
		BlockSize:     cfg.FFTSize,
		TransientK:    cfg.TransientK,
		FlickerWindow: cfg.PstWindow,
		FlickerGain:   cfg.PstGain,
		Input:         pcmRange,
		MinSignal:     cfg.SignalMin,
	}
}

// adcSettings は MCP3208 のサンプリングの設定を作る。
func adcSettings(cfg *config.Config) application.ADCSettings {
	return application.ADCSettings{
		VoltageChannel: cfg.ADCChannel,
		VoltageRate:    cfg.ZmptRate,
		SupplyChannel:  cfg.SupplyChannel,
		VMIDChannel:    cfg.VMIDChannel,
	}
}

// soundcardSettings はサウンドカードの取り込みの設定を作る（L をスペクトル解析、R を ZMPT 系統に）。
func soundcardSettings(cfg *config.Config) application.SoundcardSettings {
	return application.SoundcardSettings{
		SampleRate:      cfg.AudioRate,
		BlockFrames:     cfg.FFTSize,
		SpectrumChannel: config.SpectrumChannel,
		VoltageChannel:  config.I2SZmptChannel,
	}
}

// recorderOptions は arecord の取り込み設定を作る。
func recorderOptions(cfg *config.Config) alsa.Options {
	return alsa.Options{
		Device:   cfg.AudioDevice,
		Format:   alsa.Format(cfg.AudioFormat),
		Rate:     cfg.AudioRate,
		Channels: cfg.AudioChannels,
	}
}
