package acmon

import (
	"context"
	"fmt"
	"log"
	"time"

	"periph.io/x/conn/v3/physic"
	"periph.io/x/conn/v3/spi"
	"periph.io/x/conn/v3/spi/spireg"
)

// MCP3208 の SPI プロトコル定数と読み出しの既定値。
const (
	mcp3208StartSingle = 0x06   // 開始ビット + 単極性モード選択
	mcp3208ChMask      = 0x07   // 有効チャンネル範囲(0..7)マスク
	mcp3208ChHiMask    = 0x03   // 上位2bit配置用の下位マスク
	mcp3208ResultMask  = 0x0F   // 12bit 変換結果の上位ニブルマスク
	mcp3208ChShift     = 6      // チャンネル下位2bitの配置シフト量
	mcp3208ByteShift   = 8      // 結果の上位/下位バイトを結合するシフト量
	mcp3208FrameBytes  = 3      // 1変換あたりの SPI 転送バイト数
	mcp3208FullScale   = 4096.0 // 12bit のコード数（Vin = code × VREF / 4096）
	spiBitsPerWord     = 8      // SPI ワード長[bit]
	supplyRateHz       = 1000   // 5V 監視の目標サンプルレート[SPS]
)

// AdcSampler は MCP3208 を SPI で読む唯一のゴルーチン。ZMPT 系統（-zmpt-source spi のとき、
// -zmpt-rate で高速に）と Pi の 5V 監視（約 1kSPS）を受け持つ。
type AdcSampler struct {
	cfg    *Config
	zmpt   *ZmptAnalyzer  // nil なら ZMPT 系統は SPI で読まない
	supply *SupplyMonitor // nil なら 5V 監視なし
}

// NewAdcSampler は MCP3208 サンプラを生成する。zmpt と supply の少なくとも一方は非 nil にする。
func NewAdcSampler(cfg *Config, zmpt *ZmptAnalyzer, supply *SupplyMonitor) *AdcSampler {
	return &AdcSampler{cfg: cfg, zmpt: zmpt, supply: supply}
}

// readMCP3208 は単発変換コマンドを送り、12bit 値(0..4095)を返す。
// 単極性: tx[0]=0x06|(ch>>2), tx[1]=(ch&3)<<6, 結果=((rx[1]&0x0F)<<8)|rx[2].
func readMCP3208(conn spi.Conn, ch int, tx, rx []byte) (int, error) {
	c := byte(ch) & mcp3208ChMask //nolint:gosec // ch は 0..7 でマスク済み、byte 範囲に収まる
	tx[0] = mcp3208StartSingle | (c >> 2)
	tx[1] = (c & mcp3208ChHiMask) << mcp3208ChShift
	tx[2] = 0x00

	err := conn.Tx(tx, rx)
	if err != nil {
		return 0, fmt.Errorf("mcp3208 tx: %w", err)
	}

	return (int(rx[1]&mcp3208ResultMask) << mcp3208ByteShift) | int(rx[2]), nil
}

// Run は SPI を開いてサンプリングループを回す。ctx のキャンセルで終了する。
func (a *AdcSampler) Run(ctx context.Context) error {
	conn, port, err := a.openSPI()
	if err != nil {
		return err
	}
	defer a.closePort(port)

	rate, supplyEvery := a.schedule()
	period := time.Second / time.Duration(rate)
	tx := make([]byte, mcp3208FrameBytes)
	rx := make([]byte, mcp3208FrameBytes)

	next := time.Now()
	if a.zmpt != nil {
		a.zmpt.reset(next)
	}

	log.Printf(
		"adc: started rate=%dSPS zmpt=%t (ch=%d window=%v) supply=%t (ch=%d)",
		rate, a.zmpt != nil, a.cfg.ADCChannel, a.cfg.ZmptWindow, a.supply != nil, a.cfg.SupplyChannel,
	)

	for tick := 0; ; tick = (tick + 1) % supplyEvery {
		if err := ctx.Err(); err != nil {
			return fmt.Errorf("adc run stopped: %w", err)
		}

		next = a.pace(next, period)
		a.readZmpt(conn, tx, rx)

		if tick == 0 {
			a.readSupply(conn, tx, rx)
		}
	}
}

// schedule はループの周期[SPS]と、5V 監視を何周期ごとに読むかを返す。
// ZMPT を読むときは -zmpt-rate で回し、その合間に約 1kSPS で 5V を読む。
func (a *AdcSampler) schedule() (int, int) {
	if a.zmpt == nil {
		return supplyRateHz, 1
	}

	return a.cfg.ZmptRate, max(a.cfg.ZmptRate/supplyRateHz, 1)
}

// readZmpt は ZMPT 系統のチャンネルを 1 回読んで窓に加える（ZMPT を SPI で読まないときは何もしない）。
// 読み出しに失敗したサンプルは捨てて取りこぼしに数える。
func (a *AdcSampler) readZmpt(conn spi.Conn, tx, rx []byte) {
	if a.zmpt == nil {
		return
	}

	ts := time.Now()

	v, err := readMCP3208(conn, a.cfg.ADCChannel, tx, rx)
	if err != nil {
		a.zmpt.countOverrun()

		return
	}

	a.zmpt.add(float64(v), ts)
}

// readSupply は 5V 監視のチャンネルを 1 回読む（5V 監視なしのときは何もしない）。
// 読み出しに失敗したサンプルは捨てる（低速の平均なので 1 個欠けても影響しない）。
func (a *AdcSampler) readSupply(conn spi.Conn, tx, rx []byte) {
	if a.supply == nil {
		return
	}

	ts := time.Now()

	v, err := readMCP3208(conn, a.cfg.SupplyChannel, tx, rx)
	if err == nil {
		a.supply.add(v, ts)
	}
}

// openSPI は SPI ポートを開いて接続を確立する。接続失敗時はポートを閉じてから返す。
//
//nolint:ireturn // periph API が spi.Conn / spi.PortCloser インターフェースを返すため不可避
func (a *AdcSampler) openSPI() (spi.Conn, spi.PortCloser, error) {
	p, err := spireg.Open(a.cfg.SPIPort)
	if err != nil {
		return nil, nil, fmt.Errorf("spi open: %w", err)
	}

	conn, err := p.Connect(physic.Frequency(a.cfg.SPIHz)*physic.Hertz, spi.Mode0, spiBitsPerWord)
	if err != nil {
		a.closePort(p)

		return nil, nil, fmt.Errorf("spi connect: %w", err)
	}

	return conn, p, nil
}

// closePort は SPI ポートを閉じ、失敗時はログに残す。
func (*AdcSampler) closePort(port spi.PortCloser) {
	if err := port.Close(); err != nil {
		log.Printf("adc: spi close: %v", err)
	}
}

// pace はデッドラインまで待機する簡易ペーサ。大きく遅延した場合は overrun を計上し、
// 基準時刻を現在時刻に再設定して返す（コアを焼かないため）。
func (a *AdcSampler) pace(next time.Time, period time.Duration) time.Time {
	next = next.Add(period)

	d := time.Until(next)
	if d > 0 {
		time.Sleep(d)
	} else if -d > period {
		if a.zmpt != nil {
			a.zmpt.countOverrun()
		}

		return time.Now()
	}

	return next
}
