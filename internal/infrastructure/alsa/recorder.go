// Package alsa は arecord（ALSA）でサウンドカード（USB サウンドカードや HAT の PCM1808）から PCM を取り込み、
// チャンネル別の正規化サンプル（[-1,1)）にする。
package alsa

import (
	"context"
	"fmt"
	"io"
	"log"
	"os/exec"
	"strconv"
)

// Options は arecord の取り込み設定。
type Options struct {
	Device   string // arecord -D
	Format   Format // arecord -f
	Rate     int    // arecord -r [Hz]
	Channels int    // arecord -c
}

// Recorder は arecord を起動して PCM を読む。
type Recorder struct {
	opts Options
}

// NewRecorder は o の設定で取り込む Recorder を返す。
func NewRecorder(o Options) *Recorder {
	return &Recorder{opts: o}
}

// Capture は arecord を 1 回起動し、frames フレームずつチャンネル別に [-1,1) へ正規化して onBlock に渡す
// （channels[ch] がチャンネル ch の frames 個の値。スライスは次のブロックで上書きする）。
// arecord の出力が途切れたら（ctx のキャンセルで止めたときも）error を返す。
func (r *Recorder) Capture(ctx context.Context, frames int, onBlock func(channels [][]float64)) error {
	cmd := exec.CommandContext(ctx, "arecord", //nolint:gosec // 引数は flag 由来のオペレータ設定で外部入力ではない
		"-D", r.opts.Device,
		"-c", strconv.Itoa(r.opts.Channels),
		"-r", strconv.Itoa(r.opts.Rate),
		"-f", string(r.opts.Format),
		"-t", "raw",
		"-q",
	)

	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return fmt.Errorf("arecord stdout: %w", err)
	}

	if err := cmd.Start(); err != nil {
		return fmt.Errorf("arecord start: %w", err)
	}

	defer func() {
		if werr := cmd.Wait(); werr != nil {
			log.Printf("alsa: arecord exited: %v", werr)
		}
	}()

	log.Printf(
		"alsa: arecord started dev=%s rate=%d fmt=%s ch=%d",
		r.opts.Device,
		r.opts.Rate,
		r.opts.Format,
		r.opts.Channels,
	)

	return r.readBlocks(stdout, frames, onBlock)
}

// readBlocks は frames フレームずつ PCM を読み、チャンネル別に分けて onBlock に渡す。読めなくなったら error を返す。
func (r *Recorder) readBlocks(src io.Reader, frames int, onBlock func(channels [][]float64)) error {
	raw := make([]byte, frames*r.opts.Channels*r.opts.Format.bytesPerSample())

	channels := make([][]float64, r.opts.Channels)
	for ch := range channels {
		channels[ch] = make([]float64, frames)
	}

	for {
		if _, err := io.ReadFull(src, raw); err != nil {
			return fmt.Errorf("arecord read: %w", err)
		}

		for ch, dst := range channels {
			deinterleave(dst, raw, r.opts.Format, r.opts.Channels, ch)
		}

		onBlock(channels)
	}
}
