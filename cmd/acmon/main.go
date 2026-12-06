// Package main は acmon 電力品質エクスポータのエントリポイント。
package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os/signal"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"periph.io/x/host/v3"

	"acmon/internal"
)

const (
	httpReadTimeout     = 5 * time.Second
	httpWriteTimeout    = 10 * time.Second
	shutdownGracePeriod = 3 * time.Second
)

func main() {
	log.SetFlags(log.LstdFlags | log.Lmsgprefix)
	log.SetPrefix("acmon: ")

	if err := run(); err != nil {
		log.Fatalf("fatal: %v", err)
	}
}

// run はエクスポータ本体を起動し、シグナルによる終了まで動かす。致命的な失敗のみ error を返す。
func run() error {
	cfg := acmon.ParseFlags()
	if err := cfg.Validate(); err != nil {
		return fmt.Errorf("flags: %w", err)
	}

	warnUncalibrated(cfg)

	var (
		zmptPtr   atomic.Pointer[acmon.ZmptSnapshot]
		scPtr     atomic.Pointer[acmon.SoundcardSnapshot]
		supplyPtr atomic.Pointer[acmon.SupplySnapshot]
	)

	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer cancel()

	reg := prometheus.NewRegistry()
	reg.MustRegister(acmon.NewCollector(&zmptPtr, &scPtr, &supplyPtr))
	// 標準の process/go コレクタも付けておく。
	reg.MustRegister(collectors.NewGoCollector())

	// 致命的なバックグラウンド失敗(HTTP/ADC)を main へ伝える経路。
	fatal := make(chan error, 2)

	spiZmpt, i2sZmpt := newZmpt(cfg, &zmptPtr)

	if spiZmpt != nil || cfg.SupplyEnabled() {
		if err := startADC(ctx, cfg, spiZmpt, &supplyPtr, fatal); err != nil {
			return err
		}
	}

	if cfg.EnableSoundcard {
		startSoundcard(ctx, cfg, &scPtr, i2sZmpt)
	}

	srv := newServer(cfg.Listen, reg)
	go func() {
		fatal <- serve(srv)
	}()

	select {
	case <-ctx.Done():
		log.Print("shutting down")

		return shutdown(srv)
	case err := <-fatal:
		return err
	}
}

// warnUncalibrated は ZMPT 系統の校正係数が未設定なら警告する。
func warnUncalibrated(cfg *acmon.Config) {
	if cfg.EnableZMPT && cfg.ZmptCal() <= 0 {
		log.Printf(
			"WARNING: %s が未設定です。voltage_rms は 0 になり、サグ/スウェル判定も無効です（README の校正手順を参照）",
			cfg.ZmptCalFlag(),
		)
	}
}

// newZmpt は ZMPT 系統の解析器を作り、選んだ入力元のサンプラに渡す側だけを返す
// （戻り値は SPI 用、I2S 用の順。ZMPT 系統が無効なら両方 nil）。
func newZmpt(
	cfg *acmon.Config,
	out *atomic.Pointer[acmon.ZmptSnapshot],
) (*acmon.ZmptAnalyzer, *acmon.ZmptAnalyzer) {
	switch {
	case cfg.ZmptOnSPI():
		return acmon.NewZmptAnalyzer(cfg, out), nil
	case cfg.ZmptOnI2S():
		return nil, acmon.NewZmptAnalyzer(cfg, out)
	default:
		return nil, nil
	}
}

// startADC は periph を初期化し、MCP3208 サンプラ（ZMPT 系統と 5V 監視）を別ゴルーチンで起動する。
// zmpt が nil なら 5V 監視だけを行う。想定外の停止は fatal 経路へ送り、プロセスを終了させる。
func startADC(
	ctx context.Context,
	cfg *acmon.Config,
	zmpt *acmon.ZmptAnalyzer,
	supplyOut *atomic.Pointer[acmon.SupplySnapshot],
	fatal chan<- error,
) error {
	if _, err := host.Init(); err != nil {
		return fmt.Errorf("periph host init: %w", err)
	}

	var supply *acmon.SupplyMonitor
	if cfg.SupplyEnabled() {
		supply = acmon.NewSupplyMonitor(cfg, supplyOut)
	}

	a := acmon.NewAdcSampler(cfg, zmpt, supply)
	go func() {
		err := a.Run(ctx)
		if err != nil && ctx.Err() == nil {
			fatal <- fmt.Errorf("adc sampler stopped: %w", err)
		}
	}()

	return nil
}

// startSoundcard はサウンドカードサンプラを別ゴルーチンで起動する。失敗してもログのみで継続する。
// zmpt が非 nil なら R ch を ZMPT 系統として解析する。
func startSoundcard(
	ctx context.Context,
	cfg *acmon.Config,
	out *atomic.Pointer[acmon.SoundcardSnapshot],
	zmpt *acmon.ZmptAnalyzer,
) {
	s := acmon.NewSoundcardSampler(cfg, out, zmpt)
	go func() {
		err := s.Run(ctx)
		if err != nil && ctx.Err() == nil {
			log.Printf("soundcard sampler stopped: %v", err)
		}
	}()
}

// newServer は /metrics を公開する HTTP サーバを構築する。
func newServer(addr string, reg *prometheus.Registry) *http.Server {
	mux := http.NewServeMux()
	mux.Handle("/metrics", promhttp.HandlerFor(reg, promhttp.HandlerOpts{}))
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		_, err := w.Write([]byte("acmon power quality exporter\n/metrics\n"))
		if err != nil {
			log.Printf("write /: %v", err)
		}
	})

	return &http.Server{
		Addr:         addr,
		Handler:      mux,
		ReadTimeout:  httpReadTimeout,
		WriteTimeout: httpWriteTimeout,
	}
}

// serve は HTTP サーバを起動する。正常終了(ErrServerClosed)は nil、それ以外の失敗は error を返す。
func serve(srv *http.Server) error {
	log.Printf("listening on %s/metrics", srv.Addr)

	err := srv.ListenAndServe()
	if err != nil && !errors.Is(err, http.ErrServerClosed) {
		return fmt.Errorf("http server: %w", err)
	}

	return nil
}

// shutdown は猶予時間つきでサーバをグレースフルに停止する。
func shutdown(srv *http.Server) error {
	shutCtx, cancel := context.WithTimeout(context.Background(), shutdownGracePeriod)
	defer cancel()

	if err := srv.Shutdown(shutCtx); err != nil {
		return fmt.Errorf("server shutdown: %w", err)
	}

	return nil
}
