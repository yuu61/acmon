package presentation

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net/http"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// HTTP サーバのタイムアウト。
const (
	httpReadTimeout  = 5 * time.Second
	httpWriteTimeout = 10 * time.Second
)

// Server は /metrics を公開する HTTP サーバ。
type Server struct {
	srv *http.Server
}

// NewServer は addr で待ち受け、c のメトリクスと Go ランタイムのメトリクスを /metrics に出す Server を返す。
func NewServer(addr string, c prometheus.Collector) *Server {
	reg := prometheus.NewRegistry()
	reg.MustRegister(c)
	reg.MustRegister(collectors.NewGoCollector())

	mux := http.NewServeMux()
	mux.Handle("/metrics", promhttp.HandlerFor(reg, promhttp.HandlerOpts{}))
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		_, err := w.Write([]byte("acmon power quality exporter\n/metrics\n"))
		if err != nil {
			log.Printf("write /: %v", err)
		}
	})

	return &Server{srv: &http.Server{
		Addr:         addr,
		Handler:      mux,
		ReadTimeout:  httpReadTimeout,
		WriteTimeout: httpWriteTimeout,
	}}
}

// ListenAndServe は待ち受けを始め、止まるまで戻らない。Shutdown による停止は nil、それ以外の失敗は error を返す。
func (s *Server) ListenAndServe() error {
	log.Printf("listening on %s/metrics", s.srv.Addr)

	err := s.srv.ListenAndServe()
	if err != nil && !errors.Is(err, http.ErrServerClosed) {
		return fmt.Errorf("http server: %w", err)
	}

	return nil
}

// Shutdown は処理中のリクエストを ctx の期限まで待ってからサーバを止める。
func (s *Server) Shutdown(ctx context.Context) error {
	if err := s.srv.Shutdown(ctx); err != nil {
		return fmt.Errorf("server shutdown: %w", err)
	}

	return nil
}
