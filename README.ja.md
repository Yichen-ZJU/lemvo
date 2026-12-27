<a id="lemvo"></a>
<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a> &nbsp;·&nbsp; <strong>日本語</strong> &nbsp;·&nbsp; <a href="README.ko.md">한국어</a></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=ja"><picture><source media="(prefers-reduced-motion: reduce)" srcset="assets/lemvo-ja-still.svg"><img src="assets/lemvo-ja.svg" alt="Lemvo · Claude Code &amp; Codex CLI" width="100%"></picture></a></p>

<p align="center"><a href="#quickstart">始め方</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=ja#walkthrough">研究事例 ↗</a> &nbsp;·&nbsp; <a href="#research-tools">文献検索</a> &nbsp;·&nbsp; <a href="#run-modes">実行モード</a> &nbsp;·&nbsp; <a href="#commands">スキル</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=ja">公式サイト ↗</a></p>

**Lemvo 4.1 は Claude Code と Codex CLI で使える研究支援 AI です。** 問い、論文、進行中のプロジェクトから始められます。内側のループで実装と比較実験を進め、外側のループで結果を説明できる仮説と次の一手を考えます。

[研究が進化する過程を体験](https://yichen-zju.github.io/lemvo/?lang=ja#evolution) · [はじめる](#quickstart) · [設定ガイド（英語）](docs/USAGE.md#lens-4) · [更新履歴](CHANGELOG.md)

## ひとつの発見を、次の研究の出発点に

**画像認識の実験を、鳥の鳴き声の研究に生かすには？** 同じ鳥の画像で背景を雪原から森に変えると、モデルの判定が変わったとします。対象を変えずに背景だけを変えても、同じ答えが返ってくるか。この問いは別の研究でも役立ちます。

**Lens** は[共有を許可した知見](codex/skills/research-orchestrator/references/lens-experience.md)をもとに、同じ鳴き声に風音と雨音をそれぞれ重ねる実験を考えます。**Peers** が比較できる先行研究を探し、**Orchestrator** が結果を見て次の一手を決めます。判定が変われば背景音によらず答えが一致するように学習し、変わらなければ同じ背景音の中で似た鳴き声を聞き分けられるか調べます。

[結果を切り替えて次の実験を見る ↗](https://yichen-zju.github.io/lemvo/?lang=ja#evolution)　研究の進め方を示す例です。プロジェクト間の共有は初期設定では無効で、許可された内容だけが対象です。

<a id="example"></a>
<a id="one-workflow-two-nested-loops"></a>

## 結果が次の実験をどう変えるか

| 研究設計の例 | 最初の比較 | 次の一手 |
|---|---|---|
| [マルチモーダルモデルの事後学習で画像の理解が深まったか](https://yichen-zju.github.io/lemvo/?lang=ja#post-training) | 学習前後に画像ありと画像なしで比較する。 | 両方とも改善したら、質問を固定し、答えを左右する画像の手がかりだけを変える。 |
| [Visual OPD で推論が改善したのか、回答が早く終わったのか](https://yichen-zju.github.io/lemvo/?lang=ja#visual-opd) | 生成予算を固定し、完答率と両者が完答した問題の正解率を比較する。 | 主な変化が完答率なら、終了と内容に関する教師信号を分ける。 |

<details>
<summary><strong>CPU で再現できる例 · ぼけた手書き数字</strong></summary>

[Codex で実際に行った実験](demonstration/example/)では、ぼけた手書き数字を識別できるか調べました。評価時と同じ強さのぼけを加えた例で学習すると、開発セットの正解率が **91.76% から 98.04%** に上がりました。

**想定より強くぼけたらどうなるでしょうか。** 同じモデルの正解率は **91.63%** まで下がりました。そこで、二つの強度を組み合わせて学習しました。元の条件では少し劣るものの、強いぼけでは **96.99%** に達し、三段階の平均でも上回りました。

<p align="center"><a href="demonstration/example/"><img src="assets/digits-ja.svg" alt="強いぼけでの正解率は単一強度が 91.63%、複数強度が 96.99%。独立したテストセットでは元のモデルより誤りが 63 件減りました。" width="100%"></a></p>

Lemvo は開発セットでの成績から後者を選びました。σ = 0.8 の **独立したテストセット** で元のモデルは **90.26%**、選んだモデルは **93.77%** を記録し、1,797 件中の誤りが **63 件** 減りました。

[実験を再生](demonstration/example/) · [コード](demonstration/example/outer_trial.py) · [測定結果](demonstration/example/results.json) · [グラフ](demonstration/example/comparison.png) · [自分で実行](demonstration/)

<details>
<summary><strong>実験条件と開発セットの全結果</strong></summary>

| 学習時のデータ拡張 | σ = 0.5 | σ = 0.8 | σ = 1.1 | 平均正解率 |
|---|---:|---:|---:|---:|
| 強さを固定 | **99.08%** | **98.04%** | 91.63% | 96.25% |
| 複数の強さ | 98.04% | 96.86% | **96.99%** | **97.30%** |

[実験コード](demonstration/example/outer_trial.py)では UCI 手書き数字の 8×8 特徴量にガウスぼかしをかけ、RBF カーネルの SVM で分類しました。元の学習例に、単一強度では σ = 0.8、複数強度では σ = 0.4 と 1.2 の例を加えたため、学習例の総数は異なります。実際のカメラのピンぼけでも同じ効果が得られるかは未検証です。

記録の再生にモデル呼び出しは不要です。新しいライブ実験には設定済みの Codex アカウントを使います。

</details>

</details>

<a id="quickstart"></a>

## 自分の研究を始める

CLI にログインしてから、Linux または WSL2 の Bash で **どちらか一方** を実行します。置き換えるファイルはインストール前にバックアップされます。

**[Claude Code](claude/README.md)**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/claude
bash install.sh
```

**[Codex CLI](codex/README.md)**

```bash
git clone https://github.com/Yichen-ZJU/lemvo.git
cd lemvo/codex
bash setup.sh install
```

**研究プロジェクトのディレクトリ**で `claude` または `codex` を起動し、研究したいことを普段の言葉で伝えます。

> 画像のぼけが手書き数字の認識に与える影響を調べたい。まず CPU でベースラインを測り、ぼけの強さが変わっても精度を維持できる学習方法を探してほしい。

案内に従って `guided` か `unattended` を選びます。既存の実装があればパスと比較したい条件を伝えます。研究を再開するには、元のディレクトリを開いて結果の続きを依頼します。

<a id="core-capabilities"></a>

<details>
<summary><strong>論文や途中まで進んだ実験から始めるには</strong></summary>

| 手元にあるもの | 依頼の例 |
|---|---|
| 研究テーマ | 関連の深い手法を比べて、手元のデータで検証できる見解の違いを探して。 |
| 論文 | 手法を読み、検証可能な仮定を一つ挙げて、実装のどこを変えるか示して。 |
| 動くコード | ベースラインを再現し、同じ評価条件で変更の効果を比較して。 |
| 途中の実験 | 終了した実験を比較して、次の計画を変えるだけの発見があるか調べて。 |

</details>

<a id="research-tools"></a>
<a id="from-literature-to-an-actionable-idea"></a>

## 論文から検証可能な問いを引き出す

ある論文で、損失関数を追加すると精度が上がったとします。**損失関数が効いたのか、学習例が増えたためなのか。** 最も近い手法を探し、学習例の数をそろえて効果を切り分けます。

| [Lemvo Lens](codex/skills/research-orchestrator/templates/lemvo-lens.py) · 仕組みを探る | [Lemvo Peers](codex/skills/research-orchestrator/templates/lemvo-peers.py) · 比較対象を選ぶ |
|---|---|
| 最近の論文を調べ、手法が働く仕組み、根拠となる研究、効果が出ない条件をたどります。 | 手元の採択論文リストを会議と年で検索し、比較するベースラインと評価条件を選びます。 |

[研究の進め方](docs/USAGE.md#lens-4) · 実験を決める前に原論文の手法と限界を確認しましょう。近い先行研究は比較対象にして、未解決の部分を検証できます。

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

## 次の実験は誰が決める？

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

## 115 のスキルを組み合わせる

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

### 実験結果から論文で何を主張できるか

[Paper Story](claude/skills/paper-story/SKILL.md) は手法と重要な比較から論文の主張を組み立てます。必要なときに 56 件の執筆例をローカルで検索できます。

[Paper Narrative](claude/skills/paper-narrative/SKILL.md) で主張と裏付けとなる結果や図を対応付け、[Paper Production](claude/skills/paper-production/SKILL.md) で執筆、引用の確認、[投稿前の査読](claude/skills/pre-submission-reviewer/SKILL.md)を進めます。完成原稿を外部で採択論文と比較するには、別途設定と原稿送信への明示的な許可が必要です。評価点は原稿の改善にだけ使い、実験の継続には影響しません。

[スキル一覧](https://yichen-zju.github.io/lemvo/?lang=ja#skills) · [コマンド集（英語）](docs/USAGE.md) · [Claude 導入](claude/README.md) · [Codex 導入](codex/README.md)

<a id="license"></a>

## ライセンスと謝辞

Lemvo の独自部分は MIT ライセンスです。[Claude 版](claude/LICENSE)および [Codex 版](codex/LICENSE)を参照してください。第三者のコンポーネントにはそれぞれのライセンスが適用されます。同梱の [Academic Research Skills](codex/skills/academic-research-suite/ars/LICENSE)（Cheng-I Wu）は **CC BY-NC 4.0** で、非営利目的に限ります。

[autoresearch](https://github.com/karpathy/autoresearch)、[Feynman](https://github.com/Companion-Inc/feynman)、[AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs) に感謝します。Lens は [InsightPro](https://github.com/Einsia/InsightPro) の研究カードを、Peers は [P-Accept](https://github.com/mikutyan4/P-Accept) の目録とオプションの評価ツールを利用します。

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=ja#workflow">研究の流れを見る ↗</a> &nbsp;·&nbsp; <a href="#lemvo">先頭へ</a></p>
