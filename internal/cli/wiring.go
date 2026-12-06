package cli

import (
	"acmon/internal/application"
	"acmon/internal/config"
	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/supply"
	"acmon/internal/domain/voltage"
	"acmon/internal/infrastructure/alsa"
	"acmon/internal/infrastructure/mcp3208"
)

// 設定（config.Config）から各層の部品の設定への写像。部品の組み立て（run.go）から切り離して、
// 取り違えをテストで確かめられるようにしておく。

// voltageSettings は ZMPT 系統の解析の設定を、選んだ入力元（-zmpt-source）のサンプルレートと校正係数で作る。
func voltageSettings(cfg *config.Config) voltage.Settings {
	return voltage.Settings{
		SampleRate:  float64(cfg.ZmptSampleRate()),
		Window:      cfg.ZmptWindow,
		Calibration: cfg.ZmptCal(),
		Thresholds: voltage.Thresholds{
			Sag:        cfg.SagVolts,
			Swell:      cfg.SwellVolts,
			Hysteresis: cfg.EventHystV,
		},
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

// spectrumSettings はサウンドカード系統のスペクトル解析の設定を作る。
func spectrumSettings(cfg *config.Config) spectrum.Settings {
	return spectrum.Settings{
		SampleRate:    cfg.AudioRate,
		BlockSize:     cfg.FFTSize,
		TransientK:    cfg.TransientK,
		FlickerWindow: cfg.PstWindow,
		FlickerGain:   cfg.PstGain,
	}
}

// adcSettings は MCP3208 のサンプリングの設定を作る。
func adcSettings(cfg *config.Config) application.ADCSettings {
	return application.ADCSettings{
		VoltageChannel: cfg.ADCChannel,
		VoltageRate:    cfg.ZmptRate,
		SupplyChannel:  cfg.SupplyChannel,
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
