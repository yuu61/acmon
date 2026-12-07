package application

import (
	"context"
	"errors"
	"testing"
	"time"

	"acmon/internal/domain/supply"
	"acmon/internal/domain/voltage"
	"acmon/internal/testkit"
)

// newVoltage は ADC（-zmpt-source spi 相当）の電圧解析と、その公開先の記録を返す。
func newVoltage(rate float64) (*VoltageService, *recorder[voltage.Snapshot]) {
	out := &recorder[voltage.Snapshot]{}
	a := voltage.NewAnalyzer(voltage.Settings{SampleRate: rate, Window: 200 * time.Millisecond}, time.Now)

	return NewVoltageService(a, out), out
}

// TestADCSchedule は ZMPT を読むとき VoltageRate で回して 5V を約 1kSPS で挟み、
// ZMPT を読まないときは 5V だけを 1kSPS で読むことを検証する。
func TestADCSchedule(t *testing.T) {
	t.Parallel()

	vs, _ := newVoltage(8000)

	withVoltage := NewADCSampler(&fakeADC{}, &fakeSleeper{}, ADCSettings{VoltageRate: 8000}, vs, nil)
	if rate, every := withVoltage.schedule(); rate != 8000 || every != 8 {
		t.Errorf("with zmpt: rate=%d every=%d, want 8000/8", rate, every)
	}

	// 1kSPS 未満なら 5V も毎周期読む（間引き間隔 0 で割らない）
	slow := NewADCSampler(&fakeADC{}, &fakeSleeper{}, ADCSettings{VoltageRate: 500}, vs, nil)
	if rate, every := slow.schedule(); rate != 500 || every != 1 {
		t.Errorf("slow zmpt: rate=%d every=%d, want 500/1", rate, every)
	}

	supplyOnly := NewADCSampler(&fakeADC{}, &fakeSleeper{}, ADCSettings{VoltageRate: 8000}, nil, nil)
	if rate, every := supplyOnly.schedule(); rate != SupplySampleRate || every != 1 {
		t.Errorf("supply only: rate=%d every=%d, want %d/1", rate, every, SupplySampleRate)
	}
}

// TestADCReads は 1 秒分の周期を回し、ZMPT（CH0）は毎周期、5V（CH7）は 8 周期に 1 回読まれ、
// それぞれの解析結果が正しいチャンネルの値から公開されることを検証する。
func TestADCReads(t *testing.T) {
	t.Parallel()

	const rate = 8000

	vs, vout := newVoltage(rate)
	sout := &recorder[supply.Snapshot]{}
	ss := NewSupplyService(supply.NewMonitor(supply.Settings{
		VoltsPerCount: 3.0 / 4096 * 2,
		MinVolts:      4.8,
		Window:        SupplySampleRate,
	}), sout)

	f := &fakeADC{}
	f.value[0] = 2048 // ZMPT: 一定値（交流なし）
	f.value[7] = 3413 // 5V 監視: 3413/4096 × 3.0V × 2 ≈ 5.0V

	a := NewADCSampler(f, &fakeSleeper{}, ADCSettings{VoltageChannel: 0, VoltageRate: rate, SupplyChannel: 7}, vs, ss)
	vs.restart(time.Now())

	_, every := a.schedule()

	for i := range rate {
		a.readVoltage()

		if i%every == 0 {
			a.readSupply()
		}
	}

	if f.reads[0] != 8000 || f.reads[7] != 1000 {
		t.Errorf("reads: ch0=%d ch7=%d, want 8000/1000", f.reads[0], f.reads[7])
	}

	if len(sout.got) != 1 {
		t.Fatalf("supply snapshots = %d, want 1 after 1000 samples", len(sout.got))
	}

	testkit.Approx(t, "supply volts", sout.got[0].Volts, 3413.0/4096*3.0*2, 1e-9)

	if len(vout.got) != 5 {
		t.Errorf("zmpt snapshots = %d, want 5 windows", len(vout.got))
	}
}

// TestADCReadError は ZMPT の読み出し失敗を取りこぼしに数え、値を窓に入れないことを検証する
// （失敗した 1 回を除いて、ちょうど窓のサンプル数だけ読めたところで窓が埋まる）。
func TestADCReadError(t *testing.T) {
	t.Parallel()

	vs, vout := newVoltage(8000)
	f := &fakeADC{}
	f.fails[0] = 1

	a := NewADCSampler(f, &fakeSleeper{}, ADCSettings{VoltageRate: 8000}, vs, nil)
	vs.restart(time.Now())
	a.readVoltage() // 失敗

	window := vs.analyzer.WindowSamples()
	for range window - 1 {
		a.readVoltage()
	}

	if len(vout.got) != 0 {
		t.Fatalf("window completed with %d good samples, want %d", window-1, window)
	}

	a.readVoltage()

	if len(vout.got) != 1 || vout.got[0].Overruns != 1 {
		t.Errorf("snapshots=%d, want 1 with overruns=1 (%+v)", len(vout.got), vout.got)
	}
}

// TestADCRunCanceled は ctx がキャンセル済みなら Run がすぐにその理由を返すことと、
// Sleeper の Pin を 1 回呼んで戻る前に解除することを検証する。
func TestADCRunCanceled(t *testing.T) {
	t.Parallel()

	ctx, cancel := context.WithCancel(t.Context())
	cancel()

	f := &fakeADC{}
	sl := &fakeSleeper{}

	err := NewADCSampler(f, sl, ADCSettings{}, nil, nil).Run(ctx)
	if !errors.Is(err, context.Canceled) {
		t.Errorf("err = %v, want context.Canceled", err)
	}

	if f.reads != [8]int{} {
		t.Errorf("reads = %v, want none", f.reads)
	}

	if sl.pins != 1 || sl.unpins != 1 {
		t.Errorf("pins=%d unpins=%d, want 1/1", sl.pins, sl.unpins)
	}
}

// pacePeriod は pace のテストの周期。1 秒にして、テストの実行にかかる時間が判定を左右しないようにする。
const pacePeriod = time.Second

// TestADCPaceOnTime は pace が、先行していれば次のデッドラインまで Sleeper で眠り、
// 1 周期以内の遅れなら眠らずにデッドラインを進める（続けて読んで追いつく）ことを検証する。
func TestADCPaceOnTime(t *testing.T) {
	t.Parallel()

	vs, _ := newVoltage(8000)
	sl := &fakeSleeper{}
	a := NewADCSampler(&fakeADC{}, sl, ADCSettings{VoltageRate: 8000}, vs, nil)

	ahead := time.Now()
	want := ahead.Add(pacePeriod)

	if got := a.pace(ahead, pacePeriod); !got.Equal(want) || len(sl.deadlines) != 1 || !sl.deadlines[0].Equal(want) {
		t.Errorf("ahead: got %v, deadlines %v, want sleep until %v", got, sl.deadlines, want)
	}

	slightlyLate := time.Now().Add(-3 * pacePeriod / 2) // デッドラインは半周期前
	want = slightlyLate.Add(pacePeriod)

	if got := a.pace(slightlyLate, pacePeriod); !got.Equal(want) || len(sl.deadlines) != 1 {
		t.Errorf("slightly late: got %v (deadlines %d), want %v without sleeping", got, len(sl.deadlines), want)
	}
}

// TestADCPaceOverrun は pace が、1 周期を超えて遅れたら眠らずに基準を今に置き直し、取りこぼしに数える
// （次に公開する窓に載る）ことを検証する。
func TestADCPaceOverrun(t *testing.T) {
	t.Parallel()

	vs, vout := newVoltage(1000)
	sl := &fakeSleeper{}
	a := NewADCSampler(&fakeADC{}, sl, ADCSettings{VoltageRate: 1000}, vs, nil)

	before := time.Now()

	farBehind := before.Add(-3 * pacePeriod) // デッドラインは 2 周期前
	if got := a.pace(farBehind, pacePeriod); got.Before(before) || len(sl.deadlines) != 0 {
		t.Errorf("far behind: got %v (deadlines %d), want reset to now without sleeping", got, len(sl.deadlines))
	}

	vs.restart(time.Now())

	for range vs.analyzer.WindowSamples() {
		a.readVoltage()
	}

	if len(vout.got) != 1 || vout.got[0].Overruns != 1 {
		t.Errorf("overruns: %+v, want 1 window with overruns=1", vout.got)
	}
}
