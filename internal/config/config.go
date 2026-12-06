// Package config は acmon の実行時設定（コマンドラインで決める値の集まり）と、その組み合わせの検査を受け持つ。
// 値の読み取り（フラグの解釈）は cli が行う。
package config

import (
	"errors"
	"fmt"
	"time"
)

// ZMPT 系統の入力元（-zmpt-source）。
const (
	ZmptSourceSPI = "spi" // MCP3208 を SPI で読む（既定）
	ZmptSourceI2S = "i2s" // PCM1808 の R ch（HAT の JP1 を 2-3 にしたとき）を arecord で読む
)

// サウンドカードの PCM 形式（-audio-format）。
const (
	AudioFormatS16 = "S16_LE" // 16bit リトルエンディアン PCM
	AudioFormatS32 = "S32_LE" // 32bit リトルエンディアン PCM（24bit を上位詰め）
)

// HAT の配線から決まるサウンドカードのチャンネル（0 始まり）と、-supply-channel の「監視なし」。
const (
	SpectrumChannel = 0  // スペクトル解析に使うチャンネル（L）
	I2SZmptChannel  = 1  // ZMPT を I2S で取るときのチャンネル（R）
	SupplyDisabled  = -1 // 5V 監視なし
)

// 設定値の範囲。
const (
	adcChannels      = 8 // MCP3208 のチャンネル数
	maxAudioChannels = 2 // arecord で取り込むチャンネル数の上限（L/R）
)

// errConfig はフラグの組み合わせが不正なときのエラー。
var errConfig = errors.New("invalid flags")

// Config は実行時設定。フィールドは系統ごとに、対応するフラグ（cli の登録順）と同じ順に並べる。
type Config struct {
	Listen string // -listen: /metrics の待ち受けアドレス

	// ZMPT 系統と MCP3208（SPI）。
	EnableZMPT           bool          // -enable-zmpt
	ZmptSource           string        // -zmpt-source: ZmptSourceSPI | ZmptSourceI2S
	SPIPort              string        // -spi-port
	SPIHz                int           // -spi-hz
	ADCChannel           int           // -adc-channel: ZMPT 信号の MCP3208 チャンネル
	ZmptRate             int           // -zmpt-rate: SPI で読むときの目標サンプルレート[SPS]
	ADCVref              float64       // -adc-vref: MCP3208 の VREF[V]
	ZmptWindow           time.Duration // -zmpt-window-ms
	ZmptCalVoltsPerCount float64       // -zmpt-cal: SPI の校正係数
	ZmptI2SCal           float64       // -zmpt-i2s-cal: I2S の校正係数
	SagVolts             float64       // -sag-volts
	SwellVolts           float64       // -swell-volts
	EventHystV           float64       // -event-hyst

	// サウンドカード（ALSA）系統。
	EnableSoundcard bool          // -enable-soundcard
	AudioDevice     string        // -audio-device
	AudioRate       int           // -audio-rate[Hz]
	AudioFormat     string        // -audio-format: AudioFormatS32 | AudioFormatS16
	AudioChannels   int           // -audio-channels
	FFTSize         int           // -fft-size
	TransientK      float64       // -transient-k
	PstWindow       time.Duration // -pst-window-ms
	PstGain         float64       // -pst-gain

	// Pi の 5V 監視（MCP3208 の 1 チャンネル）。
	SupplyChannel  int     // -supply-channel: SupplyDisabled なら監視なし
	SupplyDivider  float64 // -supply-divider
	SupplyMinVolts float64 // -supply-min-volts
}

// Validate はフラグの組み合わせを検査する。起動時にフラグを解釈した直後に呼ぶ。
func (c *Config) Validate() error {
	if c.AudioChannels < 1 || c.AudioChannels > maxAudioChannels {
		return fmt.Errorf("%w: -audio-channels は 1 か 2（%d）", errConfig, c.AudioChannels)
	}

	if c.EnableZMPT && c.ZmptSampleRate() <= 0 {
		return fmt.Errorf("%w: ZMPT 系統のサンプルレートは正の値（%d）", errConfig, c.ZmptSampleRate())
	}

	if err := c.validateZmpt(); err != nil {
		return err
	}

	return c.validateSupply()
}

// ZmptOnSPI は ZMPT 系統を MCP3208（SPI）で読むとき true。
func (c *Config) ZmptOnSPI() bool {
	return c.EnableZMPT && c.ZmptSource == ZmptSourceSPI
}

// ZmptOnI2S は ZMPT 系統を PCM1808 の R ch（arecord）で読むとき true。
func (c *Config) ZmptOnI2S() bool {
	return c.EnableZMPT && c.ZmptSource == ZmptSourceI2S
}

// SupplyEnabled は Pi の 5V 監視を行うとき true。
func (c *Config) SupplyEnabled() bool {
	return c.SupplyChannel != SupplyDisabled
}

// ZmptCal は選択中の入力元の校正係数（RMS 1 単位あたりの系統電圧 [V]）を返す。0 以下は未校正。
func (c *Config) ZmptCal() float64 {
	if c.ZmptSource == ZmptSourceI2S {
		return c.ZmptI2SCal
	}

	return c.ZmptCalVoltsPerCount
}

// ZmptCalFlag は選択中の入力元の校正係数のフラグ名を返す（警告表示用）。
func (c *Config) ZmptCalFlag() string {
	if c.ZmptSource == ZmptSourceI2S {
		return "-zmpt-i2s-cal"
	}

	return "-zmpt-cal"
}

// ZmptSampleRate は選択中の入力元での ZMPT 系統のサンプルレート[SPS]を返す
// （SPI なら -zmpt-rate、I2S なら -audio-rate）。
func (c *Config) ZmptSampleRate() int {
	if c.ZmptSource == ZmptSourceI2S {
		return c.AudioRate
	}

	return c.ZmptRate
}

func (c *Config) validateZmpt() error {
	switch c.ZmptSource {
	case ZmptSourceSPI, ZmptSourceI2S:
	default:
		return fmt.Errorf("%w: -zmpt-source は spi か i2s（%q）", errConfig, c.ZmptSource)
	}

	if !c.ZmptOnI2S() {
		return nil
	}

	if !c.EnableSoundcard {
		return fmt.Errorf("%w: -zmpt-source i2s には -enable-soundcard が必要", errConfig)
	}

	if c.AudioChannels <= I2SZmptChannel {
		return fmt.Errorf("%w: -zmpt-source i2s には -audio-channels 2 が必要", errConfig)
	}

	// Pi の I2S は S32_LE 以外だとフレーム長が PCM1808（64BCK）と合わず、R ch がずれる
	if c.AudioFormat != AudioFormatS32 {
		return fmt.Errorf("%w: -zmpt-source i2s には -audio-format S32_LE が必要", errConfig)
	}

	return nil
}

func (c *Config) validateSupply() error {
	if c.SupplyChannel == SupplyDisabled {
		return nil
	}

	if c.SupplyChannel < 0 || c.SupplyChannel >= adcChannels {
		return fmt.Errorf("%w: -supply-channel は -1 か 0..7（%d）", errConfig, c.SupplyChannel)
	}

	if c.ZmptOnSPI() && c.SupplyChannel == c.ADCChannel {
		return fmt.Errorf("%w: -supply-channel が -adc-channel と同じ（%d）", errConfig, c.SupplyChannel)
	}

	if c.SupplyDivider <= 0 || c.ADCVref <= 0 {
		return fmt.Errorf("%w: -supply-divider と -adc-vref は正の値", errConfig)
	}

	return nil
}
