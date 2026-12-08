package cli

import (
	"bytes"
	"errors"
	"flag"
	"io"
	"strings"
	"testing"
	"time"

	"acmon/internal/config"
)

// テストで使う値。
const (
	progName    = "acmon"
	audioDevice = "hw:1"
)

// TestParseFlagsDefaults はフラグを何も渡さないときの既定値（外部契約）を検証する。
func TestParseFlagsDefaults(t *testing.T) {
	t.Parallel()

	got, err := parseFlags([]string{progName}, io.Discard)
	if err != nil {
		t.Fatal(err)
	}

	want := config.Config{
		Listen:            ":9100",
		SignalMin:         0.05,
		EnableZMPT:        true,
		ZmptSource:        config.ZmptSourceSPI,
		SPIHz:             1_000_000,
		ZmptRate:          8000,
		ADCVref:           3.0,
		ZmptWindow:        200 * time.Millisecond,
		SagVolts:          95,
		SwellVolts:        107,
		InterruptionVolts: 10,
		EventHystV:        1,
		EnableSoundcard:   true,
		AudioDevice:       "default",
		AudioRate:         48000,
		AudioFormat:       config.AudioFormatS32,
		AudioChannels:     1,
		FFTSize:           9600,
		TransientK:        1.6,
		PstWindow:         10 * time.Second,
		PstGain:           50,
		SupplyChannel:     config.ChannelDisabled,
		SupplyDivider:     2,
		SupplyMinVolts:    4.8,
		VMIDChannel:       config.ChannelDisabled,
	}
	if *got != want {
		t.Errorf("defaults:\n got %+v\nwant %+v", *got, want)
	}
}

// TestParseFlagsAll は全フラグに既定と違う値を渡し、それぞれが正しい項目に入ることを検証する。
func TestParseFlagsAll(t *testing.T) {
	t.Parallel()

	args := strings.Fields(
		`acmon -listen :1 -signal-min 0.5 -enable-zmpt=false -zmpt-source i2s -spi-port /dev/spidev0.1
		-spi-hz 2 -adc-channel 3 -zmpt-rate 4 -adc-vref 5 -zmpt-window-ms 6 -zmpt-cal 7 -zmpt-i2s-cal 8
		-sag-volts 9 -swell-volts 10 -interruption-volts 19 -event-hyst 11 -enable-soundcard=false
		-audio-device hw:1 -audio-rate 12 -audio-format S16_LE -audio-channels 2 -fft-size 13 -transient-k 14
		-pst-window-ms 15 -pst-gain 16 -zmpt-spectrum -supply-channel 7 -supply-divider 17 -supply-min-volts 18
		-vmid-channel 1`,
	)

	got, err := parseFlags(args, io.Discard)
	if err != nil {
		t.Fatal(err)
	}

	want := config.Config{
		Listen:               ":1",
		SignalMin:            0.5,
		ZmptSource:           config.ZmptSourceI2S,
		SPIPort:              "/dev/spidev0.1",
		SPIHz:                2,
		ADCChannel:           3,
		ZmptRate:             4,
		ADCVref:              5,
		ZmptWindow:           6 * time.Millisecond,
		ZmptCalVoltsPerCount: 7,
		ZmptI2SCal:           8,
		SagVolts:             9,
		SwellVolts:           10,
		InterruptionVolts:    19,
		EventHystV:           11,
		AudioDevice:          audioDevice,
		AudioRate:            12,
		AudioFormat:          config.AudioFormatS16,
		AudioChannels:        2,
		FFTSize:              13,
		TransientK:           14,
		PstWindow:            15 * time.Millisecond,
		PstGain:              16,
		ZmptSpectrum:         true,
		SupplyChannel:        7,
		SupplyDivider:        17,
		SupplyMinVolts:       18,
		VMIDChannel:          1,
	}
	if *got != want {
		t.Errorf("all flags:\n got %+v\nwant %+v", *got, want)
	}
}

// TestParseFlagsErrors は -h で flag.ErrHelp、未定義のフラグで ErrUsage を返し、
// どちらも使い方（見出しはプログラム名）を表示することを検証する。
func TestParseFlagsErrors(t *testing.T) {
	t.Parallel()

	cases := []struct {
		arg  string
		want error
	}{
		{arg: "-h", want: flag.ErrHelp},
		{arg: "-no-such-flag", want: ErrUsage},
	}

	for _, tc := range cases {
		var out bytes.Buffer

		_, err := parseFlags([]string{progName, tc.arg}, &out)
		if !errors.Is(err, tc.want) {
			t.Errorf("%s: err = %v, want %v", tc.arg, err, tc.want)
		}

		if !strings.Contains(out.String(), "Usage of acmon:") {
			t.Errorf("%s: usage not printed: %q", tc.arg, out.String())
		}
	}
}
