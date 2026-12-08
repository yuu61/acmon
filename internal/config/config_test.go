package config

import (
	"errors"
	"testing"
	"time"
)

// validConfig は既定値相当の正しい設定を返す（各ケースで 1 項目ずつ崩す）。
func validConfig() *Config {
	return &Config{
		EnableZMPT:        true,
		EnableSoundcard:   true,
		ZmptSource:        ZmptSourceSPI,
		ZmptRate:          8000,
		ZmptWindow:        200 * time.Millisecond,
		AudioRate:         48000,
		ADCChannel:        0,
		AudioChannels:     1,
		AudioFormat:       AudioFormatS32,
		FFTSize:           9600,
		SignalMin:         0.05,
		SagVolts:          95,
		InterruptionVolts: 10,
		SupplyChannel:     ChannelDisabled,
		SupplyDivider:     2,
		VMIDChannel:       ChannelDisabled,
		ADCVref:           3,
	}
}

// TestValidate はフラグの組み合わせの検査を検証する。
func TestValidate(t *testing.T) {
	t.Parallel()

	cases := []validateCase{
		{name: "defaults", mod: func(*Config) {}, ok: true},
		{name: "bad source", mod: func(c *Config) { c.ZmptSource = "usb" }},
		{name: "3 channels", mod: func(c *Config) { c.AudioChannels = 3 }},
		{name: "zmpt rate 0", mod: func(c *Config) { c.ZmptRate = 0 }},
		{name: "zmpt rate 0 ignored with i2s", mod: func(c *Config) {
			c.ZmptSource, c.AudioChannels, c.ZmptRate = ZmptSourceI2S, 2, 0
		}, ok: true},
		{name: "i2s needs 2ch", mod: func(c *Config) { c.ZmptSource = ZmptSourceI2S }},
		{name: "i2s ok", mod: func(c *Config) { c.ZmptSource, c.AudioChannels = ZmptSourceI2S, 2 }, ok: true},
		{name: "i2s needs S32_LE", mod: func(c *Config) {
			c.ZmptSource, c.AudioChannels, c.AudioFormat = ZmptSourceI2S, 2, AudioFormatS16
		}},
		{name: "i2s needs soundcard", mod: func(c *Config) {
			c.ZmptSource, c.AudioChannels, c.EnableSoundcard = ZmptSourceI2S, 2, false
		}},
		{name: "i2s ignored when zmpt off", mod: func(c *Config) {
			c.ZmptSource, c.EnableZMPT = ZmptSourceI2S, false
		}, ok: true},
		{name: "supply ch7", mod: func(c *Config) { c.SupplyChannel = 7 }, ok: true},
		{name: "supply ch8", mod: func(c *Config) { c.SupplyChannel = 8 }},
		{name: "supply on zmpt ch", mod: func(c *Config) { c.SupplyChannel = 0 }},
		{name: "supply ch0 with i2s zmpt", mod: func(c *Config) {
			c.ZmptSource, c.AudioChannels, c.SupplyChannel = ZmptSourceI2S, 2, 0
		}, ok: true},
		{name: "supply bad divider", mod: func(c *Config) { c.SupplyChannel, c.SupplyDivider = 7, 0 }},
		{name: "vmid ch1 with supply ch7", mod: func(c *Config) { c.SupplyChannel, c.VMIDChannel = 7, 1 }, ok: true},
		{name: "vmid ch-2", mod: func(c *Config) { c.VMIDChannel = -2 }},
		{name: "vmid on zmpt ch", mod: func(c *Config) { c.VMIDChannel = 0 }},
		{name: "vmid on supply ch", mod: func(c *Config) { c.SupplyChannel, c.VMIDChannel = 7, 7 }},
		{name: "vmid bad vref", mod: func(c *Config) { c.VMIDChannel, c.ADCVref = 1, 0 }},
		{name: "vmid ch0 with i2s zmpt", mod: func(c *Config) {
			c.ZmptSource, c.AudioChannels, c.VMIDChannel = ZmptSourceI2S, 2, 0
		}, ok: true},
		{
			name: "divider ignored without supply",
			mod:  func(c *Config) { c.VMIDChannel, c.SupplyDivider = 1, 0 },
			ok:   true,
		},
	}

	checkValidate(t, cases)
}

// TestValidateInterruption は停電のしきい値が 0 以上でサグのしきい値より下であることの検査を検証する。
func TestValidateInterruption(t *testing.T) {
	t.Parallel()

	checkValidate(t, []validateCase{
		{name: "interruption 0", mod: func(c *Config) { c.InterruptionVolts = 0 }, ok: true},
		{name: "interruption negative", mod: func(c *Config) { c.InterruptionVolts = -1 }},
		{name: "interruption at sag", mod: func(c *Config) { c.InterruptionVolts = 95 }},
		{name: "interruption ignored when zmpt off", mod: func(c *Config) {
			c.EnableZMPT, c.InterruptionVolts = false, 95
		}, ok: true},
	})
}

// TestADCEnabled は MCP3208 を読む条件（ZMPT 系統を SPI で読むか、5V・VMID のどちらかを監視する）を検証する。
func TestADCEnabled(t *testing.T) {
	t.Parallel()

	cases := []struct {
		name string
		mod  func(c *Config)
		want bool
	}{
		{name: "zmpt spi", mod: func(*Config) {}, want: true},
		{name: "zmpt i2s", mod: func(c *Config) { c.ZmptSource = ZmptSourceI2S }},
		{
			name: "zmpt i2s + supply",
			mod:  func(c *Config) { c.ZmptSource, c.SupplyChannel = ZmptSourceI2S, 7 },
			want: true,
		},
		{name: "zmpt off + vmid", mod: func(c *Config) { c.EnableZMPT, c.VMIDChannel = false, 1 }, want: true},
	}

	for _, tc := range cases {
		c := validConfig()
		tc.mod(c)

		if got := c.ADCEnabled(); got != tc.want {
			t.Errorf("%s: ADCEnabled = %t, want %t", tc.name, got, tc.want)
		}
	}
}

// TestValidateAnalysis は解析の設定（FFT のブロック長・信号ありの最小振幅・ZMPT 系統のスペクトル）の検査を検証する。
// FFT のブロック長は bin 幅（-audio-rate / -fft-size）が 10 Hz を割り切るものに限る。
func TestValidateAnalysis(t *testing.T) {
	t.Parallel()

	checkValidate(t, []validateCase{
		{name: "fft 4800", mod: func(c *Config) { c.FFTSize = 4800 }, ok: true},
		{name: "fft 8192 off-bin", mod: func(c *Config) { c.FFTSize = 8192 }},
		{name: "fft 0", mod: func(c *Config) { c.FFTSize = 0 }},
		{name: "fft 8820 at 44.1k", mod: func(c *Config) { c.AudioRate, c.FFTSize = 44100, 8820 }, ok: true},
		{name: "fft 9600 at 44.1k", mod: func(c *Config) { c.AudioRate = 44100 }},
		{name: "audio rate 0", mod: func(c *Config) { c.AudioRate, c.ZmptRate = 0, 8000 }},
		{name: "fft ignored when soundcard off", mod: func(c *Config) {
			c.EnableSoundcard, c.FFTSize = false, 8192
		}, ok: true},
		{name: "zmpt window 50ms", mod: func(c *Config) { c.ZmptWindow = 50 * time.Millisecond }, ok: true},
		{name: "zmpt window 40ms", mod: func(c *Config) { c.ZmptWindow = 40 * time.Millisecond }},
		{name: "zmpt window ignored when zmpt off", mod: func(c *Config) {
			c.EnableZMPT, c.ZmptWindow = false, 0
		}, ok: true},
		{name: "signal-min 0", mod: func(c *Config) { c.SignalMin = 0 }, ok: true},
		{name: "signal-min 1", mod: func(c *Config) { c.SignalMin = 1 }},
		{name: "signal-min negative", mod: func(c *Config) { c.SignalMin = -0.1 }},
		{name: "zmpt-spectrum with i2s", mod: func(c *Config) {
			c.ZmptSource, c.AudioChannels, c.ZmptSpectrum = ZmptSourceI2S, 2, true
		}, ok: true},
		{name: "zmpt-spectrum needs i2s", mod: func(c *Config) { c.ZmptSpectrum = true }},
		{name: "zmpt-spectrum needs zmpt", mod: func(c *Config) {
			c.ZmptSource, c.AudioChannels, c.ZmptSpectrum, c.EnableZMPT = ZmptSourceI2S, 2, true, false
		}},
	})
}

// validateCase は既定の設定を mod で 1 項目崩したときに、検査を通るか（ok）。
type validateCase struct {
	name string
	mod  func(c *Config)
	ok   bool
}

// checkValidate は各ケースの検査の結果を確かめる。
func checkValidate(t *testing.T, cases []validateCase) {
	t.Helper()

	for _, tc := range cases {
		c := validConfig()
		tc.mod(c)

		err := c.Validate()
		if tc.ok && err != nil {
			t.Errorf("%s: unexpected error %v", tc.name, err)
		}

		if !tc.ok && !errors.Is(err, errConfig) {
			t.Errorf("%s: err = %v, want errConfig", tc.name, err)
		}
	}
}

// TestZmptCal は入力元ごとに校正係数とそのフラグ名、サンプルレートを選ぶことを検証する。
func TestZmptCal(t *testing.T) {
	t.Parallel()

	c := &Config{
		ZmptSource:           ZmptSourceSPI,
		ZmptCalVoltsPerCount: 0.07,
		ZmptI2SCal:           186,
		ZmptRate:             8000,
		AudioRate:            48000,
	}
	if c.ZmptCal() != 0.07 || c.ZmptCalFlag() != "-zmpt-cal" || c.ZmptSampleRate() != 8000 {
		t.Errorf("spi: cal=%v flag=%s rate=%d", c.ZmptCal(), c.ZmptCalFlag(), c.ZmptSampleRate())
	}

	c.ZmptSource = ZmptSourceI2S
	if c.ZmptCal() != 186 || c.ZmptCalFlag() != "-zmpt-i2s-cal" || c.ZmptSampleRate() != 48000 {
		t.Errorf("i2s: cal=%v flag=%s rate=%d", c.ZmptCal(), c.ZmptCalFlag(), c.ZmptSampleRate())
	}
}
