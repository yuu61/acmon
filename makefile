# acmon のビルド・検査・基板データ生成
#
#   make          lint・テストを通してから Pi 4/5 用バイナリを作る（= make all）
#   make help     ターゲット一覧
#
# GNU Make と POSIX sh が前提（Windows は MSYS2 の make を PowerShell から実行する）。
# 基板データ（hw / hw-route / hw-sim）は hardware/makefile に任せる。KiCad 10 が入った Windows でのみ動く。

GO            ?= go
GOLANGCI_LINT ?= golangci-lint
RUFF          ?= ruff
ifeq ($(OS),Windows_NT)
EXE           := .exe
else
EXE           :=
endif

BIN      := bin
PKG      := ./cmd/acmon
# 配布用バイナリ: デバッグ情報を落とし、ビルドしたマシンのパスを埋め込まない
RELEASE  := -trimpath -ldflags="-s -w"

.DEFAULT_GOAL := all
.PHONY: all help build pi pi32 test lint lint-go lint-py fmt tidy hw hw-route hw-sim clean

all: lint test pi ## lint・テストを通してから Pi 4/5（arm64）用バイナリを作る

help: ## このヘルプを表示する
	@grep -hE '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN { FS = ":.*## " } { printf "  %-9s %s\n", $$1, $$2 }'

# ---------------------------------------------------------------- Go

build: ## 開発機向けにビルドする → bin/acmon（SPI・ALSA は Linux でのみ動く）
	$(GO) build -o $(BIN)/acmon$(EXE) $(PKG)

pi: export CGO_ENABLED := 0
pi: export GOOS := linux
pi: export GOARCH := arm64
pi: ## Raspberry Pi 4/5（64bit OS）用 → bin/acmon-linux-arm64
	$(GO) build $(RELEASE) -o $(BIN)/acmon-linux-arm64 $(PKG)

pi32: export CGO_ENABLED := 0
pi32: export GOOS := linux
pi32: export GOARCH := arm
pi32: export GOARM := 7
pi32: ## Raspberry Pi（32bit OS）/ Zero 2 W 用 → bin/acmon-linux-armv7
	$(GO) build $(RELEASE) -o $(BIN)/acmon-linux-armv7 $(PKG)

test: ## Go の単体テスト
	$(GO) test ./...

tidy: ## go.mod / go.sum を整理する
	$(GO) mod tidy

# ---------------------------------------------------------------- 静的解析・整形

lint: lint-go lint-py ## 静的解析（Go: golangci-lint / Python: ruff）

# 開発機の OS 向けに加えて、配備先（Pi）の Linux 向けにも検査する（*_linux.go は Linux 向けでしか検査されない）。
lint-go:
	$(GOLANGCI_LINT) run ./...
	GOOS=linux $(GOLANGCI_LINT) run ./...

lint-py:
	$(RUFF) check .
	$(RUFF) format --check .

fmt: ## 整形する（Go: gofumpt・gci・golines / Python: import 整列と ruff format）
	$(GOLANGCI_LINT) fmt ./...
	$(RUFF) check --select I --fix .
	$(RUFF) format .

# ---------------------------------------------------------------- 基板（hardware/）

hw: ## 回路図を再生成し、配線済みの基板で ERC/DRC と発注ファイル出力を行う
	$(MAKE) -C hardware fab

hw-route: ## 基板を再生成して自動配線からやり直す（PASSES=30。配線が変わるので要目視確認）
	$(MAKE) -C hardware route

hw-sim: ## 回路シミュレーション（KiCad 同梱の ngspice）でアナログ部の設計値を確かめる
	$(MAKE) -C hardware sim

# ---------------------------------------------------------------- 掃除

# hardware/build/ は取得済みの Freerouting（freerouting.jar）を含むので消さない
clean: ## bin/ を消す
	rm -rf $(BIN)
