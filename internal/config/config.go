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

// HAT の配線から決まるサウンドカードのチャンネル（0 始まり）と、-supply-channel・-vmid-channel の「監視なし」。
const (
	SpectrumChannel = 0  // スペクトル解析に使うチャンネル（L）
	I2SZmptChannel  = 1  // ZMPT を I2S で取るときのチャンネル（R）
	ChannelDisabled = -1 // 5V・VMID の監視なし
)

// 設定値の範囲。
const (
	adcChannels      = 8 // MCP3208 のチャンネル数
	maxAudioChannels = 2 // arecord で取り込むチャンネル数の上限（L/R）
	// fftBinStepHz は FFT の bin 幅が割り切らなければならない周波数[Hz]。50 Hz と 60 Hz の最大公約数で、
	// bin 幅がこれを割り切れば、どちらの系統でも基本波と各次高調波が bin の中心に載る。
	fftBinStepHz = 10
	// minZmptWindow は ZMPT 系統の解析窓の下限。周波数（サグ・スウェル・停電の 1 周期 RMS の周期にも使う）を
	// ゼロクロスの間隔から測るのに、50 Hz で 2.5 周期（ヒステリシスで最初の立ち上がりを待つ半周期を含む）要る。
	minZmptWindow = 50 * time.Millisecond
)

// errConfig はフラグの組み合わせが不正なときのエラー。
var errConfig = errors.New("invalid flags")

// Config は実行時設定。フィールドは系統ごとに、対応するフラグ（cli の登録順）と同じ順に並べる。
type Config struct {
	Listen    string  // -listen: /metrics の待ち受けアドレス
	SignalMin float64 // -signal-min: 信号ありとみなす最小の振幅（フルスケール振幅に対する比、両系統に共通）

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
	InterruptionVolts    float64       // -interruption-volts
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
	ZmptSpectrum    bool          // -zmpt-spectrum: ZMPT 系統（R ch）もスペクトル解析する

	// Pi の 5V 監視と VMID の監視（それぞれ MCP3208 の 1 チャンネル）。
	SupplyChannel  int     // -supply-channel: ChannelDisabled なら監視なし
	SupplyDivider  float64 // -supply-divider
	SupplyMinVolts float64 // -supply-min-volts
	VMIDChannel    int     // -vmid-channel: ChannelDisabled なら監視なし
}

// Validate はフラグの組み合わせを検査する。起動時にフラグを解釈した直後に呼ぶ。
func (c *Config) Validate() error {
	if c.AudioChannels < 1 || c.AudioChannels > maxAudioChannels {
		return fmt.Errorf("%w: -audio-channels は 1 か 2（%d）", errConfig, c.AudioChannels)
	}

	if c.SignalMin < 0 || c.SignalMin >= 1 {
		return fmt.Errorf("%w: -signal-min は 0 以上 1 未満（%g）", errConfig, c.SignalMin)
	}

	if err := c.validateZmptSampling(); err != nil {
		return err
	}

	if err := c.validateInterruption(); err != nil {
		return err
	}

	if err := c.validateFFT(); err != nil {
		return err
	}

	if err := c.validateZmpt(); err != nil {
		return err
	}

	return c.validateADCChannels()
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
	return c.SupplyChannel != ChannelDisabled
}

// VMIDEnabled は VMID の監視を行うとき true。
func (c *Config) VMIDEnabled() bool {
	return c.VMIDChannel != ChannelDisabled
}

// ADCEnabled は MCP3208 を読むとき（ZMPT 系統を SPI で読むか、5V・VMID のどちらかを監視するとき）true。
func (c *Config) ADCEnabled() bool {
	return c.ZmptOnSPI() || c.SupplyEnabled() || c.VMIDEnabled()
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

// validateZmptSampling は ZMPT 系統のサンプルレートと解析窓を検査する（ZMPT 系統が有効なときだけ）。
func (c *Config) validateZmptSampling() error {
	if !c.EnableZMPT {
		return nil
	}

	if c.ZmptSampleRate() <= 0 {
		return fmt.Errorf("%w: ZMPT 系統のサンプルレートは正の値（%d）", errConfig, c.ZmptSampleRate())
	}

	if c.ZmptWindow < minZmptWindow {
		return fmt.Errorf("%w: -zmpt-window-ms は %d 以上（%d）", errConfig,
			minZmptWindow.Milliseconds(), c.ZmptWindow.Milliseconds())
	}

	return nil
}

// validateInterruption は停電のしきい値を検査する（ZMPT 系統が有効なときだけ）。停電はサグのうち特に低いものとして
// 数えるので、サグのしきい値より下にする（サグ以上にすると、サグがすべて停電に数えられる）。
func (c *Config) validateInterruption() error {
	if !c.EnableZMPT {
		return nil
	}

	if c.InterruptionVolts < 0 || c.InterruptionVolts >= c.SagVolts {
		return fmt.Errorf("%w: -interruption-volts は 0 以上で -sag-volts 未満（%g, %g）",
			errConfig, c.InterruptionVolts, c.SagVolts)
	}

	return nil
}

// validateFFT は FFT のブロック長を検査する。bin 幅（-audio-rate / -fft-size）が 10 Hz を割り切らないと、
// 基本波が bin の間に落ち、その誤差が次数倍に広がって高い次数ほど高調波を取りこぼす。
func (c *Config) validateFFT() error {
	if !c.EnableSoundcard {
		return nil
	}

	if c.AudioRate <= 0 || c.FFTSize <= 0 {
		return fmt.Errorf("%w: -audio-rate と -fft-size は正の値（%d, %d）", errConfig, c.AudioRate, c.FFTSize)
	}

	if c.FFTSize*fftBinStepHz%c.AudioRate != 0 {
		return fmt.Errorf(
			"%w: -fft-size は -audio-rate / %d の倍数（%d Hz なら %g の倍数。今は %d）",
			errConfig, fftBinStepHz, c.AudioRate, float64(c.AudioRate)/fftBinStepHz, c.FFTSize,
		)
	}

	return nil
}

func (c *Config) validateZmpt() error {
	switch c.ZmptSource {
	case ZmptSourceSPI, ZmptSourceI2S:
	default:
		return fmt.Errorf("%w: -zmpt-source は spi か i2s（%q）", errConfig, c.ZmptSource)
	}

	if c.ZmptSpectrum && !c.ZmptOnI2S() {
		return fmt.Errorf("%w: -zmpt-spectrum には -zmpt-source i2s が必要", errConfig)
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

// validateADCChannels は 5V・VMID の監視のチャンネルと換算の値を検査する。チャンネルは MCP3208 の 0〜7 で、
// ZMPT 系統を SPI で読むときのチャンネルとも互いにも重ならないこと。
func (c *Config) validateADCChannels() error {
	used := map[int]string{}
	if c.ZmptOnSPI() {
		used[c.ADCChannel] = "-adc-channel"
	}

	if err := claimChannel(used, "-supply-channel", c.SupplyChannel); err != nil {
		return err
	}

	if err := claimChannel(used, "-vmid-channel", c.VMIDChannel); err != nil {
		return err
	}

	if c.SupplyEnabled() && c.SupplyDivider <= 0 {
		return fmt.Errorf("%w: -supply-divider は正の値", errConfig)
	}

	if (c.SupplyEnabled() || c.VMIDEnabled()) && c.ADCVref <= 0 {
		return fmt.Errorf("%w: -adc-vref は正の値", errConfig)
	}

	return nil
}

// claimChannel はフラグ flag の MCP3208 のチャンネル ch（ChannelDisabled なら使わない）が 0〜7 で、ほかのフラグが
// 使うチャンネル（used）と重ならないことを確かめ、used に加える。
func claimChannel(used map[int]string, flag string, ch int) error {
	if ch == ChannelDisabled {
		return nil
	}

	if ch < 0 || ch >= adcChannels {
		return fmt.Errorf("%w: %s は -1 か 0..7（%d）", errConfig, flag, ch)
	}

	if other, ok := used[ch]; ok {
		return fmt.Errorf("%w: %s が %s と同じ（%d）", errConfig, flag, other, ch)
	}

	used[ch] = flag

	return nil
}
