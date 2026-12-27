<a id="lemvo"></a>
<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a> &nbsp;·&nbsp; <a href="README.ja.md">日本語</a> &nbsp;·&nbsp; <strong>한국어</strong></p>

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=ko"><picture><source media="(prefers-reduced-motion: reduce)" srcset="assets/lemvo-ko-still.svg"><img src="assets/lemvo-ko.svg" alt="Lemvo · Claude Code &amp; Codex CLI" width="100%"></picture></a></p>

<p align="center"><a href="#quickstart">시작하기</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=ko#walkthrough">연구 사례 ↗</a> &nbsp;·&nbsp; <a href="#research-tools">문헌 검색</a> &nbsp;·&nbsp; <a href="#run-modes">실행 모드</a> &nbsp;·&nbsp; <a href="#commands">스킬</a> &nbsp;·&nbsp; <a href="https://yichen-zju.github.io/lemvo/?lang=ko">웹사이트 ↗</a></p>

**Lemvo 4.1은 Claude Code와 Codex CLI에서 쓰는 AI 연구 도우미입니다.** 질문이나 논문, 진행 중인 프로젝트로 시작하세요. 안쪽 루프는 코드를 작성하고 대조 실험을 진행합니다. 바깥쪽 루프는 새 결과를 설명할 수 있는 가설과 다음 실험을 검토합니다.

[연구가 진화하는 과정 체험하기](https://yichen-zju.github.io/lemvo/?lang=ko#evolution) · [시작하기](#quickstart) · [설정 안내서(영어)](docs/USAGE.md#lens-4) · [변경 기록](CHANGELOG.md)

## 이번 연구의 발견을 다음 연구의 출발점으로

**이미지 분류 실험에서 얻은 경험이 새소리 연구에 어떻게 도움이 될까요?** 같은 새 사진에서 배경을 눈밭에서 숲으로 바꾸자 모델의 판단이 달라졌다고 가정해 보세요. 판별 대상은 그대로 두고 배경만 바꿔도 모델이 같은 답을 낼까요?

**Lens**는 [공유를 허용한 경험](codex/skills/research-orchestrator/references/lens-experience.md)을 바탕으로 같은 새소리에 각각 바람 소리와 빗소리를 섞는 실험을 설계할 수 있습니다. **Peers**가 비교할 선행 연구를 찾고 **Orchestrator**가 결과에 따라 다음 단계를 정합니다. 판단이 달라지면 여러 배경에서 일관된 예측을 하도록 학습합니다. 판단이 그대로라면 배경음을 고정하고 비슷한 울음소리를 구별할 수 있는지 살펴봅니다.

[결과를 바꿔 다음 실험 확인하기 ↗](https://yichen-zju.github.io/lemvo/?lang=ko#evolution)　연구 설계 예시입니다. 프로젝트 간 경험 공유는 기본적으로 꺼져 있으며 허용된 자료만 검색합니다.

<a id="example"></a>
<a id="one-workflow-two-nested-loops"></a>

## 결과에 따라 다음 실험은 어떻게 달라질까요?

| 연구 설계 예시 | 첫 번째 비교 | 다음 단계 |
|---|---|---|
| [멀티모달 모델이 사후 학습으로 이미지를 더 잘 이해할까?](https://yichen-zju.github.io/lemvo/?lang=ko#post-training) | 학습 전후에 이미지를 보여 준 경우와 가린 경우를 비교합니다. | 두 경우 모두 개선되면 질문은 그대로 두고 답을 바꾸는 시각적 단서만 바꿉니다. |
| [Visual OPD가 추론을 개선했을까, 답을 더 일찍 마치게 했을까?](https://yichen-zju.github.io/lemvo/?lang=ko#visual-opd) | 생성 예산을 고정하고 완답률과 양쪽 모두 완답한 문항의 정확도를 비교합니다. | 주된 변화가 완답률이라면 종료 신호와 내용 피드백을 분리합니다. |

<details>
<summary><strong>CPU 재현 예제 · 흐릿한 손글씨 숫자</strong></summary>

[Codex로 진행한 실험](demonstration/example/)에서는 흐릿한 손글씨 숫자를 얼마나 정확하게 읽을 수 있는지 살펴봤습니다. 평가할 때와 같은 강도로 흐리게 만든 예시를 학습에 넣자 개발 세트 정확도가 **91.76%에서 98.04%**로 올랐습니다.

**예상보다 더 흐릿한 이미지라면 어떨까요?** 같은 모델의 정확도가 **91.63%**까지 떨어졌습니다. 두 가지 강도를 섞어 학습한 모델은 원래 조건에서는 조금 뒤졌지만, 더 흐릿한 조건에서 **96.99%**를 기록해 세 조건의 평균에서도 앞섰습니다.

<p align="center"><a href="demonstration/example/"><img src="assets/digits-ko.svg" alt="강한 흐림 조건에서 한 가지 강도로 학습한 모델은 91.63%, 여러 강도로 학습한 모델은 96.99%를 기록했습니다. 독립 테스트 세트에서 선택한 모델은 기존 모델보다 오류가 63건 적었습니다." width="100%"></a></p>

Lemvo는 개발 세트 결과를 보고 두 번째 모델을 골랐습니다. σ = 0.8인 **독립 테스트 세트**에서 기존 모델의 정확도는 **90.26%**, 선택한 모델은 **93.77%**였습니다. 1,797건 중 오류가 **63건** 줄었습니다.

[실험 다시 보기](demonstration/example/) · [코드](demonstration/example/outer_trial.py) · [원본 결과](demonstration/example/results.json) · [그래프](demonstration/example/comparison.png) · [직접 실행하기](demonstration/)

<details>
<summary><strong>실험 설계와 개발 세트 결과 보기</strong></summary>

| 훈련 데이터 증강 방식 | σ = 0.5 | σ = 0.8 | σ = 1.1 | 평균 정확도 |
|---|---:|---:|---:|---:|
| 단일 강도 | **99.08%** | **98.04%** | 91.63% | 96.25% |
| 여러 강도 | 98.04% | 96.86% | **96.99%** | **97.30%** |

[실험 코드](demonstration/example/outer_trial.py)는 UCI 손글씨 숫자 데이터의 8×8 특징 격자에 가우시안 흐림을 적용하고 RBF 커널 SVM으로 분류합니다. 원래 학습 데이터에 단일 강도 모델은 σ = 0.8인 예시를, 다중 강도 모델은 σ = 0.4와 1.2인 예시를 추가해 학습량이 서로 다릅니다. 실제 카메라의 초점 흐림에도 효과가 있는지는 추가 검증이 필요합니다.

기록 재생은 모델을 호출하지 않습니다. 새 실험을 실시간으로 실행하면 설정한 Codex 계정을 사용합니다.

</details>

</details>

<a id="quickstart"></a>

## 내 연구 시작하기

CLI에 로그인하고 Linux 또는 WSL2의 Bash에서 **한 가지 방법**을 골라 실행하세요. 설치 프로그램은 교체할 파일을 먼저 백업합니다.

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

**연구 프로젝트 폴더**에서 `claude` 또는 `codex` 를 실행하고 원하는 연구를 일상적인 표현으로 설명하세요.

> 이미지가 흐려지면 손글씨 숫자 인식에 어떤 영향을 주는지 연구하고 싶어. 먼저 CPU에서 베이스라인을 측정하고, 흐림 정도가 달라져도 정확도를 유지하는 학습법을 찾아줘.

안내에 따라 `guided` 또는 `unattended` 를 선택합니다. 이미 구현한 코드가 있다면 경로와 비교 조건을 알려 주세요. 기존 연구는 원래 프로젝트 폴더를 열고 이전 결과부터 이어서 진행하도록 요청하면 됩니다.

<a id="core-capabilities"></a>

<details>
<summary><strong>논문이나 진행 중인 실험으로 시작하려면</strong></summary>

| 준비된 자료 | 첫 요청 예시 |
|---|---|
| 연구 주제 | 관련성이 높은 방법들을 비교해 줘. 연구마다 의견이 갈리는 부분 중 지금 가진 데이터로 검증할 수 있는 건 뭐야? |
| 논문 한 편 | 방법론을 읽고 검증 가능한 가정 하나를 골라서 구현의 어느 부분을 바꿔야 할지 보여 줘. |
| 실행 가능한 코드 | 베이스라인을 재현하고 내가 바꾼 내용의 효과를 같은 평가 조건에서 비교해 줘. |
| 진행 중인 실험 | 완료한 실험들을 비교해 줘. 다음 계획을 바꿀 만한 결과가 있어? |

</details>

<a id="research-tools"></a>
<a id="from-literature-to-an-actionable-idea"></a>

## 논문에서 검증할 질문 찾기

논문에서 손실 함수를 추가했더니 성능이 올랐다고 가정해 보세요. **새 손실 함수 덕분일까요, 학습 예시를 더 많이 봤기 때문일까요?** 가장 비슷한 방법을 찾아 학습 예시 수를 맞춘 뒤 효과를 비교합니다.

| [Lemvo Lens](codex/skills/research-orchestrator/templates/lemvo-lens.py) · 원리 찾기 | [Lemvo Peers](codex/skills/research-orchestrator/templates/lemvo-peers.py) · 비교 대상 찾기 |
|---|---|
| 최근 논문에서 방법이 작동하는 원리와 근거가 된 연구, 효과가 사라지는 조건을 살펴봅니다. | 로컬에 저장한 채택 논문 목록을 학회와 연도별로 검색해 베이스라인과 평가 조건을 정합니다. |

[연구 방식](docs/USAGE.md#lens-4) · 실험을 설계하기 전에 원문의 방법과 한계를 확인하세요. 비슷한 선행 연구를 비교 대상으로 삼아 아직 풀리지 않은 부분을 실험할 수 있습니다.

<details>
<summary><strong>프로젝트에서 Lens와 Peers 실행하기</strong></summary>

설치한 CLI에 맞는 경로를 선택하세요. 예시는 Codex 기준입니다.

```bash
T="$HOME/.codex/skills/research-orchestrator/templates"     # Codex CLI
# T="$HOME/.claude/skills/research-orchestrator/templates"  # Claude Code
```

Lens는 외부 서비스를 호출하므로 공개 가능한 영어 학술 검색어만 입력하세요. 채택 논문 검색에는 별도 [목록](https://github.com/mikutyan4/P-Accept/tree/main/data/presets)이 필요합니다. `manifest.json` 과 압축 데이터 파일이 있는 폴더를 `LEMVO_PEER_CATALOG_DIR` 로 지정하거나 해당 파일을 `~/.lemvo/peer-catalog/` 에 넣으세요.

```bash
python3 "$T/lemvo-lens.py" scout "handwritten digit recognition blur robustness" \
  --peers 5 --save literature/scout-initial.md
python3 "$T/lemvo-peers.py" search "handwritten digit recognition" \
  --venue CVPR --year 2025 --limit 5
```

두 번째 명령은 로컬에서 실행됩니다. 초록을 추가로 가져오는 기능을 켜면 외부 검색을 이용합니다. 서비스나 목록을 이용할 수 없을 때도 기존 자료와 실험 결과를 바탕으로 가설을 세울 수 있습니다.

</details>

<details>
<summary><strong>선택 사항인 arXiv MCP 원문 검색 설정</strong></summary>

[uv](https://docs.astral.sh/uv/getting-started/installation/)를 설치한 후 검색 서버를 설치합니다.

```bash
uv tool install arxiv-mcp-server
```

Claude Code에서는 필요에 따라 실행 파일 경로를 조정하세요.

```bash
claude mcp add --scope user arxiv -- "$HOME/.local/bin/arxiv-mcp-server"
```

Codex CLI에서는 한 번 로그인한 후 `lemvo/codex/` 에서 다음 명령을 실행하세요.

```bash
bash scripts/register-arxiv-mcp.sh
```

CLI를 다시 시작하고 arXiv 도구가 로드됐는지 확인합니다.

</details>

<a id="run-modes"></a>

## 다음 실험은 누가 결정할까요?

| 모드 | 실험 사이의 동작 |
|---|---|
| **반자동** · `guided` | 허용한 실험 묶음은 자동으로 실행하고 주요 단계가 바뀔 때 사용자의 의견을 기다립니다. |
| **자동** · `unattended` | 상주 컨트롤러가 완료된 결과를 다음 연구 단계에 전달합니다. 새로운 권한이 필요한 경우 승인을 요청합니다. |

<a id="concrete-tasks-compact-handoffs"></a>

프로젝트는 `research-state.yaml` 에 진행 상황을, `findings.md` 에 발견한 내용을, `logs/experiments.jsonl` 에 측정값을 기록합니다. 등록된 작업을 기다리는 동안 로컬 프로그램이 상태를 관찰하므로 모델을 반복 호출할 필요가 없습니다. 모드 변경은 실행 중인 작업과 기존 결과를 유지하면서 다음 안전한 인계 시점에 적용됩니다.

<details>
<summary><strong>Linux에서 여러 턴에 걸쳐 실행하기</strong></summary>

프로젝트를 초기화하고 현재 대화의 실행을 마칩니다. tmux처럼 연결을 끊어도 유지되는 터미널에서 프로젝트 폴더로 이동한 후 CLI를 선택하고 컨트롤러를 하나만 시작하세요.

```bash
ENGINE=codex  # codex | claude
RUN="$HOME/.$ENGINE/skills/research-orchestrator/templates/lemvo-run.sh"
bash "$RUN" supervise "$PWD" --engine "$ENGINE" --mode unattended
```

다른 터미널에서 같은 폴더로 이동하고 위와 동일하게 `ENGINE` 과 `RUN` 을 설정한 다음 필요한 명령을 선택하세요.

| 작업 | 명령 |
|---|---|
| 상태 확인 | `bash "$RUN" status "$PWD"` |
| 다음 인계 시 일시 정지 | `bash "$RUN" switch "$PWD" guided` |
| 자동 실행 재개 | `bash "$RUN" switch "$PWD" unattended` |
| 지시 파일 전달 | `bash "$RUN" steer "$PWD" guidance.md` |

감시를 담당하는 부모 프로세스가 살아 있는 동안에는 비정상 종료된 컨트롤러를 복구할 수 있습니다. 호스트 재부팅, 인증 만료, 계정 사용량 한도 도달 시에는 직접 조치해야 할 수 있습니다. [복구 안내](codex/skills/research-orchestrator/references/runtime-recovery.md) · [작업 인계](claude/skills/research-orchestrator/references/work-units.md)

</details>

<a id="single-server-research-console"></a>
<a id="windows-decisions-ssh-experiments"></a>

**[서버 콘솔](console/)** · SSH 터널을 통해 Linux 서버 한 대의 여러 세션과 작업을 관찰할 수 있습니다. **[Windows에서 작업 관리](desktop/)** · Windows의 Codex로 등록된 SSH 프로젝트를 관리합니다. 서버에서 실험을 실행하고 원본 기록을 보관합니다.

<a id="commands"></a>
<a id="skills"></a>
<a id="114-research-skills"></a>
<a id="commands--core-skills-quick-reference"></a>

## 연구에 맞게 스킬 115개 조합하기

[Claude Code](claude/skills/)와 [Codex CLI](codex/skills/)는 스킬 이름을 공유하며 각각의 도구와 설정에 맞게 동작합니다.

<a id="make-every-experiment-answer-a-research-question"></a>

| 작업 | 스킬과 참고 문서 |
|---|---|
| 논문 읽기와 비교 | [심층 조사](claude/skills/deep-research/SKILL.md) · [문헌 검토](claude/skills/literature-review/SKILL.md) |
| 방법 설계 | [논문에서 방법 도출하기](claude/skills/shared-references/paper-to-method.md) · [근거를 활용한 아이디어 구상](claude/skills/shared-references/grounded-ideation.md) |
| 구현과 실험 | [Experiment Forge](claude/skills/experiment-forge/SKILL.md) · [Autoresearch](claude/skills/autoresearch/SKILL.md) |
| 결과 해석 | [연구 총괄](claude/skills/research-orchestrator/SKILL.md) · [연구 방향 결정](codex/skills/research-orchestrator/references/macro-strategy.md) |

<a id="writing"></a>
<a id="paper-narrative-a-coherent-scientific-story"></a>

### 실험 결과로 논문에서 무엇을 주장할 수 있을까요?

[Paper Story](claude/skills/paper-story/SKILL.md)는 방법과 핵심 비교 결과를 바탕으로 논문의 주장을 정리합니다. 필요할 때 56편의 논문 사례를 로컬에서 검색할 수 있습니다.

[Paper Narrative](claude/skills/paper-narrative/SKILL.md)는 각 주장과 이를 뒷받침하는 결과나 그림을 연결합니다. [Paper Production](claude/skills/paper-production/SKILL.md)은 집필, 인용 확인, [투고 전 검토](claude/skills/pre-submission-reviewer/SKILL.md)를 조율합니다. 완성 원고와 채택 논문을 외부에서 비교하려면 별도 설정과 원고 전송에 대한 명시적 승인이 필요합니다. 검토 점수는 원고 수정에만 참고하며 실험 지속 여부에 영향을 주지 않습니다.

[스킬 목록](https://yichen-zju.github.io/lemvo/?lang=ko#skills) · [명령어 안내서(영어)](docs/USAGE.md) · [Claude 설치](claude/README.md) · [Codex 설치](codex/README.md)

<a id="license"></a>

## 라이선스와 감사의 글

Lemvo의 자체 제작 부분은 MIT 라이선스를 따릅니다. [Claude 버전](claude/LICENSE)과 [Codex 버전](codex/LICENSE)을 확인하세요. 외부 구성 요소에는 각각의 라이선스가 적용됩니다. 포함된 [Academic Research Skills](codex/skills/academic-research-suite/ars/LICENSE)(Cheng-I Wu)는 **CC BY-NC 4.0**에 따라 비상업적 목적으로만 사용할 수 있습니다.

[autoresearch](https://github.com/karpathy/autoresearch), [Feynman](https://github.com/Companion-Inc/feynman), [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs)에 감사드립니다. Lens는 [InsightPro](https://github.com/Einsia/InsightPro)의 연구 카드를 활용합니다. Peers는 [P-Accept](https://github.com/mikutyan4/P-Accept)의 논문 목록과 선택형 검토 도구를 사용합니다.

<p align="center"><a href="https://yichen-zju.github.io/lemvo/?lang=ko#workflow">연구 과정 살펴보기 ↗</a> &nbsp;·&nbsp; <a href="#lemvo">맨 위로</a></p>
