// Package memstore は解析結果の最新値をメモリに 1 つだけ保持する。書き手（サンプラ）と
// 読み手（Prometheus の scrape）が別のゴルーチンからロックなしで使える。
package memstore

import "sync/atomic"

// Latest は型 T の最新値を保持する。ゼロ値は「まだ値がない」状態としてそのまま使える。
// Load が返す値は全読み手で共有するので、読み手は書き換えないこと。
type Latest[T any] struct {
	p atomic.Pointer[T]
}

// Publish は v を最新値として差し替える。
func (l *Latest[T]) Publish(v T) {
	l.p.Store(&v)
}

// Load は最新値を返す。まだ Publish されていなければ nil。
func (l *Latest[T]) Load() *T {
	return l.p.Load()
}
