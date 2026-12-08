// Package cli は acmon のコマンドライン・エントリ。フラグを解釈して設定を確定し、各層の部品を組み立てて
// （コンポジションルート）、SIGINT/SIGTERM まで動かす。
package cli

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"

	"acmon/internal/application"
	"acmon/internal/config"
	"acmon/internal/domain/spectrum"
	"acmon/internal/domain/supply"
	"acmon/internal/domain/vmid"
	"acmon/internal/domain/voltage"
	"acmon/internal/infrastructure/alsa"
	"acmon/internal/infrastructure/hrsleep"
	"acmon/internal/infrastructure/mcp3208"
	"acmon/internal/infrastructure/memstore"
	"acmon/internal/infrastructure/thermal"
	"acmon/internal/presentation"
)

// shutdownGracePeriod は停止時に処理中の HTTP リクエストを待つ時間。
const shutdownGracePeriod = 3 * time.Second

// Run はコマンドライン引数 args（os.Args と同じく args[0] はプログラム名）で acmon を起動し、
// SIGINT/SIGTERM で止まるまで動かす。-h なら使い方を表示して nil を返す。
// 引数を解釈できなければ ErrUsage を包んだ error、そのほか致命的な失敗は error を返す。
func Run(args []string) error {
	cfg, err := parseFlags(args, os.Stderr)
	if errors.Is(err, flag.ErrHelp) {
		return nil
	}

	if err != nil {
		return err
	}

	if err := cfg.Validate(); err != nil {
		return fmt.Errorf("flags: %w", err)
	}

	warnUncalibrated(cfg)

	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer cancel()

	return serve(ctx, cfg)
}

// serve は解析結果の置き場所・サンプラ・HTTP サーバを組み立てて動かし、ctx の終了か致命的な失敗まで戻らない。
func serve(ctx context.Context, cfg *config.Config) error {
	var (
		voltages    memstore.Latest[voltage.Snapshot]
		spectra     memstore.Latest[spectrum.Snapshot]
		zmptSpectra memstore.Latest[spectrum.Snapshot]
		supplies    memstore.Latest[supply.Snapshot]
		vmids       memstore.Latest[vmid.Snapshot]
	)

	srv := presentation.NewServer(
		cfg.Listen,
		presentation.NewCollector(&presentation.Sources{
			Voltage:      &voltages,
			Spectrum:     &spectra,
			ZmptSpectrum: &zmptSpectra,
			Supply:       &supplies,
			VMID:         &vmids,
			CPU:          thermal.CPU(),
		}),
	)

	// 致命的なバックグラウンド失敗(HTTP/ADC)を伝える経路。
	fatal := make(chan error, 2)

	spiVoltage, i2sVoltage := newVoltageServices(cfg, &voltages)

	if cfg.ADCEnabled() {
		if err := startADC(ctx, cfg, spiVoltage, adcMonitors{supply: &supplies, vmid: &vmids}, fatal); err != nil {
			return err
		}
	}

	if cfg.EnableSoundcard {
		startSoundcard(ctx, cfg, &spectra, &zmptSpectra, i2sVoltage)
	}

	go func() {
		fatal <- srv.ListenAndServe()
	}()

	select {
	case <-ctx.Done():
		log.Print("shutting down")

		return shutdown(ctx, srv)
	case err := <-fatal:
		return err
	}
}

// warnUncalibrated は ZMPT 系統の校正係数が未設定なら警告する。
func warnUncalibrated(cfg *config.Config) {
	if cfg.EnableZMPT && cfg.ZmptCal() <= 0 {
		log.Printf(
			"WARNING: %s が未設定です。voltage_rms は 0 になり、サグ/スウェル/停電の判定も無効です（README の校正手順を参照）",
			cfg.ZmptCalFlag(),
		)
	}
}

// newVoltageServices は ZMPT 系統の解析を作り、選んだ入力元のサンプラに渡す側だけを返す
// （戻り値は SPI 用、I2S 用の順。ZMPT 系統が無効なら両方 nil）。
func newVoltageServices(
	cfg *config.Config,
	out application.Publisher[voltage.Snapshot],
) (*application.VoltageService, *application.VoltageService) {
	switch {
	case cfg.ZmptOnSPI():
		return newVoltageService(cfg, out), nil
	case cfg.ZmptOnI2S():
		return nil, newVoltageService(cfg, out)
	default:
		return nil, nil
	}
}

func newVoltageService(
	cfg *config.Config,
	out application.Publisher[voltage.Snapshot],
) *application.VoltageService {
	s := voltageSettings(cfg)

	return application.NewVoltageService(voltage.NewAnalyzer(&s, time.Now), out)
}

// adcMonitors は ADC の低速のチャンネル（5V・VMID）の監視の結果の公開先。
type adcMonitors struct {
	supply application.Publisher[supply.Snapshot]
	vmid   application.Publisher[vmid.Snapshot]
}

// startADC は MCP3208 を開き、ADC サンプラ（ZMPT 系統と 5V・VMID の監視）を別ゴルーチンで起動する。
// vs が nil なら監視だけを行う。想定外の停止は fatal 経路へ送り、プロセスを終了させる。
func startADC(
	ctx context.Context,
	cfg *config.Config,
	vs *application.VoltageService,
	out adcMonitors,
	fatal chan<- error,
) error {
	dev, err := mcp3208.Open(cfg.SPIPort, cfg.SPIHz)
	if err != nil {
		return fmt.Errorf("adc: %w", err)
	}

	var ss *application.ChannelService[supply.Snapshot]
	if cfg.SupplyEnabled() {
		ss = application.NewChannelService(supply.NewMonitor(supplySettings(cfg)), out.supply)
	}

	var ms *application.ChannelService[vmid.Snapshot]
	if cfg.VMIDEnabled() {
		ms = application.NewChannelService(vmid.NewMonitor(vmidSettings(cfg)), out.vmid)
	}

	a := application.NewADCSampler(dev, hrsleep.Sleeper{}, adcSettings(cfg), vs, ss, ms)
	go func() {
		defer closeADC(dev)

		err := a.Run(ctx)
		if err != nil && ctx.Err() == nil {
			fatal <- fmt.Errorf("adc sampler stopped: %w", err)
		}
	}()

	return nil
}

// closeADC は MCP3208 を閉じ、失敗時はログに残す。
func closeADC(dev *mcp3208.Device) {
	if err := dev.Close(); err != nil {
		log.Printf("adc: %v", err)
	}
}

// startSoundcard はサウンドカード・サンプラを別ゴルーチンで起動する。失敗してもログのみで継続する。
// vs が非 nil なら R ch を ZMPT 系統として解析し、-zmpt-spectrum なら R ch をスペクトル解析して zmptSpectra に出す。
func startSoundcard(
	ctx context.Context,
	cfg *config.Config,
	spectra, zmptSpectra application.Publisher[spectrum.Snapshot],
	vs *application.VoltageService,
) {
	ss := application.NewSpectrumService(spectrum.NewAnalyzer(spectrumSettings(cfg), time.Now), spectra)

	var zs *application.SpectrumService
	if cfg.ZmptSpectrum {
		zs = application.NewSpectrumService(spectrum.NewAnalyzer(spectrumSettings(cfg), time.Now), zmptSpectra)
	}

	s := application.NewSoundcardSampler(alsa.NewRecorder(recorderOptions(cfg)), soundcardSettings(cfg), ss, vs, zs)

	go func() {
		err := s.Run(ctx)
		if err != nil && ctx.Err() == nil {
			log.Printf("soundcard sampler stopped: %v", err)
		}
	}()
}

// shutdown は猶予時間つきでサーバをグレースフルに停止する。ctx は終了済みなので、その値だけを引き継いで
// 猶予時間を新たに切る。
func shutdown(ctx context.Context, srv *presentation.Server) error {
	shutCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), shutdownGracePeriod)
	defer cancel()

	if err := srv.Shutdown(shutCtx); err != nil {
		return fmt.Errorf("shutdown: %w", err)
	}

	return nil
}
