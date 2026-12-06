// Package application は acmon のユースケースを受け持つ。入力元（ADC・サウンドカード）からサンプルを取り込み、
// ドメインの解析器（voltage・spectrum・supply）に流し、窓ごとの結果を公開する。
// 入出力はこのパッケージが定めるポート（ADC・AudioSource・Publisher）越しに行い、実装は infrastructure が持つ。
package application

import "context"

// ADC は多チャンネル ADC の単発変換を行うポート（MCP3208 を想定）。
type ADC interface {
	// Read はチャンネル ch を 1 回変換した値（カウント）を返す。
	Read(ch int) (int, error)
}

// AudioSource はサウンドカードから PCM を取り込むポート。
type AudioSource interface {
	// Capture は取り込みを 1 回始め、frames フレームずつチャンネル別に [-1,1) へ正規化した値を
	// onBlock に渡す（channels[ch] がチャンネル ch の値）。取り込みが途切れたら（ctx のキャンセルを含む）
	// error を返す。
	Capture(ctx context.Context, frames int, onBlock func(channels [][]float64)) error
}

// Publisher は解析結果の最新値を公開するポート。
type Publisher[T any] interface {
	// Publish は v を最新値として公開する。
	Publish(v T)
}
