package alsa

import "encoding/binary"

// Format は arecord -f に渡す PCM のサンプル形式。
type Format string

// 対応するサンプル形式。
const (
	S16LE Format = "S16_LE" // 16bit リトルエンディアン PCM
	S32LE Format = "S32_LE" // 32bit リトルエンディアン PCM（24bit を上位詰め）
)

// 正規化のスケール。
const (
	int16FullScale = 32768.0      // 2^15: S16 サンプルの正規化スケール
	int32FullScale = 2147483648.0 // 2^31: S32 サンプルの正規化スケール
)

// bytesPerSample は 1 サンプルのバイト数を返す（S16_LE 以外は S32_LE とみなす）。
func (f Format) bytesPerSample() int {
	switch f {
	case S16LE:
		return 2
	default: // S32_LE
		return 4
	}
}

// decode は1サンプル分のバイト列を [-1,1) に正規化する。
func (f Format) decode(b []byte) float64 {
	if f == S16LE {
		v := int16(binary.LittleEndian.Uint16(b)) //nolint:gosec // 符号付きPCMへの意図的再解釈

		return float64(v) / int16FullScale
	}

	// S32_LE（24bit を上位詰めで載せるカードも同係数でOK）
	v := int32(binary.LittleEndian.Uint32(b)) //nolint:gosec // 符号付きPCMへの意図的再解釈

	return float64(v) / int32FullScale
}

// deinterleave はチャンネル交互に並んだ PCM（frame）から ch 番目のチャンネルを取り出し、
// 正規化して dst に書く。frame は len(dst) フレーム × channels チャンネル分。
func deinterleave(dst []float64, frame []byte, format Format, channels, ch int) {
	bps := format.bytesPerSample()
	stride := bps * channels

	for i := range dst {
		off := i*stride + ch*bps
		dst[i] = format.decode(frame[off : off+bps])
	}
}
