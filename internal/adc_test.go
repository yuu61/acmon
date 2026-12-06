package acmon

import (
	"encoding/binary"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"periph.io/x/conn/v3"
	"periph.io/x/conn/v3/spi"
)

var errFakeSPI = errors.New("fake spi failure")

// fakeSPIConn は spi.Conn を満たすスタブ。最後の送信バイト列を記録し、
// 固定の受信バイト列を返す。MCP3208 のプロトコル（ビット組立・結果デコード）検証用。
type fakeSPIConn struct {
	lastW []byte
	resp  []byte
}

func (f *fakeSPIConn) Tx(w, r []byte) error {
	f.lastW = append([]byte(nil), w...)
	copy(r, f.resp)

	return nil
}

func (*fakeSPIConn) Duplex() conn.Duplex { return conn.Full }

func (*fakeSPIConn) String() string { return "fakeSPIConn" }

func (*fakeSPIConn) TxPackets(_ []spi.Packet) error { return nil }

// chanSPIConn は MCP3208 のコマンドからチャンネルを読み取り、チャンネルごとの固定値を返すスタブ。
// 読まれた回数をチャンネルごとに数える。fail が true のチャンネルは Tx が失敗する。
type chanSPIConn struct {
	value [mcp3208Channels]uint16
	reads [mcp3208Channels]int
	fail  [mcp3208Channels]bool
}

func (f *chanSPIConn) Tx(w, r []byte) error {
	ch := int((w[0]&0x01)<<2 | w[1]>>mcp3208ChShift)
	f.reads[ch]++

	if f.fail[ch] {
		return errFakeSPI
	}

	r[0] = 0
	binary.BigEndian.PutUint16(r[1:], f.value[ch]) // 結果の上位ニブルが r[1]、下位 8bit が r[2]

	return nil
}

func (*chanSPIConn) Duplex() conn.Duplex { return conn.Full }

func (*chanSPIConn) String() string { return "chanSPIConn" }

func (*chanSPIConn) TxPackets(_ []spi.Packet) error { return nil }

// TestReadMCP3208 は単極性 3 バイト転送のコマンド組立とデコードを検証する。
// tx[0]=0x06|(ch>>2), tx[1]=(ch&3)<<6, 結果=((rx[1]&0x0F)<<8)|rx[2].
func TestReadMCP3208(t *testing.T) {
	t.Parallel()

	cases := []struct {
		ch               int
		wantTx0, wantTx1 byte
	}{
		{0, 0x06, 0x00},
		{3, 0x06, 0xC0}, // ch3: 下位2bitを tx1 の上位へ
		{5, 0x07, 0x40}, // ch5: 最上位bitが tx0 側へ繰り上がる
		{7, 0x07, 0xC0},
	}

	for _, tc := range cases {
		// rx[1]=0xFA の上位ニブルはマスクで捨て、0x0ABC=2748 を得る。
		f := &fakeSPIConn{resp: []byte{0x00, 0xFA, 0xBC}}

		val, err := readMCP3208(f, tc.ch, make([]byte, 3), make([]byte, 3))
		if err != nil {
			t.Fatalf("ch %d: %v", tc.ch, err)
		}

		if f.lastW[0] != tc.wantTx0 || f.lastW[1] != tc.wantTx1 || f.lastW[2] != 0x00 {
			t.Errorf("ch %d: tx=% x, want [%x %x 00]", tc.ch, f.lastW, tc.wantTx0, tc.wantTx1)
		}

		if val != 0x0ABC {
			t.Errorf("ch %d: val=%d, want 2748", tc.ch, val)
		}
	}
}

// TestAdcSchedule は ZMPT を読むとき -zmpt-rate で回して 5V を約 1kSPS で挟み、
// ZMPT を読まないときは 5V だけを 1kSPS で読むことを検証する。
func TestAdcSchedule(t *testing.T) {
	t.Parallel()

	cfg := &Config{ZmptRate: 8000, ZmptWindow: 200 * time.Millisecond}

	var zo atomic.Pointer[ZmptSnapshot]

	withZmpt := NewAdcSampler(cfg, NewZmptAnalyzer(cfg, &zo), nil)
	if rate, every := withZmpt.schedule(); rate != 8000 || every != 8 {
		t.Errorf("with zmpt: rate=%d every=%d, want 8000/8", rate, every)
	}

	// 1kSPS 未満なら 5V も毎周期読む（間引き間隔 0 で割らない）
	slow := &Config{ZmptRate: 500, ZmptWindow: 200 * time.Millisecond}
	if rate, every := NewAdcSampler(slow, NewZmptAnalyzer(slow, &zo), nil).schedule(); rate != 500 || every != 1 {
		t.Errorf("slow zmpt: rate=%d every=%d, want 500/1", rate, every)
	}

	supplyOnly := NewAdcSampler(cfg, nil, nil)
	if rate, every := supplyOnly.schedule(); rate != supplyRateHz || every != 1 {
		t.Errorf("supply only: rate=%d every=%d, want %d/1", rate, every, supplyRateHz)
	}
}

// TestAdcReads は 1 秒分の周期を回し、ZMPT（CH0）は毎周期、5V（CH7）は 8 周期に 1 回読まれ、
// それぞれの解析器に正しいチャンネルの値が届くことを検証する。
func TestAdcReads(t *testing.T) {
	t.Parallel()

	cfg := &Config{
		ZmptSource:     ZmptSourceSPI,
		ZmptRate:       8000,
		ZmptWindow:     200 * time.Millisecond,
		ADCChannel:     0,
		SupplyChannel:  7,
		SupplyDivider:  2,
		ADCVref:        3.0,
		SupplyMinVolts: 4.8,
	}

	var (
		zo atomic.Pointer[ZmptSnapshot]
		so atomic.Pointer[SupplySnapshot]
	)

	a := NewAdcSampler(cfg, NewZmptAnalyzer(cfg, &zo), NewSupplyMonitor(cfg, &so))
	a.zmpt.reset(time.Now())

	f := &chanSPIConn{}
	f.value[0] = 2048 // ZMPT: 一定値（交流なし）
	f.value[7] = 3413 // 5V 監視: 3413/4096 × 3.0V × 2 ≈ 5.0V

	_, every := a.schedule()
	tx := make([]byte, mcp3208FrameBytes)
	rx := make([]byte, mcp3208FrameBytes)

	for i := range cfg.ZmptRate {
		a.readZmpt(f, tx, rx)

		if i%every == 0 {
			a.readSupply(f, tx, rx)
		}
	}

	if f.reads[0] != 8000 || f.reads[7] != 1000 {
		t.Errorf("reads: ch0=%d ch7=%d, want 8000/1000", f.reads[0], f.reads[7])
	}

	s := so.Load()
	if s == nil || !s.Valid {
		t.Fatal("supply snapshot not stored after 1000 samples")
	}

	approx(t, "supply volts", s.Volts, 3413.0/4096*3.0*2, 1e-9)

	if z := zo.Load(); z == nil || !z.Valid {
		t.Error("zmpt snapshot not stored after 5 windows")
	}
}

// TestAdcReadError は ZMPT の読み出し失敗を取りこぼしに数え、値を窓に入れないことを検証する。
func TestAdcReadError(t *testing.T) {
	t.Parallel()

	cfg := &Config{ZmptSource: ZmptSourceSPI, ZmptRate: 8000, ZmptWindow: 200 * time.Millisecond}

	var zo atomic.Pointer[ZmptSnapshot]

	a := NewAdcSampler(cfg, NewZmptAnalyzer(cfg, &zo), nil)
	f := &chanSPIConn{}
	f.fail[0] = true

	a.readZmpt(f, make([]byte, mcp3208FrameBytes), make([]byte, mcp3208FrameBytes))

	if a.zmpt.overruns != 1 || len(a.zmpt.raw) != 0 {
		t.Errorf("overruns=%d raw=%d, want 1/0", a.zmpt.overruns, len(a.zmpt.raw))
	}
}
