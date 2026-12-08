package application

import (
	"context"
	"fmt"
	"log"
	"time"

	"acmon/internal/domain/supply"
	"acmon/internal/domain/vmid"
)

// ADC の低速のチャンネルの目標サンプルレート[SPS]。
const (
	// SupplySampleRate は 5V 監視の目標サンプルレート[SPS]。数 ms の落ち込みを数えられるよう約 1 kSPS で読む。
	SupplySampleRate = 1000
	// VMIDSampleRate は VMID の監視の目標サンプルレート[SPS]。直流なので低くてよく、ZMPT の読み取りの合間の
	// SPI の読みを増やしすぎないよう 5V の 1/100 にする。
	VMIDSampleRate = 10
)

// ADCSettings は ADC サンプリングの設定。
type ADCSettings struct {
	VoltageChannel int // ZMPT 系統のチャンネル
	VoltageRate    int // ZMPT 系統の目標サンプルレート[SPS]
	SupplyChannel  int // 5V 監視のチャンネル
	VMIDChannel    int // VMID の監視のチャンネル
}

// ADCSampler は ADC を読む唯一のゴルーチン。ZMPT 系統（VoltageRate で高速に）と、
// Pi の 5V（約 1kSPS）・VMID（約 10SPS）の監視を受け持つ。周期は Sleeper で刻む。
type ADCSampler struct {
	adc      ADC
	sleep    Sleeper
	voltage  *VoltageService                  // nil なら ZMPT 系統は ADC で読まない
	supply   *ChannelService[supply.Snapshot] // nil なら 5V 監視なし
	vmid     *ChannelService[vmid.Snapshot]   // nil なら VMID の監視なし
	settings ADCSettings
}

// adcSchedule は ADC のループの周期と、5V・VMID を何周期ごとに読むか。
type adcSchedule struct {
	rate        int // ループの周期[SPS]
	supplyEvery int // 5V を読む間隔[周期]
	vmidEvery   int // VMID を読む間隔[周期]。supplyEvery の倍数で、ループの周期の番号はこれで一巡する
	vmidPhase   int // VMID を読む周期の番号。5V を読む周期の間に置き、1 周期の SPI の読みを増やしすぎない
}

// NewADCSampler は ADC サンプラを生成する。vs・ss・ms の少なくとも 1 つは非 nil にする。
func NewADCSampler(
	adc ADC,
	sleep Sleeper,
	s ADCSettings,
	vs *VoltageService,
	ss *ChannelService[supply.Snapshot],
	ms *ChannelService[vmid.Snapshot],
) *ADCSampler {
	return &ADCSampler{adc: adc, sleep: sleep, voltage: vs, supply: ss, vmid: ms, settings: s}
}

// Run はサンプリングループを回す。ctx のキャンセルで終了する。
// 呼び出したゴルーチンを Sleeper.Pin で精密に眠れる状態にしてから回し、戻るときに元に戻す。
func (a *ADCSampler) Run(ctx context.Context) error {
	unpin := a.sleep.Pin()
	defer unpin()

	sch := a.schedule()
	period := time.Second / time.Duration(sch.rate)

	next := time.Now()
	if a.voltage != nil {
		a.voltage.restart(next)
	}

	log.Printf(
		"adc: started rate=%dSPS zmpt=%t (ch=%d) supply=%t (ch=%d) vmid=%t (ch=%d)",
		sch.rate, a.voltage != nil, a.settings.VoltageChannel, a.supply != nil, a.settings.SupplyChannel,
		a.vmid != nil, a.settings.VMIDChannel,
	)

	for tick := 0; ; tick = (tick + 1) % sch.vmidEvery {
		if err := ctx.Err(); err != nil {
			return fmt.Errorf("adc run stopped: %w", err)
		}

		next = a.pace(next, period)
		a.step(sch, tick)
	}
}

// schedule はループの周期と、5V・VMID を読む間隔を返す。ZMPT を読むときは VoltageRate で回し、その合間に
// 約 1kSPS で 5V を、約 10SPS で VMID を読む。ZMPT を読まないときは 1kSPS で回す。
func (a *ADCSampler) schedule() adcSchedule {
	rate, supplyEvery := SupplySampleRate, 1
	if a.voltage != nil {
		rate = a.settings.VoltageRate
		supplyEvery = max(rate/SupplySampleRate, 1)
	}

	return adcSchedule{
		rate:        rate,
		supplyEvery: supplyEvery,
		vmidEvery:   supplyEvery * (SupplySampleRate / VMIDSampleRate),
		vmidPhase:   supplyEvery / 2,
	}
}

// step はループの 1 周期ぶん読む。ZMPT は毎周期、5V と VMID は schedule の間隔の周期で読む。
func (a *ADCSampler) step(sch adcSchedule, tick int) {
	a.readVoltage()

	if tick%sch.supplyEvery == 0 {
		a.readSupply()
	}

	if tick == sch.vmidPhase {
		a.readVMID()
	}
}

// readVoltage は ZMPT 系統のチャンネルを 1 回読んで窓に加える（ZMPT を ADC で読まないときは何もしない）。
// 読み出しに失敗したサンプルは捨てて取りこぼしに数える。
func (a *ADCSampler) readVoltage() {
	if a.voltage == nil {
		return
	}

	ts := time.Now()

	v, err := a.adc.Read(a.settings.VoltageChannel)
	if err != nil {
		a.voltage.countOverrun()

		return
	}

	a.voltage.add(float64(v), ts)
}

// readSupply は 5V 監視のチャンネルを 1 回読む（5V 監視なしのときは何もしない）。
// 読み出しに失敗したサンプルは捨てる（低速の平均なので 1 個欠けても影響しない）。
func (a *ADCSampler) readSupply() {
	if a.supply == nil {
		return
	}

	ts := time.Now()

	v, err := a.adc.Read(a.settings.SupplyChannel)
	if err == nil {
		a.supply.add(v, ts)
	}
}

// readVMID は VMID のチャンネルを 2 回続けて読み、2 回目の値を監視に流す（VMID の監視なしのときは何もしない）。
// MCP3208 の取り込み容量には直前に変換したチャンネル（ZMPT か 5V）の電荷が残り、切り替えた直後の変換はその電圧へ
// 引っ張られる（HAT の CH0 で約 0.17%。CH1 の前段の RC は CH0 と同じ）。直前に読む ZMPT は系統の周期に同期した
// 位相（8 kSPS なら 10 SPS で 60 Hz の 6 周期ごと）なので、平均しても消えない。そのため 1 回目は捨てる。
// 読み出しに失敗した値は捨てる。
func (a *ADCSampler) readVMID() {
	if a.vmid == nil {
		return
	}

	if _, err := a.adc.Read(a.settings.VMIDChannel); err != nil {
		return
	}

	ts := time.Now()

	v, err := a.adc.Read(a.settings.VMIDChannel)
	if err == nil {
		a.vmid.add(v, ts)
	}
}

// pace は次のデッドライン（next + period）まで Sleeper で眠り、そのデッドラインを返す。
// 遅れが 1 周期以内なら眠らずに続けて読んで追いつく。1 周期を超えて遅れたら overrun を計上し、
// 基準時刻を現在時刻に再設定して返す（追いつくために連続で読み続けてコアを焼かないため）。
func (a *ADCSampler) pace(next time.Time, period time.Duration) time.Time {
	next = next.Add(period)

	d := time.Until(next)
	if d > 0 {
		a.sleep.SleepUntil(next)
	} else if -d > period {
		if a.voltage != nil {
			a.voltage.countOverrun()
		}

		return time.Now()
	}

	return next
}
