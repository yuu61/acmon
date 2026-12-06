package application

import (
	"context"
	"errors"
	"fmt"
)

var (
	errFakeADC     = errors.New("fake adc failure")
	errFakeCapture = errors.New("fake capture broken")
)

// fakeADC はチャンネルごとの固定値を返す ADC。読まれた回数をチャンネルごとに数え、
// fails[ch] が正のチャンネルはその回数だけ失敗する。
type fakeADC struct {
	value [8]int
	reads [8]int
	fails [8]int
}

func (f *fakeADC) Read(ch int) (int, error) {
	f.reads[ch]++

	if f.fails[ch] > 0 {
		f.fails[ch]--

		return 0, errFakeADC
	}

	return f.value[ch], nil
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
