<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a> &nbsp;·&nbsp; <strong>日本語</strong> &nbsp;·&nbsp; <a href="README.ko.md">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=ja"><img src="assets/lemvo-cover.png" alt="Lemvo · Claude Code &amp; Codex CLI" width="100%"></a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=ja">公式サイト</a> &nbsp;·&nbsp; <a href="#quickstart">はじめに</a> &nbsp;·&nbsp; <a href="#example">実験例</a> &nbsp;·&nbsp; <a href="#research-tools">文献検索</a> &nbsp;·&nbsp; <a href="#run-modes">実行モード</a> &nbsp;·&nbsp; <a href="#commands">スキル</a> &nbsp;·&nbsp; <a href="demonstration/">デモ</a></p>

# Lemvo

**Claude Code と Codex CLI で研究を進めるためのツールです。** 研究の問い、論文、手元のコード、途中まで進んだ実験。どこからでも始められます。Lemvo は比較実験を設計し、手元の計算環境で実行して、得られた結果から次の一手を考えます。

どちらの CLI でも [Research Orchestrator](codex/skills/research-orchestrator/SKILL.md) が **114 のスキル**を使い分けます。実際の実行条件、変更点、結論の根拠はプロジェクトに残ります。節目ごとに方針を確認することも、許可した範囲で [Linux の常駐コントローラー](#run-modes)に任せることもできます。

**[3.6 の新機能](CHANGELOG.md)** · [Lemvo Lens](#research-tools) で最新の論文から手法が効く仕組みや既知の弱点を探せます。[Lemvo Peers](#research-tools) では、ベースライン選定や実験設計の参考になる採択論文を検索できます。

<a id="quickstart"></a>

## はじめに

利用する CLI にログインしてから、Linux または WSL2 の Bash で**いずれか一方**の手順を実行してください。インストーラーは同名のファイルをバックアップし、スキルとユーザー単位の研究用設定を導入します。

**Claude Code**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

**Codex CLI**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex
bash setup.sh install
```

**研究プロジェクトのディレクトリ**で `claude` または `codex` を起動し、研究したいことを普段の言葉で伝えます。

> 画像のぼけが手書き数字の認識に与える影響を調べたい。まず CPU でベースラインを測り、ぼけの強さが変わっても精度を維持できる学習方法を探してほしい。

案内に従って `guided` か `unattended` を選びます。既存の実装があればパスと比較したい条件を伝えます。研究を再開するには、元のディレクトリを開いて結果の続きを依頼します。

<a id="core-capabilities"></a>

### 状況に合わせた依頼例

| 手元にあるもの | 依頼の例 |
|---|---|
| 研究テーマ | 関連の深い手法を比べて、手元のデータで検証できる見解の違いを探して。 |
| 論文 | 手法を読み、検証可能な仮定を一つ挙げて、実装のどこを変えるか示して。 |
| 動くコード | ベースラインを再現し、同じ評価条件で変更の効果を比較して。 |
| 途中の実験 | 終了した実験を比較して、次の計画を変えるだけの発見があるか調べて。 |

<a id="example"></a>
<a id="one-workflow-two-nested-loops"></a>

## 一つの実験から見る二つのループ

[Codex の実行記録](demonstration/example/)では、ぼかした例を加えて学習すると、ぼけた手書き数字の認識精度が上がるかを調べました。UCI の手書き数字の 8×8 特徴量をガウス平滑化し、RBF カーネルの SVM で分類しました。

**内側のループ · 変更して測る。** 評価時と同じ強さのぼけを学習例に加えると、開発セットでの正解率は 91.76% から 98.04% に上がりました。

**外側のループ · 結果から問い直す。** 想定より強くぼけた場合はどうでしょう。そこで、開発セットのぼけを三段階に変えて、二つの学習方法を比較しました。

| 学習時のデータ拡張 | σ = 0.5 | σ = 0.8 | σ = 1.1 | 平均正解率 |
|---|---:|---:|---:|---:|
| 強さを固定 | **99.09%** | **98.04%** | 91.63% | 96.25% |
| 複数の強さ | 98.04% | 96.86% | **96.99%** | **97.30%** |

想定条件では強さを固定した方が高精度でした。ぼけの強さが変わる状況を考え、平均で優れた後者を選びました。独立したテストセットで σ = 0.8 に固定して測ると、元データだけで学習したベースラインの **90.26%** に対して **93.77%**。**1,797 件で誤りが 63 件減少**しました。このデータセットで合成したぼけについての結果です。実際のカメラのピントずれは今後の検証課題です。

[実験コード](demonstration/example/outer_trial.py) · [比較グラフ](demonstration/example/comparison.png) · [測定結果](demonstration/example/results.json) · [再生とライブ実行](demonstration/)

記録の再生にモデル呼び出しは不要です。新しいライブ実験には設定済みの Codex アカウントを使います。

<a id="research-tools"></a>
<a id="from-literature-to-an-actionable-idea"></a>

## 論文から実験へ

**Lemvo Lens** は新しい研究を検索し、手法の仕組み、根拠となる論文、失敗しやすい条件をまとめたカードを取得します。**Lemvo Peers** は採択論文のローカル目録を会議と年で検索します。近い研究は直接比較する候補になります。原論文の手法や限界を読んでから、実装の変更点を決めます。

<details>
<summary><strong>プロジェクトから Lens と Peers を使う</strong></summary>

利用する CLI のパスを指定します。例では Codex を使います。

```bash
T="$HOME/.codex/skills/research-orchestrator/templates"     # Codex CLI
# T="$HOME/.claude/skills/research-orchestrator/templates"  # Claude Code
```

Lens は外部サービスを利用するため、公開できる英語の学術用語だけを入力してください。採択論文の検索には[目録](https://github.com/mikutyan4/P-Accept/tree/main/data/presets)を別途用意します。`manifest.json` と圧縮データのあるフォルダーを `LEMVO_PEER_CATALOG_DIR` に指定するか、`~/.lemvo/peer-catalog/` に配置します。

```bash
python3 "$T/lemvo-lens.py" scout "handwritten digit recognition blur robustness" \
  --peers 5 --save literature/scout-initial.md
python3 "$T/lemvo-peers.py" search "handwritten digit recognition" \
  --venue CVPR --year 2025 --limit 5
```

二つ目のコマンドはローカルで動作します。任意で要旨を取得する場合は外部検索を使います。サービスや目録を利用できない場合も、手元の資料や実験結果をもとに仮説を立てられます。

</details>

<details>
<summary><strong>オプションの arXiv MCP 全文検索</strong></summary>

[uv](https://docs.astral.sh/uv/getting-started/installation/) を導入し、検索サーバーをインストールします。

```bash
uv tool install arxiv-mcp-server
```

Claude Code では、必要に応じて実行ファイルのパスを変更します。

```bash
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"
```

Codex CLI では、一度ログインしてから `lemvo/codex/` で実行します。

```bash
bash scripts/register-arxiv-mcp.sh
```

CLI を再起動し、arXiv ツールの読み込みを確認してください。

</details>

<a id="run-modes"></a>

## 実行モードを選ぶ

| モード | 実験の合間の動作 |
|---|---|
| **対話型** · `guided` | 許可した実験群は自動で進み、主要な段階の切り替え時に指示を待ちます。 |
| **自動** · `unattended` | 常駐コントローラーが実験結果を次の研究ステップへ渡します。新たな権限が必要な場合は承認を求めます。 |

<a id="concrete-tasks-compact-handoffs"></a>

`research-state.yaml` に進捗、`findings.md` に知見、`logs/experiments.jsonl` に測定値を記録します。登録済みジョブの終了はローカルプログラムが監視し、モデルに繰り返し問い合わせることはありません。モード変更は実行中のジョブと結果を保持したまま、次の安全な引き継ぎ時に反映されます。

<details>
<summary><strong>Linux で複数ターンにわたって実行する</strong></summary>

プロジェクトを初期化し、対話中の処理を終えます。tmux などの常駐端末でプロジェクトのディレクトリに移り、CLI を選んでコントローラーを一つ起動します。

```bash
ENGINE=codex  # codex | claude
RUN="$HOME/.$ENGINE/skills/research-orchestrator/templates/lemvo-run.sh"
bash "$RUN" supervise "$PWD" --engine "$ENGINE" --mode unattended
```

別の端末で同じディレクトリに移り、上と同じように `ENGINE` と `RUN` を設定してから、必要な操作を選びます。

| 操作 | コマンド |
|---|---|
| 状態を確認 | `bash "$RUN" status "$PWD"` |
| 次の引き継ぎで一時停止 | `bash "$RUN" switch "$PWD" guided` |
| 自動運転を再開 | `bash "$RUN" switch "$PWD" unattended` |
| 指示ファイルを送信 | `bash "$RUN" steer "$PWD" guidance.md` |

監視用の親プロセスが稼働中であれば、異常終了したコントローラーを復旧できます。ホストの再起動、認証の失効、利用枠の消尽時には手動操作が必要な場合があります。[復旧ガイド](codex/skills/research-orchestrator/references/runtime-recovery.md) · [タスクの引き継ぎ](claude/skills/research-orchestrator/references/work-units.md)

</details>

<a id="single-server-research-console"></a>
<a id="windows-decisions-ssh-experiments"></a>

**[サーバーコンソール](console/)** · SSH トンネル経由で、Linux ホスト一台の複数セッションとジョブを確認できます。**[Windows からの操作](desktop/)** · Windows の Codex から登録済みの SSH プロジェクトを管理します。実験の実行と記録の保存はサーバー側で行います。

<a id="commands"></a>
<a id="skills"></a>
<a id="114-research-skills"></a>
<a id="commands--core-skills-quick-reference"></a>

## 114 のスキルを探す

[Claude Code](claude/skills/) と [Codex CLI](codex/skills/) は共通のスキル名を使い、それぞれのツールと設定に合わせて実装しています。

<a id="make-every-experiment-answer-a-research-question"></a>

| タスク | スキルと資料 |
|---|---|
| 論文を読んで比較する | [調査](claude/skills/deep-research/SKILL.md) · [文献レビュー](claude/skills/literature-review/SKILL.md) |
| 手法を組み立てる | [論文から手法へ](claude/skills/shared-references/paper-to-method.md) · [根拠に基づく着想](claude/skills/shared-references/grounded-ideation.md) |
| 実装と実験 | [Experiment Forge](claude/skills/experiment-forge/SKILL.md) · [Autoresearch](claude/skills/autoresearch/SKILL.md) |
| 結果を解釈する | [Research Orchestrator](claude/skills/research-orchestrator/SKILL.md) · [研究方針の判断](codex/skills/research-orchestrator/references/macro-strategy.md) |

<a id="writing"></a>
<a id="paper-narrative-a-coherent-scientific-story"></a>

### 結果から論文へ

[Paper Narrative](claude/skills/paper-narrative/SKILL.md) で主張と裏付けとなる結果や図を対応付け、[Paper Production](claude/skills/paper-production/SKILL.md) で執筆、引用の確認、[投稿前の査読](claude/skills/pre-submission-reviewer/SKILL.md)を進めます。完成原稿を外部で採択論文と比較するには、別途設定と原稿送信への明示的な許可が必要です。評価点は原稿の改善にだけ使い、実験の継続には影響しません。

[スキル一覧](https://yichen-zju.github.io/lemvo/?lang=ja#skills) · [コマンド集（英語）](docs/USAGE.md) · [Claude 導入](claude/README.md) · [Codex 導入](codex/README.md)

<a id="license"></a>

## ライセンスと謝辞

Lemvo の独自部分は MIT ライセンスです。[Claude 版](claude/LICENSE)および [Codex 版](codex/LICENSE)を参照してください。第三者のコンポーネントにはそれぞれのライセンスが適用されます。同梱の [Academic Research Skills](codex/skills/academic-research-suite/ars/LICENSE)（Cheng-I Wu）は **CC BY-NC 4.0** で、非営利目的に限ります。

[autoresearch](https://github.com/karpathy/autoresearch)、[Feynman](https://github.com/Companion-Inc/feynman)、[AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs) に感謝します。Lens は [InsightPro](https://github.com/Einsia/InsightPro) の研究カードを、Peers は [P-Accept](https://github.com/mikutyan4/P-Accept) の目録とオプションの評価ツールを利用します。
