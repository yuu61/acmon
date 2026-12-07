package application

import (
	"context"
	"fmt"
	"log"
	"time"
)

// SupplySampleRate は 5V 監視の目標サンプルレート[SPS]。
const SupplySampleRate = 1000

// ADCSettings は ADC サンプリングの設定。
type ADCSettings struct {
	VoltageChannel int // ZMPT 系統のチャンネル
	VoltageRate    int // ZMPT 系統の目標サンプルレート[SPS]
	SupplyChannel  int // 5V 監視のチャンネル
}

// ADCSampler は ADC を読む唯一のゴルーチン。ZMPT 系統（VoltageRate で高速に）と
// Pi の 5V 監視（約 1kSPS）を受け持つ。周期は Sleeper で刻む。
type ADCSampler struct {
	adc      ADC
	sleep    Sleeper
	voltage  *VoltageService // nil なら ZMPT 系統は ADC で読まない
	supply   *SupplyService  // nil なら 5V 監視なし
	settings ADCSettings
}

// NewADCSampler は ADC サンプラを生成する。vs と ss の少なくとも一方は非 nil にする。
func NewADCSampler(adc ADC, sleep Sleeper, s ADCSettings, vs *VoltageService, ss *SupplyService) *ADCSampler {
	return &ADCSampler{adc: adc, sleep: sleep, voltage: vs, supply: ss, settings: s}
}

// Run はサンプリングループを回す。ctx のキャンセルで終了する。
// 呼び出したゴルーチンを Sleeper.Pin で精密に眠れる状態にしてから回し、戻るときに元に戻す。
func (a *ADCSampler) Run(ctx context.Context) error {
	unpin := a.sleep.Pin()
	defer unpin()

	rate, supplyEvery := a.schedule()
	period := time.Second / time.Duration(rate)

	next := time.Now()
	if a.voltage != nil {
		a.voltage.restart(next)
	}

	log.Printf(
		"adc: started rate=%dSPS zmpt=%t (ch=%d) supply=%t (ch=%d)",
		rate, a.voltage != nil, a.settings.VoltageChannel, a.supply != nil, a.settings.SupplyChannel,
	)

	for tick := 0; ; tick = (tick + 1) % supplyEvery {
		if err := ctx.Err(); err != nil {
			return fmt.Errorf("adc run stopped: %w", err)
		}

		next = a.pace(next, period)
		a.readVoltage()

		if tick == 0 {
			a.readSupply()
		}
	}
}

// schedule はループの周期[SPS]と、5V 監視を何周期ごとに読むかを返す。
// ZMPT を読むときは VoltageRate で回し、その合間に約 1kSPS で 5V を読む。
func (a *ADCSampler) schedule() (int, int) {
	if a.voltage == nil {
		return SupplySampleRate, 1
	}

	return a.settings.VoltageRate, max(a.settings.VoltageRate/SupplySampleRate, 1)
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
