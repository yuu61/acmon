// Package mcp3208 は MCP3208（12bit・8ch の逐次比較型 ADC）を periph の SPI で読むドライバ。
package mcp3208

import (
	"fmt"
	"log"

	"periph.io/x/conn/v3/physic"
	"periph.io/x/conn/v3/spi"
	"periph.io/x/conn/v3/spi/spireg"
	"periph.io/x/host/v3"
)

// FullScale は 12bit のコード数（Vin = code × VREF / 4096）。
const FullScale = 4096.0

// MCP3208 の SPI プロトコル定数。
const (
	startSingle    = 0x06 // 開始ビット + 単極性モード選択
	chMask         = 0x07 // 有効チャンネル範囲(0..7)マスク
	chHiMask       = 0x03 // 上位2bit配置用の下位マスク
	resultMask     = 0x0F // 12bit 変換結果の上位ニブルマスク
	chShift        = 6    // チャンネル下位2bitの配置シフト量
	byteShift      = 8    // 結果の上位/下位バイトを結合するシフト量
	frameBytes     = 3    // 1変換あたりの SPI 転送バイト数
	spiBitsPerWord = 8    // SPI ワード長[bit]
)

// Device は SPI で接続した MCP3208。送受信バッファを持つので 1 つのゴルーチンからだけ使う。
type Device struct {
	conn spi.Conn
	port spi.PortCloser
	tx   [frameBytes]byte
	rx   [frameBytes]byte
}

// Open は periph を初期化し、SPI ポート port（空なら最初のポート、例: /dev/spidev0.0）を
// クロック hz[Hz]・モード 0 で開く。使い終わったら Close する。
func Open(port string, hz int) (*Device, error) {
	if _, err := host.Init(); err != nil {
		return nil, fmt.Errorf("periph host init: %w", err)
	}

	p, err := spireg.Open(port)
	if err != nil {
		return nil, fmt.Errorf("spi open: %w", err)
	}

	conn, err := p.Connect(physic.Frequency(hz)*physic.Hertz, spi.Mode0, spiBitsPerWord)
	if err != nil {
		// 接続に失敗したポートは閉じておく。返すのは接続の失敗のほうなので、閉じる失敗はログに残すだけ
		if cerr := p.Close(); cerr != nil {
			log.Printf("mcp3208: spi close: %v", cerr)
		}

		return nil, fmt.Errorf("spi connect: %w", err)
	}

	return &Device{conn: conn, port: p}, nil
}

// Read は ch（0..7）の単発変換を行い、12bit 値(0..4095)を返す。
func (d *Device) Read(ch int) (int, error) {
	return read(d.conn, ch, d.tx[:], d.rx[:])
}

// Close は SPI ポートを閉じる。
func (d *Device) Close() error {
	if err := d.port.Close(); err != nil {
		return fmt.Errorf("spi close: %w", err)
	}

	return nil
}

// read は単発変換コマンドを送り、12bit 値(0..4095)を返す。
// 単極性: tx[0]=0x06|(ch>>2), tx[1]=(ch&3)<<6, 結果=((rx[1]&0x0F)<<8)|rx[2].
func read(conn spi.Conn, ch int, tx, rx []byte) (int, error) {
	c := byte(ch) & chMask //nolint:gosec // ch は 0..7 でマスク済み、byte 範囲に収まる
	tx[0] = startSingle | (c >> 2)
	tx[1] = (c & chHiMask) << chShift
	tx[2] = 0x00

	err := conn.Tx(tx, rx)
	if err != nil {
		return 0, fmt.Errorf("mcp3208 tx: %w", err)
	}

	return (int(rx[1]&resultMask) << byteShift) | int(rx[2]), nil
}
