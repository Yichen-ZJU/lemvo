# Live Lemvo teaching run

研究目标：
{{GOAL}}

这是一次面向演示的小型、真实科研流程。使用已经安装的 Lemvo：
先读取 {{SKILL_PATH}}，按任务选择紧凑的受托研究路线。
本次目标是展示怎样用证据改进方法；经典方法也可以使用，不要求写出原创论文，不增加多级审核。不要修改已经安装的技能和其他实验项目。

运行条件：本轮只用 CPU，数值计算线程为 1。实验解释器为 {{PYTHON}}。
争取约 5–10 分钟完成这个小型教学任务；若遇到外部服务/数据问题，如实记录并说明，不假装成功。
不要启动 GPU 任务、后台值守或另一个 Lemvo 控制器。只在当前新建目录写文件。
研究方法和源码由你现场生成，不运行预置示例的研究代码，不读取历史演示目录。

请完整推进到有可展示的成果：
1. 在线检索与任务相关的一两篇论文，阅读可获得的原文或官方摘要。保存 sources.json，记录标题、URL、实际阅读范围、对方法的具体启发。摘要阅读不得写成阅读全文。手写数字的可用来源：
https://www.microsoft.com/en-us/research/publication/best-practices-for-convolutional-neural-networks-applied-to-visual-document-analysis/
它是方法来源，不代表本轮复现了该论文。
2. 对默认手写数字课题，真实下载 UCI 数据：
https://archive.ics.uci.edu/static/public/80/optical+recognition+of+handwritten+digits.zip
保存 data/ 下的原始文件，保存 data-summary.json（来源、字节数、真实样本数）。
从 optdigits.tra 派生训练/开发集，optdigits.tes 仅用于选定方案后的最终评价。
注意这里是 8×8 汇总特征，模糊是对此特征的合成压力测试，不能直接当作相机照片结论。
其他课题选择适合的小型公开 CPU 数据，不强制使用上述数据。
3. 实际运行开发集基线，依据已经观察到的结果实施第一个改法。
4. 先运行、读取第一轮结果，再作外循环决策：当前问题是什么、下一步为何这样改？据此实施第二次小迭代。
不要在看到实验数字之前就把后续决策和结果写死在一个脚本里。负向迭代也有展示价值；开发集选方案，最后统一评价基线与选中方法。
5. 交付 results.json（可解析、指标有名称与单位）、findings.md（中文发现与范围）、comparison.png、examples.png、可复跑的源码。
图表用英文标签，避免服务器缺中文字体。指标、单位、数据划分、样本数和训练预算按实际情况披露；不编造统计显著性或新颖性。

页面观察当前目录 research-events.jsonl。每完成真实步骤，追加一行 UTF-8 JSON，例如：
{"stage":"literature","message":"检索并阅读了某论文的官方摘要，发现……","at":"2026-01-01T12:00:00Z","artifact":"sources.json"}
stage 可用 literature/data/baseline/inner/outer/results，inner 与 outer 可以反复出现。
每条时间用当前真实时间。启动、等待和完成请在 message 中分清；预测不是结果。
每次写 results.json 请写临时文件后原子 rename；不要让页面读到半个 JSON。
简短解释你正在做什么，持续推进到产物齐备。
