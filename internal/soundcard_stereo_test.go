package acmon

import (
	"encoding/binary"
	"math"
	"sync/atomic"
	"testing"
	"time"
)

// putS32 は [-1,1) の値を S32_LE の 1 サンプルとして b に書く。
func putS32(b []byte, v float64) {
	binary.LittleEndian.PutUint32(b, uint32(int32(v*int32FullScale))) //nolint:gosec // テスト用の意図的な再解釈
}

// stereoS32 は L/R の信号を S32_LE のチャンネル交互の PCM にする。
func stereoS32(l, r []float64) []byte {
	const bps = 4

	b := make([]byte, len(l)*2*bps)
	for i := range l {
		putS32(b[(2*i)*bps:], l[i])
		putS32(b[(2*i+1)*bps:], r[i])
	}

	return b
}

// TestDeinterleave はチャンネル交互の PCM から各チャンネルを取り出せることを検証する。
func TestDeinterleave(t *testing.T) {
	t.Parallel()

	l := []float64{0.5, -0.25, 0.125}
	r := []float64{-0.5, 0.75, 0}
	frame := stereoS32(l, r)

	got := make([]float64, len(l))

	deinterleave(got, frame, formatS32, 2, 0)

	for i := range l {
		approx(t, "L", got[i], l[i], 1e-9)
	}

	deinterleave(got, frame, formatS32, 2, 1)

	for i := range r {
		approx(t, "R", got[i], r[i], 1e-9)
	}

	// S16_LE 2ch: L=0x4000(0.5), R=0xC000(-0.5)
	s16 := []byte{0x00, 0x40, 0x00, 0xC0}
	one := make([]float64, 1)

	deinterleave(one, s16, formatS16, 2, 1)
	approx(t, "S16 R", one[0], -0.5, 1e-9)
}

// TestHandleBlockStereo は 2ch の 1 ブロックを流し、L がスペクトル解析に、R が ZMPT 系統
// （フレーム番号から決めた時刻）に届くことを検証する。L/R の取り違えは周波数で見分ける。
func TestHandleBlockStereo(t *testing.T) {
	t.Parallel()

	const (
		rate = 48000
		n    = 8000 // 既存の TestAnalyzeWiring と同じく 60Hz をビン（6Hz 刻み）に乗せる
		ampR = 0.76
	)

	cfg := &Config{
		AudioRate:     rate,
		AudioFormat:   formatS32,
		AudioChannels: 2,
		FFTSize:       n,
		TransientK:    1.6,
		PstGain:       50,
		ZmptSource:    ZmptSourceI2S,
		ZmptWindow:    100 * time.Millisecond, // 4800 サンプル（1 ブロックで 1 窓埋まる）
		ZmptI2SCal:    100 * math.Sqrt2 / ampR,
		SagVolts:      95,
		SwellVolts:    107,
		EventHystV:    1,
	}

	var (
		so atomic.Pointer[SoundcardSnapshot]
		zo atomic.Pointer[ZmptSnapshot]
	)

	s := NewSoundcardSampler(cfg, &so, NewZmptAnalyzer(cfg, &zo))
	c := s.newCapture(time.Unix(1_700_000_000, 0))

	left := sine(n, 60, rate) // AC-AC 系統（L）: 60Hz + 5 次 5%
	h5 := sine(n, 300, rate)

	for i := range left {
		left[i] = 0.5*left[i] + 0.025*h5[i]
	}

	right := sine(n, 50, rate) // ZMPT 系統（R）: 50Hz
	for i := range right {
		right[i] *= ampR
	}

	s.handleBlock(c, stereoS32(left, right))

	sc := so.Load()
	if sc == nil || !sc.Valid {
		t.Fatal("soundcard snapshot not stored")
	}

	approx(t, "L harmonic 5", sc.Harmonics[5], 0.05, 0.005)

	z := zo.Load()
	if z == nil || !z.Valid {
		t.Fatal("zmpt snapshot not stored")
	}

	approx(t, "R frequency", z.FrequencyHz, 50, 0.01)
	approx(t, "R voltage", z.VoltageRMS, 100, 0.1)
	approx(t, "R sample rate", z.SampleRate, rate, 0.01)

	if c.frames != n {
		t.Errorf("frames = %d, want %d", c.frames, n)
	}
}
