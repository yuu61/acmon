package application

import (
	"context"
	"errors"
	"testing"
	"time"

	"acmon/internal/domain/supply"
	"acmon/internal/domain/vmid"
	"acmon/internal/domain/voltage"
	"acmon/internal/testkit"
)

// newVoltage は ADC（-zmpt-source spi 相当）の電圧解析と、その公開先の記録を返す。
func newVoltage(rate float64) (*VoltageService, *recorder[voltage.Snapshot]) {
	out := &recorder[voltage.Snapshot]{}
	a := voltage.NewAnalyzer(&voltage.Settings{SampleRate: rate, Window: 200 * time.Millisecond}, time.Now)

	return NewVoltageService(a, out), out
}

// TestADCSchedule は ZMPT を読むとき VoltageRate で回して 5V を約 1kSPS、VMID を約 10SPS で挟み（VMID は 5V の
// 周期の間）、ZMPT を読まないときは 1kSPS で回すことを検証する。
func TestADCSchedule(t *testing.T) {
	t.Parallel()

	vs, _ := newVoltage(8000)

	cases := []struct {
		name string
		rate int
		vs   *VoltageService
		want adcSchedule
	}{
		{
			name: "with zmpt",
			rate: 8000,
			vs:   vs,
			want: adcSchedule{rate: 8000, supplyEvery: 8, vmidEvery: 800, vmidPhase: 4},
		},
		// 1kSPS 未満なら 5V も毎周期読む（間引き間隔 0 で割らない）
		{name: "slow zmpt", rate: 500, vs: vs, want: adcSchedule{rate: 500, supplyEvery: 1, vmidEvery: 100}},
		{name: "no zmpt", rate: 8000, want: adcSchedule{rate: SupplySampleRate, supplyEvery: 1, vmidEvery: 100}},
	}

	for _, tc := range cases {
		a := NewADCSampler(&fakeADC{}, &fakeSleeper{}, ADCSettings{VoltageRate: tc.rate}, tc.vs, nil, nil)
		if got := a.schedule(); got != tc.want {
			t.Errorf("%s: %+v, want %+v", tc.name, got, tc.want)
		}
	}
}

// newMonitors は HAT の設定（VREF 3.0 V、5V は 1/2 分圧）の 5V と VMID の監視と、その公開先の記録を返す。
func newMonitors() (
	*ChannelService[supply.Snapshot], *recorder[supply.Snapshot],
	*ChannelService[vmid.Snapshot], *recorder[vmid.Snapshot],
) {
	sout := &recorder[supply.Snapshot]{}
	ss := NewChannelService(supply.NewMonitor(supply.Settings{
		VoltsPerCount: 3.0 / 4096 * 2,
		MinVolts:      4.8,
		Window:        SupplySampleRate,
	}), sout)

	mout := &recorder[vmid.Snapshot]{}
	ms := NewChannelService(vmid.NewMonitor(vmid.Settings{VoltsPerCount: 3.0 / 4096, Window: VMIDSampleRate}), mout)

	return ss, sout, ms, mout
}

// runSteps は a の schedule で n 周期ぶん step を回す。
func runSteps(a *ADCSampler, n int) {
	sch := a.schedule()
	for i := range n {
		a.step(sch, i%sch.vmidEvery)
	}
}

// TestADCReads は 1 秒分の周期を回し、ZMPT（CH0）は毎周期、5V（CH7）は 8 周期に 1 回、VMID（CH1）は 800 周期に
// 1 回（続けて 2 回読んで 1 回目は捨てる）読まれ、それぞれの解析結果が正しいチャンネルの値から公開されることを検証する。
func TestADCReads(t *testing.T) {
	t.Parallel()

	const rate = 8000

	vs, vout := newVoltage(rate)
	ss, sout, ms, mout := newMonitors()

	f := &fakeADC{}
	f.value[0] = 2048 // ZMPT: 一定値（交流なし）
	f.value[1] = 2051 // VMID: 2051/4096 × 3.0V ≈ 1.502V
	f.settle[1] = 2700
	f.value[7] = 3413 // 5V 監視: 3413/4096 × 3.0V × 2 ≈ 5.0V

	a := NewADCSampler(
		f,
		&fakeSleeper{},
		ADCSettings{VoltageChannel: 0, VoltageRate: rate, SupplyChannel: 7, VMIDChannel: 1},
		vs,
		ss,
		ms,
	)
	vs.restart(time.Now())

	runSteps(a, rate)

	if f.reads[0] != 8000 || f.reads[7] != 1000 || f.reads[1] != 20 {
		t.Errorf("reads: ch0=%d ch7=%d ch1=%d, want 8000/1000/20", f.reads[0], f.reads[7], f.reads[1])
	}

	if len(sout.got) != 1 || len(mout.got) != 1 {
		t.Fatalf("supply/vmid snapshots = %d/%d, want 1/1 after 1 s", len(sout.got), len(mout.got))
	}

	testkit.Approx(t, "supply volts", sout.got[0].Volts, 3413.0/4096*3.0*2, 1e-9)
	testkit.Approx(t, "vmid volts", mout.got[0].Volts, 2051.0/4096*3.0, 1e-9)

	if len(vout.got) != 5 {
		t.Errorf("zmpt snapshots = %d, want 5 windows", len(vout.got))
	}
}

// TestADCMonitorsOnly は ZMPT を ADC で読まないとき（-zmpt-source i2s）、5V を 1kSPS、VMID を 10SPS で読み
// （同じ周期に重なる）、VMID の 1 回目の読みが失敗したらその回は捨てることを検証する。
func TestADCMonitorsOnly(t *testing.T) {
	t.Parallel()

	ss, sout, ms, mout := newMonitors()

	f := &fakeADC{}
	f.value[1] = 2048
	f.value[7] = 3413
	f.fails[1] = 1 // 最初の VMID の 1 回目が失敗 → その回は 2 回目を読まない

	a := NewADCSampler(f, &fakeSleeper{}, ADCSettings{SupplyChannel: 7, VMIDChannel: 1}, nil, ss, ms)
	runSteps(a, 2*SupplySampleRate)

	if f.reads[7] != 2000 || f.reads[1] != 39 {
		t.Errorf("reads: ch7=%d ch1=%d, want 2000/39", f.reads[7], f.reads[1])
	}

	if len(sout.got) != 2 || len(mout.got) != 1 {
		t.Fatalf("supply/vmid snapshots = %d/%d, want 2/1 (19 good VMID reads in 2 s)", len(sout.got), len(mout.got))
	}

	testkit.Approx(t, "vmid volts", mout.got[0].Volts, 1.5, 1e-9)
}

// TestADCReadError は ZMPT の読み出し失敗を取りこぼしに数え、値を窓に入れないことを検証する
// （失敗した 1 回を除いて、ちょうど窓のサンプル数だけ読めたところで窓が埋まる）。
func TestADCReadError(t *testing.T) {
	t.Parallel()

	vs, vout := newVoltage(8000)
	f := &fakeADC{}
	f.fails[0] = 1

	a := NewADCSampler(f, &fakeSleeper{}, ADCSettings{VoltageRate: 8000}, vs, nil, nil)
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

	err := NewADCSampler(f, sl, ADCSettings{}, nil, nil, nil).Run(ctx)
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
	a := NewADCSampler(&fakeADC{}, sl, ADCSettings{VoltageRate: 8000}, vs, nil, nil)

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
	a := NewADCSampler(&fakeADC{}, sl, ADCSettings{VoltageRate: 1000}, vs, nil, nil)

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
