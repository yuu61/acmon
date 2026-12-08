package application

import (
	"context"
	"errors"
	"fmt"
	"time"
)

var (
	errFakeADC     = errors.New("fake adc failure")
	errFakeCapture = errors.New("fake capture broken")
)

// fakeADC はチャンネルごとの固定値を返す ADC。読まれた回数をチャンネルごとに数え、
// fails[ch] が正のチャンネルはその回数だけ失敗する。settle[ch] が 0 でないチャンネルは、奇数回目の読みで
// value[ch] の代わりに settle[ch] を返す（チャンネルを切り替えた直後の、前のチャンネルに引っ張られた読みの代わり）。
type fakeADC struct {
	value  [8]int
	settle [8]int
	reads  [8]int
	fails  [8]int
}

func (f *fakeADC) Read(ch int) (int, error) {
	f.reads[ch]++

	if f.fails[ch] > 0 {
		f.fails[ch]--

		return 0, errFakeADC
	}

	if f.settle[ch] != 0 && f.reads[ch]%2 == 1 {
		return f.settle[ch], nil
	}

	return f.value[ch], nil
}

// fakeSleeper は眠らずに、待つよう頼まれた時刻と Pin・解除の回数を記録する Sleeper。
type fakeSleeper struct {
	deadlines []time.Time
	pins      int
	unpins    int
}

func (f *fakeSleeper) Pin() func() {
	f.pins++

	return func() { f.unpins++ }
}

func (f *fakeSleeper) SleepUntil(deadline time.Time) {
	f.deadlines = append(f.deadlines, deadline)
}

// recorder は公開された値を順に記録する Publisher。events を共有すると、複数の公開先の順序も記録できる。
type recorder[T any] struct {
	name   string
	events *[]string
	got    []T
}

func (r *recorder[T]) Publish(v T) {
	r.got = append(r.got, v)

	if r.events != nil {
		*r.events = append(*r.events, r.name)
	}
}

// fakeSource は Capture の呼び出しごとに、決めておいたブロック列を渡してから途切れる AudioSource。
// 最後の呼び出しでは cancel してから ctx のエラーを返す（Run を終わらせるため）。
type fakeSource struct {
	calls  [][][][]float64 // 呼び出し → ブロック → チャンネル → サンプル
	n      int             // これまでの呼び出し回数
	cancel context.CancelFunc
}

func (f *fakeSource) Capture(ctx context.Context, _ int, onBlock func(channels [][]float64)) error {
	call := f.n
	f.n++

	for _, block := range f.calls[call] {
		onBlock(block)
	}

	if f.n == len(f.calls) {
		f.cancel()

		return fmt.Errorf("fake capture: %w", ctx.Err())
	}

	return errFakeCapture
}
