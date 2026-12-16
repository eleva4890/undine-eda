# Undine in this codespace

[日本語](#日本語) below.

Undine is already running here, on port 8700. This window is VS Code; Undine itself opens in a browser tab.

## Open Undine

1. If a browser tab with Undine opened by itself, use it. Otherwise:
2. Open the **Ports** tab in the panel at the bottom (next to **Terminal**). If the panel is hidden, press
   <kbd>Ctrl</kbd>+<kbd>`</kbd> (<kbd>Ctrl</kbd>+<kbd>@</kbd> on a Japanese keyboard) or choose **View > Terminal**.
3. Find the row **Undine (8700)** and click the globe icon (**Open in Browser**) in its **Forwarded Address**
   cell.

If the page does not load yet, wait a few seconds and reload it: the server starts with the codespace. To check it,
run `curl -s http://127.0.0.1:8700/api/health` in the terminal; it prints a line of JSON once the server is up.

The port is private: only you, signed in to GitHub, can open it. Undine has no sign-in of its own yet, so do not make
the port public.

## What is in it

Pick a project in the project menu at the top left of Undine.

| Project | What to look at |
|---|---|
| `demo` | the inverter of the tutorial in library `mylib`: its schematic, symbol, testbench `tb_inv` and LVS-clean layout |
| `sky130_ip` | [kadomoto-lab/sky130_ip](https://github.com/kadomoto-lab/sky130_ip): library `sky130_ana_ip` (28 analog cells: OTAs, comparators, a bandgap, an LDO, DACs, oscillators, ...) with schematics, layouts, testbenches and specs, plus 12 faster behavioural stand-ins (`<cell>_beh`) for system simulations, and library `sky130_dig_ip` (34 digital cells: an RV32I CPU, APB peripherals, FIFOs, a RAM, ...) with RTL, testbenches and layouts. Each library's **README.md**, the first row when you expand it, says what every cell does and why it is built that way |
| `sky130_soc` | [kadomoto-lab/sky130_soc](https://github.com/kadomoto-lab/sky130_soc): three tape-out-ready designs built from `sky130_ip`'s cells, with specs, testbenches, layouts and sign-off evidence: library `soc_tt_sar` (an 8-bit SAR ADC) and library `soc_tt_pll` (an integer-N PLL), each a Tiny Tapeout analog tile, and library `soc_cf_mcu` (an RV32I microcontroller for ChipFoundry's Caravel); library `soc_tt_bgr` is a bandgap tile made with the project's kit, which starts a new SoC from these. Nothing has been fabricated; the project's **README.md** says what was checked |

Things to try:

- Open a cell of `sky130_ana_ip`, such as `ana_ota_5t`: its cell page lists its specs and testbenches. Open the
  testbench `tb_ana_ota_5t`, open the **Simulate** tab in the side panel and click **Run ngspice**, or measure every spec of the cell in the
  terminal: `undine call check_specs --project sky130_ip lib=sky130_ana_ip cell=ana_ota_5t`.
- Open the SAR ADC tile `tt_sar8` in `soc_tt_sar` and its layout, or run the microcontroller's Wishbone testbench in
  the terminal: `undine call run_rtl_sim --project sky130_soc lib=soc_cf_mcu cell=tb_cf_mcu_wb`. LibreLane, the
  shuttles' prechecks and the RISC-V compiler are not in this codespace, so those steps of `sky130_soc` do not run here
  ([what does not run](https://kadomoto-lab.github.io/undine-eda/getting-started/install/#docker)).
- Draw your own cell: [Your first cell: an inverter](https://kadomoto-lab.github.io/undine-eda/tutorials/inverter/).
- Connect an AI agent: [Connect an AI agent](https://kadomoto-lab.github.io/undine-eda/getting-started/connect-ai/).

The files on the left are Undine's source code. You do not need them to use Undine. Your projects are in
`~/undine-projects`, not in this folder.

## The terminal

The terminal has Undine's command line: `undine doctor` checks the tools, and `undine call TOOL key=value ...` runs
the same tools an agent uses, such as `undine call list_cells --project sky130_ip`. The docs' `pixi run ...` works too.

## When you are done

A running codespace uses your compute quota, and a stopped one still uses your storage quota (the image is about
4.3 GB). Delete the codespace at <https://github.com/codespaces> when you no longer need it. Your projects go with it,
so push anything you want to keep to a git repository first.

---

## 日本語

Undine はこの codespace のポート 8700 ですでに動いています。この画面は VS Code で、Undine はブラウザの別タブで開きます。

### Undine を開く

1. Undine のタブが自動で開いていれば、それを使ってください。開いていなければ、次の手順で開きます。
2. 下のパネルの **ポート**(Ports)タブ(**ターミナル** の隣)を開きます。パネルが隠れているときは <kbd>Ctrl</kbd>+<kbd>`</kbd>
   (日本語キーボードでは <kbd>Ctrl</kbd>+<kbd>@</kbd>)を押すか、メニューの **表示 > ターミナル** を選びます。
3. **Undine (8700)** の行の **転送されたアドレス**(Forwarded Address)にある地球のアイコン(**ブラウザーで開く**、Open in Browser)をクリックします。

まだ表示されないときは、数秒待ってから再読み込みしてください。サーバーは codespace と一緒に起動します。確認するには、
ターミナルで `curl -s http://127.0.0.1:8700/api/health` を実行します。サーバーが動いていれば JSON が 1 行表示されます。

ポートはプライベートなので、GitHub にサインインした本人しか開けません。Undine にはまだ独自のサインインがないので、ポートを公開しないでください。

### 入っているもの

Undine の左上のプロジェクトメニューでプロジェクトを選びます。

| プロジェクト | 見どころ |
|---|---|
| `demo` | チュートリアルのインバータ(ライブラリ `mylib`)。回路図、シンボル、テストベンチ `tb_inv`、LVS を通るレイアウト |
| `sky130_ip` | [kadomoto-lab/sky130_ip](https://github.com/kadomoto-lab/sky130_ip)。ライブラリ `sky130_ana_ip`(アナログ 28 セル: OTA、コンパレータ、バンドギャップ、LDO、DAC、発振器など。回路図、レイアウト、テストベンチ、スペック付き。システムシミュレーション用の高速な振る舞いモデル `<cell>_beh` 12 個も付属)と、ライブラリ `sky130_dig_ip`(デジタル 34 セル: RV32I CPU、APB 周辺回路、FIFO、RAM など。RTL、テストベンチ、レイアウト付き)。各ライブラリを展開した最初の行の **README.md** に、セルごとの役割と設計の理由が書いてあります |
| `sky130_soc` | [kadomoto-lab/sky130_soc](https://github.com/kadomoto-lab/sky130_soc)。`sky130_ip` のセルから作った、テープアウトできる状態の 3 つの設計(スペック、テストベンチ、レイアウト、サインオフの記録付き)。ライブラリ `soc_tt_sar`(8 ビット SAR ADC)とライブラリ `soc_tt_pll`(整数分周 PLL)はどちらも Tiny Tapeout のアナログタイル、ライブラリ `soc_cf_mcu` は ChipFoundry の Caravel 向けの RV32I マイコンです。ライブラリ `soc_tt_bgr` は、これらから新しい SoC を始めるプロジェクトのキットで作ったバンドギャップのタイルです。製造はしていません。何を確かめたかはプロジェクトの **README.md** にあります |

試してみること:

- `sky130_ana_ip` のセル(たとえば `ana_ota_5t`)を開く。セルのページにスペックとテストベンチが並んでいます。テストベンチ
  `tb_ana_ota_5t` を開き、サイドパネルの **シミュレーション** タブで **ngspice を実行** をクリックするか、ターミナルでセルのスペックをすべて測ります:
  `undine call check_specs --project sky130_ip lib=sky130_ana_ip cell=ana_ota_5t`。
- `soc_tt_sar` の SAR ADC タイル `tt_sar8` とそのレイアウトを開く。または、ターミナルでマイコンの Wishbone のテストベンチを実行する:
  `undine call run_rtl_sim --project sky130_soc lib=soc_cf_mcu cell=tb_cf_mcu_wb`。LibreLane、シャトルのプリチェック、RISC-V
  コンパイラはこの codespace にないので、`sky130_soc` のそれらの手順はここでは動きません
  ([動かないもの](https://kadomoto-lab.github.io/undine-eda/ja/getting-started/install/#docker))。
- 自分でセルを描く: [最初のセル: インバータを回路図から LVS まで](https://kadomoto-lab.github.io/undine-eda/ja/tutorials/inverter/)。
- AI エージェントをつなぐ: [AI エージェントをつなぐ](https://kadomoto-lab.github.io/undine-eda/ja/getting-started/connect-ai/)。

左に並んでいるファイルは Undine のソースコードで、Undine を使うのには必要ありません。プロジェクトはこのフォルダではなく
`~/undine-projects` にあります。

### ターミナル

ターミナルでは Undine のコマンドラインが使えます。`undine doctor` はツールを確認し、`undine call TOOL key=value ...` はエージェントと同じ
ツールを実行します(例: `undine call list_cells --project sky130_ip`)。ドキュメントの `pixi run ...` もそのまま動きます。

### 使い終わったら

codespace は動いている間は計算時間の枠を、停止していてもストレージの枠を使います(イメージは約 4.3 GB)。不要になったら
<https://github.com/codespaces> で削除してください。プロジェクトも一緒に消えるので、残したいものは先に git リポジトリへ push してください。
