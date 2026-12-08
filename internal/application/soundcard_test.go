package application

import (
	"context"
	"errors"
	"math"
	"slices"
	"testing"
	"time"

	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/voltage"
	"acmon/internal/testkit"
)

// 公開先の記録で使う名前。
const (
	evSpectrum     = "spectrum"
	evVoltage      = "voltage"
	evZmptSpectrum = "zmpt-spectrum"
)

// soundcardFixture は I2S（R ch を ZMPT 系統にし、スペクトル解析もする）構成のサンプラと、各系統の公開先の記録。
type soundcardFixture struct {
	sampler      *SoundcardSampler
	spectrum     *recorder[spectrum.Snapshot]
	voltage      *recorder[voltage.Snapshot]
	zmptSpectrum *recorder[spectrum.Snapshot]
	events       *[]string
}

func newSoundcardFixture(src AudioSource, rate, n int, window time.Duration, cal float64) soundcardFixture {
	events := &[]string{}
	sout := &recorder[spectrum.Snapshot]{name: evSpectrum, events: events}
	vout := &recorder[voltage.Snapshot]{name: evVoltage, events: events}
	zout := &recorder[spectrum.Snapshot]{name: evZmptSpectrum, events: events}

	settings := spectrum.Settings{
		SampleRate:  rate,
		BlockSize:   n,
		TransientK:  1.6,
		FlickerGain: 50,
	}
	ss := NewSpectrumService(spectrum.NewAnalyzer(settings, time.Now), sout)
	zs := NewSpectrumService(spectrum.NewAnalyzer(settings, time.Now), zout)
	vs := NewVoltageService(voltage.NewAnalyzer(&voltage.Settings{
		SampleRate:  float64(rate),
		Window:      window,
		Calibration: cal,
		Thresholds:  voltage.Thresholds{Sag: 95, Swell: 107, Hysteresis: 1},
	}, time.Now), vout)

	s := NewSoundcardSampler(src, SoundcardSettings{
		SampleRate:      rate,
		BlockFrames:     n,
		SpectrumChannel: 0,
		VoltageChannel:  1,
	}, ss, vs, zs)

	return soundcardFixture{sampler: s, spectrum: sout, voltage: vout, zmptSpectrum: zout, events: events}
}

// TestHandleBlockStereo は 2ch の 1 ブロックを流し、L がスペクトル解析に、R が ZMPT 系統
// （フレーム番号から決めた時刻）と ZMPT 系統のスペクトル解析に届くことを検証する。L/R の取り違えは
// 周波数と高調波で見分ける。
func TestHandleBlockStereo(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000
		n    = 8000 // 60Hz をビン（6Hz 刻み）に乗せる
		ampR = 0.76
	)

	// 100ms = 4800 サンプル（1 ブロックで 1 窓埋まる）
	fx := newSoundcardFixture(nil, rate, n, 100*time.Millisecond, 100*math.Sqrt2/ampR)
	c := fx.sampler.newCapture(time.Unix(1_700_000_000, 0))

	left := testkit.Sine(n, 60, rate) // AC-AC 系統（L）: 60Hz + 5 次 5%
	h5 := testkit.Sine(n, 300, rate)

	for i := range left {
		left[i] = 0.5*left[i] + 0.025*h5[i]
	}

	right := testkit.Sine(n, 50, rate) // ZMPT 系統（R）: 50Hz + 3 次 2%
	h3 := testkit.Sine(n, 150, rate)

	for i := range right {
		right[i] = ampR * (right[i] + 0.02*h3[i])
	}

	fx.sampler.handleBlock(c, [][]float64{left, right})

	if len(fx.spectrum.got) != 1 {
		t.Fatalf("spectrum snapshots = %d, want 1", len(fx.spectrum.got))
	}

	testkit.Approx(t, "L harmonic 5", fx.spectrum.got[0].Harmonics[5], 0.05, 0.005)

	if len(fx.zmptSpectrum.got) != 1 {
		t.Fatalf("zmpt spectrum snapshots = %d, want 1", len(fx.zmptSpectrum.got))
	}

	testkit.Approx(t, "R harmonic 3", fx.zmptSpectrum.got[0].Harmonics[3], 0.02, 0.002)
	testkit.Approx(t, "R harmonic 5", fx.zmptSpectrum.got[0].Harmonics[5], 0, 0.002)

	if len(fx.voltage.got) != 1 {
		t.Fatalf("zmpt snapshots = %d, want 1", len(fx.voltage.got))
	}

	z := fx.voltage.got[0]
	testkit.Approx(t, "R frequency", z.FrequencyHz, 50, 0.01)
	testkit.Approx(t, "R voltage", z.VoltageRMS, 100*math.Sqrt(1+0.02*0.02), 0.1)
	testkit.Approx(t, "R sample rate", z.SampleRate, rate, 0.01)

	if c.frames != n {
		t.Errorf("frames = %d, want %d", c.frames, n)
	}
}

// TestSoundcardRestart は取り込みが途切れたら両系統に取りこぼしを 1 回数えて取り込み直し、
// 貯めかけの ZMPT 系統の窓を捨てる（取り込み直した後の 2 ブロック目で初めて窓が埋まる）ことを検証する。
func TestSoundcardRestart(t *testing.T) {
	t.Parallel()

	const (
		rate = 4800
		n    = 480 // 1 ブロック = 100ms。ZMPT 系統の窓（200ms）は 2 ブロック
	)

	block := [][]float64{testkit.Sine(n, 60, rate), testkit.Sine(n, 60, rate)}

	ctx, cancel := context.WithCancel(t.Context())
	src := &fakeSource{cancel: cancel, calls: [][][][]float64{
		{block},        // 1 ブロックで途切れる（ZMPT 系統の窓は半分）
		{block, block}, // 取り込み直し
	}}

	fx := newSoundcardFixture(src, rate, n, 200*time.Millisecond, 1)
	fx.sampler.restartDelay = 0

	if err := fx.sampler.Run(ctx); !errors.Is(err, context.Canceled) {
		t.Errorf("Run: err = %v, want context.Canceled", err)
	}

	// 半分の窓を持ち越していれば、取り込み直した後の 1 ブロック目で voltage が公開される
	want := []string{
		evSpectrum, evZmptSpectrum,
		evSpectrum, evZmptSpectrum,
		evVoltage, evSpectrum, evZmptSpectrum,
	}
	if !slices.Equal(*fx.events, want) {
		t.Errorf("publish order = %v, want %v", *fx.events, want)
	}

	overruns := make([]uint64, 0, len(fx.spectrum.got))
	for _, s := range fx.spectrum.got {
		overruns = append(overruns, s.Overruns)
	}

	if !slices.Equal(overruns, []uint64{0, 1, 1}) {
		t.Errorf("spectrum overruns = %v, want [0 1 1]", overruns)
	}

	if len(fx.voltage.got) != 1 || fx.voltage.got[0].Overruns != 1 {
		t.Errorf("zmpt snapshots = %+v, want 1 with overruns=1", fx.voltage.got)
	}

	if got := fx.zmptSpectrum.got; len(got) != 3 || got[2].Overruns != 1 {
		t.Errorf("zmpt spectrum snapshots = %d, want 3 with overruns=1 at the end", len(got))
	}
}
