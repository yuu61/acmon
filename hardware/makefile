# acmon の基板データ生成・検査・発注ファイル出力（測定 HAT と電源基板の 2 枚）
#
#   make          回路図を再生成し、配線済みの基板で ERC/DRC と発注ファイル出力（= make fab）
#   make sim      回路シミュレーション（不合格があれば失敗）
#   make asm      Pi・HAT・電源基板を重ねた完成予想の 3D（fab/acmon-asm-3d*.png）
#   make help     ターゲット一覧
#
# sch / check / fab / route は BOARDS の基板すべてに行う。1 枚だけなら
# make fab BOARDS=pwr、または make fab-pwr のように基板名を付ける。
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
# 対象の基板（tools/project.py の BOARDS。hat = 測定 HAT、pwr = 電源基板）
BOARDS ?= hat pwr
# 自動配線（Freerouting）の最大パス数。電源基板は固定配線だけなので使わない
PASSES ?= 30

SCH_TARGETS   := $(addprefix sch-,$(BOARDS))
CHECK_TARGETS := $(addprefix check-,$(BOARDS))
FAB_TARGETS   := $(addprefix fab-,$(BOARDS))
ROUTE_TARGETS := $(addprefix route-,$(BOARDS))

.DEFAULT_GOAL := fab
.PHONY: help sch check fab route sim asm lint fmt
.PHONY: $(SCH_TARGETS) $(CHECK_TARGETS) $(FAB_TARGETS) $(ROUTE_TARGETS)
# 各基板の工程は build/ と kicad-cli の設定フォルダ（build/kicad_docs）を共有するので、-j でも順に実行する
.NOTPARALLEL:

help: ## このヘルプを表示する
	@grep -hE '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN { FS = ":.*## " } { printf "  %-7s %s\n", $$1, $$2 }'

sch: $(SCH_TARGETS) ## design.py / design_pwr.py から回路図を再生成する

check: $(CHECK_TARGETS) ## 回路図を再生成し、期待ネットリスト（expected_nets*.py）と照合する

fab: $(FAB_TARGETS) ## 回路図を再生成し、配線済みの基板で ERC/DRC と発注ファイル出力を行う

route: $(ROUTE_TARGETS) ## 基板を再生成して配線からやり直す（HAT は自動配線が変わるので目視確認をやり直すこと）

# 各工程のスクリプトは環境変数 ACMON_BOARD で対象の基板を選ぶ（tools/project.py）
$(SCH_TARGETS): sch-%:
	ACMON_BOARD=$* $(PYTHON) $(TOOLS)/gen_sch.py

$(CHECK_TARGETS): check-%: sch-%
	ACMON_BOARD=$* $(PYTHON) $(TOOLS)/check_netlist.py

$(FAB_TARGETS): fab-%:
	$(PYTHON) $(TOOLS)/build.py --board $* --no-route

$(ROUTE_TARGETS): route-%:
	$(PYTHON) $(TOOLS)/build.py --board $* --passes $(PASSES)

sim: ## 回路シミュレーション（KiCad 同梱の ngspice）でアナログ部の設計値を確かめる
	$(PYTHON) $(TOOLS)/sim.py

asm: ## Pi・HAT・電源基板を重ねた完成予想の 3D 画像と組立の STEP（build/asm/）を出力する
	$(PYTHON) $(TOOLS)/assembly.py

lint: ## ruff で静的解析と整形の確認をする
	$(RUFF) check .
	$(RUFF) format --check .

fmt: ## import を整列して ruff format で整形する
	$(RUFF) check --select I --fix .
	$(RUFF) format .
