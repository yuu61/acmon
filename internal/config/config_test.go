package config

import (
	"errors"
	"testing"
)

// validConfig は既定値相当の正しい設定を返す（各ケースで 1 項目ずつ崩す）。
func validConfig() *Config {
	return &Config{
		EnableZMPT:      true,
		EnableSoundcard: true,
		ZmptSource:      ZmptSourceSPI,
		ZmptRate:        8000,
		AudioRate:       48000,
		ADCChannel:      0,
		AudioChannels:   1,
		AudioFormat:     AudioFormatS32,
		SupplyChannel:   SupplyDisabled,
		SupplyDivider:   2,
		ADCVref:         3,
	}
}

// TestValidate はフラグの組み合わせの検査を検証する。
func TestValidate(t *testing.T) {
	t.Parallel()

	cases := []struct {
		name string
		mod  func(c *Config)
		ok   bool
	}{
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
	}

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
