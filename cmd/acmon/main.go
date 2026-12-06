// Package main は acmon 電力品質エクスポータのエントリポイント。
package main

import (
	"errors"
	"log"
	"os"

	"acmon/internal/cli"
)

// exitUsage はコマンドライン引数の誤りで終了するときの終了コード（flag パッケージの慣例）。
const exitUsage = 2

func main() {
	log.SetFlags(log.LstdFlags | log.Lmsgprefix)
	log.SetPrefix("acmon: ")

	err := cli.Run(os.Args)
	if errors.Is(err, cli.ErrUsage) {
		os.Exit(exitUsage) // 理由と使い方は表示済み
	}

	if err != nil {
		log.Fatalf("fatal: %v", err)
	}
}
