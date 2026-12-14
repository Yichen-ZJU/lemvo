window.LEMVO_EN = {
  "nav": [
    "How it works",
    "Case study",
    "Skills",
    "Install"
  ],
  "lang": "Language",
  "menu": "Menu",
  "skip": "Skip to content",
  "title": "Lemvo — AI research in two loops",
  "desc": "Lemvo connects literature, experiments and writing in Claude Code or Codex CLI. Run a study on your own compute, from the first question to a paper backed by evidence.",
  "eyebrow": "Open-source research agent",
  "line1": "AI research in",
  "line2": "two loops.",
  "sub": "Lemvo runs experiments, reads the results and decides what to try next. Start with a question in Claude Code or Codex CLI.",
  "start": "Get started",
  "watch": "Replay a study",
  "figure": [
    "Inner loop",
    "Outer loop"
  ],
  "motion": [
    "Pause animation",
    "Play animation"
  ],
  "figalt": "Two interlocking paths. Experiments test a method, and reflection updates the research question.",
  "bar": [
    "research skills",
    "CLI engines",
    "run modes",
    "shared project history"
  ],
  "process": "Research workflow",
  "processTitle": "From question to evidence.",
  "processDesc": "Begin with a research direction, a paper, working code or an unfinished experiment. Lemvo picks up from what you have.",
  "steps": [
    [
      "Find the opening",
      "Lemvo Lens",
      "Search recent papers and pull out mechanisms, failure cases and assumptions. Compare the closest methods with your own observations to find a question worth testing.",
      "Use public search terms. External sources may be unavailable."
    ],
    [
      "Choose the comparison",
      "Lemvo Peers",
      "Locate accepted papers by topic, venue and year. Read the method and limitations of the closest work to choose a fair baseline and a change you can implement.",
      "Local search uses an optional catalog. Abstract lookup is online."
    ],
    [
      "Run the inner loop",
      "Autoresearch",
      "Start with existing code or build a runnable experiment with Experiment Forge. Change the method, compare results under the same conditions and keep or revert the change.",
      "Registered jobs can wait locally without repeated model calls."
    ],
    [
      "Rethink the question",
      "Research Orchestrator",
      "The outer loop weighs new evidence against the original goal. A result can justify a stronger test, suggest a different mechanism or narrow the claim to what the data supports.",
      "A failed variant stays attached to the conditions that produced it."
    ],
    [
      "Write from the record",
      "Paper Production",
      "Turn comparisons into figures and a manuscript. Trace each claim to completed runs, identify missing controls and bring open questions back into the loop.",
      "External manuscript review is optional and requires authorization."
    ]
  ],
  "viewSkill": "View source",
  "study": "Case study",
  "studyTitle": "What if the image gets blurrier?",
  "studyDesc": "Follow a recorded Codex run on handwritten digits. This interactive replay uses saved measurements and makes no model calls.",
  "studySteps": [
    [
      "Question",
      "Can a classifier trained on sharp digits read blurred ones?",
      "The agent starts with 8 × 8 digit features from UCI. It reserves the official test set and trains an RBF SVM."
    ],
    [
      "Inner loop",
      "Training at the target blur helps.",
      "Adding examples at σ = 0.8 raises development accuracy from 91.76% to 98.04% at that strength. What if the blur changes?"
    ],
    [
      "Outer loop",
      "One setting wins. Another travels better.",
      "The agent checks three blur strengths. Single-strength training wins at σ = 0.8, but training at two strengths gives the best average. Select a column to compare."
    ],
    [
      "Result",
      "63 fewer errors on 1,797 test cases.",
      "At σ = 0.8, the selected model reaches 93.77% against the clean-trained baseline of 90.26%. This test covers synthetic blur on one dataset. Camera blur remains untested."
    ]
  ],
  "dev": "Development",
  "test": "Held-out test",
  "clean": "Original",
  "blur": "Simulated blur",
  "sample": "Illustrative feature grid",
  "baseline": "Baseline",
  "single": "Single strength",
  "multi": "Two strengths",
  "avg": "Mean",
  "acc": "Accuracy",
  "next": "Next step",
  "restart": "Replay",
  "run": "View run files",
  "demo": "Run the demo",
  "mode": "Control",
  "modeTitle": "Decide when to step in.",
  "modeText": "Switch modes at a safe handoff. Both use the same project state, findings and experiment log.",
  "modes": [
    [
      "Guided",
      "Review the direction at key decisions. Authorized batches can finish while you are away."
    ],
    [
      "Unattended",
      "The Linux controller continues across turns, waits for jobs and resumes on results. New permissions still require your approval."
    ]
  ],
  "console": "Server console",
  "windows": "Windows dispatch",
  "library": "Skill library",
  "skillsTitle": "114 skills, one workflow.",
  "skillsDesc": "Search by skill or browse by topic. Choose your CLI to open its implementation on GitHub.",
  "search": "Find a skill",
  "all": "All topics",
  "show": "Show all",
  "less": "Show fewer",
  "none": "No matching skills. Try a different term.",
  "clear": "Clear search",
  "match": "matches",
  "source": "Source snapshot",
  "setup": "Quickstart",
  "setupTitle": "Start with a question.",
  "setupText": "Sign in to your chosen CLI. Run the installer in Bash on Linux or WSL2. It backs up matching files before installing skills and user-level instructions.",
  "copy": "Copy",
  "copied": "Copied",
  "copyFail": "Select the commands to copy",
  "say": "Open your CLI in the project and ask",
  "prompt": "I want to study how blur affects digit recognition. Start with a baseline and find a training change that works across different blur strengths.",
  "long": "Run across turns on Linux",
  "longText": "Initialize the project, finish the interactive turn, then run one controller from the project directory in a persistent terminal such as tmux. Installation alone leaves the controller off.",
  "guide": "Read the guide",
  "optional": "Optional retrieval tools",
  "optionalText": "Lens uses external services. Peers can search a local catalog of accepted papers. See the guide for catalog setup, full-text access and data sharing.",
  "footer": "Project & credits",
  "top": "Back to top",
  "replayTag": "Recorded run",
  "studyChart": "Accuracy comparison by blur strength",
  "explain": "How to use",
  "check": "Selected",
  "control": "Run modes",
  "sourcelabel": "Sources & acknowledgements",
  "demolabel": "Illustration",
  "change": "Choose an engine",
  "share": "Link to this language"
};
