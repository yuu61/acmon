// Package hrsleep は ADC のサンプリング周期を刻む精密な待ち（application.Sleeper の実装）。
//
// Go の time.Sleep は Linux で 1 ms 未満の待ちを約 1 ms に切り上げる（ランタイムのタイマの刻み）ため、
// 8 kSPS（125 µs 周期）では約 1.85 kSPS しか出ない。Linux では clock_nanosleep を直接呼び、
// サンプリングのスレッドの timer slack を 1 ns にして、125 µs 周期でも遅れずに起きる。
// Linux 以外（開発機でのビルドとテスト）では time.Sleep で眠る。
package hrsleep

// Sleeper は精密な待ち。ゼロ値で使える。
type Sleeper struct{}
