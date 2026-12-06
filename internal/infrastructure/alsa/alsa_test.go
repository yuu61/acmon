package alsa

import (
	"bytes"
	"encoding/binary"
	"errors"
	"io"
	"testing"

	"acmon/internal/testkit"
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

func TestBytesPerSample(t *testing.T) {
	t.Parallel()

	cases := map[Format]int{S16LE: 2, S32LE: 4, "unknown": 4}
	for format, want := range cases {
		if got := format.bytesPerSample(); got != want {
			t.Errorf("bytesPerSample(%q) = %d, want %d", format, got, want)
		}
	}
}

func TestDecode(t *testing.T) {
	t.Parallel()

	var s16 int16 = 16384 // フルスケール 32768 の半分 → +0.5

	b16 := make([]byte, 2)
	binary.LittleEndian.PutUint16(b16, uint16(s16))
	testkit.Approx(t, "decode S16 +0.5", S16LE.decode(b16), 0.5, 1e-9)

	s16 = -32768                                    // 負側フルスケール → -1.0
	binary.LittleEndian.PutUint16(b16, uint16(s16)) //nolint:gosec // テスト用の符号付き値再解釈
	testkit.Approx(t, "decode S16 -1.0", S16LE.decode(b16), -1.0, 1e-9)

	var s32 int32 = 1 << 30 // フルスケール 2^31 の半分 → +0.5

	b32 := make([]byte, 4)
	binary.LittleEndian.PutUint32(b32, uint32(s32))
	testkit.Approx(t, "decode S32 +0.5", S32LE.decode(b32), 0.5, 1e-9)
}

// TestDeinterleave はチャンネル交互の PCM から各チャンネルを取り出せることを検証する。
func TestDeinterleave(t *testing.T) {
	t.Parallel()

	l := []float64{0.5, -0.25, 0.125}
	r := []float64{-0.5, 0.75, 0}
	frame := stereoS32(l, r)

	got := make([]float64, len(l))

	deinterleave(got, frame, S32LE, 2, 0)

	for i := range l {
		testkit.Approx(t, "L", got[i], l[i], 1e-9)
	}

	deinterleave(got, frame, S32LE, 2, 1)

	for i := range r {
		testkit.Approx(t, "R", got[i], r[i], 1e-9)
	}

	// S16_LE 2ch: L=0x4000(0.5), R=0xC000(-0.5)
	s16 := []byte{0x00, 0x40, 0x00, 0xC0}
	one := make([]float64, 1)

	deinterleave(one, s16, S16LE, 2, 1)
	testkit.Approx(t, "S16 R", one[0], -0.5, 1e-9)
}

// TestReadBlocks は 2ch の PCM を 2 ブロック流し、ブロックごとに L/R が分かれて渡ること、
// 端数（1 ブロックに満たない残り）で読めなくなったら error を返すことを検証する。
func TestReadBlocks(t *testing.T) {
	t.Parallel()

	pcm := stereoS32([]float64{0.5, -0.5, 0.25, -0.25}, []float64{0.1, 0.2, 0.3, 0.4})
	pcm = append(pcm, 0x00, 0x01) // 端数

	r := NewRecorder(Options{Format: S32LE, Channels: 2})

	var got [][2][]float64

	err := r.readBlocks(bytes.NewReader(pcm), 2, func(channels [][]float64) {
		got = append(got, [2][]float64{
			append([]float64(nil), channels[0]...),
			append([]float64(nil), channels[1]...),
		})
	})
	if !errors.Is(err, io.ErrUnexpectedEOF) {
		t.Errorf("err = %v, want io.ErrUnexpectedEOF", err)
	}

	want := [][2][]float64{
		{{0.5, -0.5}, {0.1, 0.2}},
		{{0.25, -0.25}, {0.3, 0.4}},
	}
	if len(got) != len(want) {
		t.Fatalf("blocks = %d, want %d", len(got), len(want))
	}

	for b := range want {
		for ch := range 2 {
			for i := range want[b][ch] {
				testkit.Approx(t, "sample", got[b][ch][i], want[b][ch][i], 1e-9)
			}
		}
	}
}
