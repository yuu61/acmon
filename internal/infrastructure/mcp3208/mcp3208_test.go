package mcp3208

import (
	"errors"
	"testing"

	"periph.io/x/conn/v3"
	"periph.io/x/conn/v3/spi"
)

var errFakeSPI = errors.New("fake spi failure")

// fakeSPIConn は spi.Conn を満たすスタブ。最後の送信バイト列を記録し、
// 固定の受信バイト列を返す（fail なら失敗する）。MCP3208 のプロトコル（ビット組立・結果デコード）検証用。
type fakeSPIConn struct {
	lastW []byte
	resp  []byte
	fail  bool
}

func (f *fakeSPIConn) Tx(w, r []byte) error {
	f.lastW = append([]byte(nil), w...)

	if f.fail {
		return errFakeSPI
	}

	copy(r, f.resp)

	return nil
}

func (*fakeSPIConn) Duplex() conn.Duplex { return conn.Full }

func (*fakeSPIConn) String() string { return "fakeSPIConn" }

func (*fakeSPIConn) TxPackets(_ []spi.Packet) error { return nil }

// TestRead は単極性 3 バイト転送のコマンド組立とデコードを検証する。
// tx[0]=0x06|(ch>>2), tx[1]=(ch&3)<<6, 結果=((rx[1]&0x0F)<<8)|rx[2].
func TestRead(t *testing.T) {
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
		d := &Device{conn: f}

		val, err := d.Read(tc.ch)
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

// TestReadError は SPI の転送失敗を error として返すことを検証する。
func TestReadError(t *testing.T) {
	t.Parallel()

	d := &Device{conn: &fakeSPIConn{fail: true}}

	if _, err := d.Read(0); !errors.Is(err, errFakeSPI) {
		t.Errorf("err = %v, want errFakeSPI", err)
	}
}
