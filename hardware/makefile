# acmon HAT の基板データ生成・検査・発注ファイル出力
#
#   make          回路図を再生成し、配線済みの基板で ERC/DRC と発注ファイル出力（= make fab）
#   make sim      回路シミュレーション（不合格があれば失敗）
#   make help     ターゲット一覧
#
# KiCad 10 が入った Windows で、MSYS2 の make を PowerShell から実行する（README.md）。
# Python の lint 設定はリポジトリ直下の pyproject.toml を使う。

ifeq ($(OS),Windows_NT)
PYTHON ?= python
else
PYTHON ?= python3
endif
RUFF   ?= ruff
TOOLS  := tools
# 自動配線（Freerouting）の最大パス数
PASSES ?= 30

.DEFAULT_GOAL := fab
.PHONY: help sch check fab route sim lint fmt

help: ## このヘルプを表示する
	@grep -hE '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN { FS = ":.*## " } { printf "  %-7s %s\n", $$1, $$2 }'

sch: ## design.py から回路図を再生成する
	$(PYTHON) $(TOOLS)/gen_sch.py

check: sch ## 回路図を再生成し、期待ネットリスト（expected_nets.py）と照合する
	$(PYTHON) $(TOOLS)/check_netlist.py

fab: ## 回路図を再生成し、配線済みの基板で ERC/DRC と発注ファイル出力を行う
	$(PYTHON) $(TOOLS)/build.py --no-route

route: ## 基板を再生成して自動配線からやり直す（配線が変わるので目視確認をやり直すこと）
	$(PYTHON) $(TOOLS)/build.py --passes $(PASSES)

sim: ## 回路シミュレーション（KiCad 同梱の ngspice）でアナログ部の設計値を確かめる
	$(PYTHON) $(TOOLS)/sim.py

lint: ## ruff で静的解析と整形の確認をする
	$(RUFF) check .
	$(RUFF) format --check .

fmt: ## import を整列して ruff format で整形する
	$(RUFF) check --select I --fix .
	$(RUFF) format .
