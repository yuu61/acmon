package application

import (
	"context"
	"fmt"
	"log"
	"time"
)

// SoundcardSettings はサウンドカード取り込みの設定。
type SoundcardSettings struct {
	SampleRate      int // サンプルレート[Hz]
	BlockFrames     int // 1 ブロック（FFT サイズ）のフレーム数
	SpectrumChannel int // スペクトル解析に使うチャンネル
	VoltageChannel  int // ZMPT 系統として使うチャンネル（VoltageService があるときだけ）
}

// SoundcardSampler は AudioSource から PCM を取り込み、1 ブロックごとにスペクトル解析する。
// VoltageService があれば VoltageChannel を ZMPT 系統へ渡す（PCM1808 の R ch を I2S で読むとき）。
// zmptSpectrum があれば VoltageChannel もスペクトル解析する（9VAC 系統と ZMPT 系統の波形を比べるとき）。
// 取り込みが途切れたら待ってから取り込み直す。
type SoundcardSampler struct {
	src          AudioSource
	spectrum     *SpectrumService
	voltage      *VoltageService  // nil なら VoltageChannel を ZMPT 系統の電圧解析に使わない
	zmptSpectrum *SpectrumService // nil なら VoltageChannel をスペクトル解析しない
	settings     SoundcardSettings
	restartDelay time.Duration // 取り込みが途切れてから取り込み直すまでの待ち時間
}

// capture は 1 回の取り込み（AudioSource.Capture の呼び出し 1 回）の間だけ使う状態。
type capture struct {
	t0     time.Time // 取り込み開始時刻（ZMPT 系統の各サンプルの時刻の起点）
	frames int64     // 取り込み開始からのフレーム数
}

// NewSoundcardSampler はサウンドカード・サンプラを生成する。vs が非 nil なら VoltageChannel を
// ZMPT 系統として vs に渡し、zs が非 nil なら VoltageChannel を zs でもスペクトル解析する。
func NewSoundcardSampler(
	src AudioSource,
	s SoundcardSettings,
	ss *SpectrumService,
	vs *VoltageService,
	zs *SpectrumService,
) *SoundcardSampler {
	return &SoundcardSampler{
		src:          src,
		spectrum:     ss,
		voltage:      vs,
		zmptSpectrum: zs,
		settings:     s,
		restartDelay: time.Second,
	}
}

// Run は取り込みを繰り返し、途切れたら 1 秒待って取り込み直す。ctx のキャンセルで終了する。
func (s *SoundcardSampler) Run(ctx context.Context) error {
	log.Printf(
		"soundcard: started fft=%d zmpt=%t zmpt-spectrum=%t",
		s.settings.BlockFrames, s.voltage != nil, s.zmptSpectrum != nil,
	)

	for {
		if err := ctx.Err(); err != nil {
			return fmt.Errorf("soundcard run stopped: %w", err)
		}

		err := s.captureOnce(ctx)
		if err != nil {
			if ctx.Err() != nil {
				return fmt.Errorf("soundcard run stopped: %w", ctx.Err())
			}

			s.countRestart()
			log.Printf("soundcard: capture error: %v (restarting in %v)", err, s.restartDelay)
			time.Sleep(s.restartDelay)
		}
	}
}

// captureOnce は取り込みを 1 回行う。途切れたら error を返す。
func (s *SoundcardSampler) captureOnce(ctx context.Context) error {
	c := s.newCapture(time.Now())

	err := s.src.Capture(ctx, s.settings.BlockFrames, func(channels [][]float64) {
		s.handleBlock(c, channels)
	})
	if err != nil {
		return fmt.Errorf("capture: %w", err)
	}

	return nil
}

// countRestart は取り込み直しを取りこぼしとして数える（ZMPT 系統を受け持つならそちらにも）。
func (s *SoundcardSampler) countRestart() {
	s.spectrum.countOverrun()

	if s.voltage != nil {
		s.voltage.countOverrun()
	}

	if s.zmptSpectrum != nil {
		s.zmptSpectrum.countOverrun()
	}
}

// newCapture は取り込み 1 回分の状態を作る。ZMPT 系統を受け持つときはその窓も始め直す
// （取り込み直すとサンプルの並びが途切れるため、貯めかけの窓は捨てる）。
func (s *SoundcardSampler) newCapture(t0 time.Time) *capture {
	c := &capture{t0: t0}
	if s.voltage != nil {
		s.voltage.restart(c.frameTime(-1, float64(s.settings.SampleRate)))
	}

	return c
}

// handleBlock は 1 ブロック（BlockFrames フレーム）をチャンネルごとに解析へ回す。
// ZMPT 系統の時刻はフレーム番号とサンプルレートから決める（PCM1808 の水晶基準なので
// Linux の時計の揺れが乗らない）。
func (s *SoundcardSampler) handleBlock(c *capture, channels [][]float64) {
	block := channels[s.settings.SpectrumChannel]

	if s.voltage != nil {
		rate := float64(s.settings.SampleRate)

		for i, v := range channels[s.settings.VoltageChannel] {
			s.voltage.add(v, c.frameTime(c.frames+int64(i), rate))
		}
	}

	c.frames += int64(len(block))

	s.spectrum.analyze(block)

	if s.zmptSpectrum != nil {
		s.zmptSpectrum.analyze(channels[s.settings.VoltageChannel])
	}
}

// frameTime は取り込み開始から idx 番目のフレームの時刻を返す。
func (c *capture) frameTime(idx int64, rate float64) time.Time {
	return c.t0.Add(time.Duration(float64(idx) / rate * float64(time.Second)))
}
