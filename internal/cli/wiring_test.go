package cli

import (
	"testing"
	"time"

	"acmon/internal/application"
	"acmon/internal/config"
	"acmon/internal/domain/dsp"
	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/voltage"
	"acmon/internal/infrastructure/alsa"
	"acmon/internal/infrastructure/memstore"
	"acmon/internal/testkit"
)

// wiringConfig は項目ごとに違う値を入れた設定を返す（写像での取り違えを見分けるため）。
func wiringConfig() *config.Config {
	return &config.Config{
		EnableZMPT:           true,
		EnableSoundcard:      true,
		ZmptSource:           config.ZmptSourceSPI,
		ZmptRate:             8000,
		ZmptWindow:           200 * time.Millisecond,
		ZmptCalVoltsPerCount: 0.07,
		ZmptI2SCal:           186,
		SagVolts:             95,
		SwellVolts:           107,
		InterruptionVolts:    9,
		EventHystV:           1.5,
		ADCChannel:           2,
		ADCVref:              3.0,
		SupplyChannel:        7,
		SupplyDivider:        2,
		SupplyMinVolts:       4.8,
		VMIDChannel:          1,
		AudioDevice:          audioDevice,
		AudioFormat:          config.AudioFormatS32,
		AudioRate:            48000,
		AudioChannels:        2,
		FFTSize:              9600,
		TransientK:           1.6,
		PstWindow:            10 * time.Second,
		PstGain:              50,
		SignalMin:            0.04,
	}
}

// TestVoltageSettings は入力元ごとのサンプルレート・校正係数・値域（SPI は 0〜4095 カウント、I2S は -1〜1）と、
// サグ/スウェル/停電のしきい値・信号ありの最小振幅の写像を検証する。
func TestVoltageSettings(t *testing.T) {
	t.Parallel()

	cfg := wiringConfig()
	thresholds := voltage.Thresholds{Sag: 95, Swell: 107, Interruption: 9, Hysteresis: 1.5}

	spi := voltage.Settings{
		SampleRate:  8000,
		Window:      200 * time.Millisecond,
		Calibration: 0.07,
		Thresholds:  thresholds,
		Input:       dsp.Range{Min: 0, Max: 4095},
		MinSignal:   0.04,
	}
	if got := voltageSettings(cfg); got != spi {
		t.Errorf("spi:\n got %+v\nwant %+v", got, spi)
	}

	cfg.ZmptSource = config.ZmptSourceI2S
	i2s := voltage.Settings{
		SampleRate:  48000,
		Window:      200 * time.Millisecond,
		Calibration: 186,
		Thresholds:  thresholds,
		Input:       dsp.Range{Min: -1, Max: 1},
		MinSignal:   0.04,
	}

	if got := voltageSettings(cfg); got != i2s {
		t.Errorf("i2s:\n got %+v\nwant %+v", got, i2s)
	}
}

// TestSupplySettings は 1 カウントあたりの 5V（VREF / 4096 × 分圧比）・しきい値・窓（約 1 秒）の写像を検証する。
func TestSupplySettings(t *testing.T) {
	t.Parallel()

	got := supplySettings(wiringConfig())

	testkit.Approx(t, "volts per count", got.VoltsPerCount, 3.0/4096*2, 1e-12)
	testkit.Approx(t, "min volts", got.MinVolts, 4.8, 0)

	if got.Window != application.SupplySampleRate {
		t.Errorf("window = %d, want %d", got.Window, application.SupplySampleRate)
	}
}

// TestVMIDSettings は 1 カウントあたりの電圧（VREF / 4096）と窓（約 1 秒）の写像を検証する。
func TestVMIDSettings(t *testing.T) {
	t.Parallel()

	got := vmidSettings(wiringConfig())

	testkit.Approx(t, "volts per count", got.VoltsPerCount, 3.0/4096, 1e-12)

	if got.Window != application.VMIDSampleRate {
		t.Errorf("window = %d, want %d", got.Window, application.VMIDSampleRate)
	}
}

// TestSamplerSettings はスペクトル解析・ADC・サウンドカード・arecord の設定の写像を検証する。
func TestSamplerSettings(t *testing.T) {
	t.Parallel()

	cfg := wiringConfig()

	wantSpectrum := spectrum.Settings{
		SampleRate:    48000,
		BlockSize:     9600,
		TransientK:    1.6,
		FlickerWindow: 10 * time.Second,
		FlickerGain:   50,
		Input:         dsp.Range{Min: -1, Max: 1},
		MinSignal:     0.04,
	}
	if got := spectrumSettings(cfg); got != wantSpectrum {
		t.Errorf("spectrum:\n got %+v\nwant %+v", got, wantSpectrum)
	}

	wantADC := application.ADCSettings{VoltageChannel: 2, VoltageRate: 8000, SupplyChannel: 7, VMIDChannel: 1}
	if got := adcSettings(cfg); got != wantADC {
		t.Errorf("adc: got %+v, want %+v", got, wantADC)
	}

	wantSoundcard := application.SoundcardSettings{
		SampleRate:      48000,
		BlockFrames:     9600,
		SpectrumChannel: 0,
		VoltageChannel:  1,
	}
	if got := soundcardSettings(cfg); got != wantSoundcard {
		t.Errorf("soundcard: got %+v, want %+v", got, wantSoundcard)
	}

	wantRecorder := alsa.Options{Device: audioDevice, Format: alsa.S32LE, Rate: 48000, Channels: 2}
	if got := recorderOptions(cfg); got != wantRecorder {
		t.Errorf("recorder: got %+v, want %+v", got, wantRecorder)
	}
}

// TestNewVoltageServices は ZMPT 系統の解析を、選んだ入力元のサンプラ側にだけ渡すことを検証する。
func TestNewVoltageServices(t *testing.T) {
	t.Parallel()

	cases := []struct {
		name     string
		source   string
		enabled  bool
		spi, i2s bool
	}{
		{name: "spi", source: config.ZmptSourceSPI, enabled: true, spi: true},
		{name: "i2s", source: config.ZmptSourceI2S, enabled: true, i2s: true},
		{name: "disabled", source: config.ZmptSourceSPI},
	}

	for _, tc := range cases {
		cfg := wiringConfig()
		cfg.ZmptSource, cfg.EnableZMPT = tc.source, tc.enabled

		var out memstore.Latest[voltage.Snapshot]

		spi, i2s := newVoltageServices(cfg, &out)
		if (spi != nil) != tc.spi || (i2s != nil) != tc.i2s {
			t.Errorf("%s: spi=%t i2s=%t, want %t/%t", tc.name, spi != nil, i2s != nil, tc.spi, tc.i2s)
		}
	}
}
