window.LEMVO_EN = {
  "nav": [
    "Two loops",
    "Literature",
    "Studies",
    "Autonomy",
    "Writing",
    "Get started"
  ],
  "lang": "Language",
  "menu": "Menu",
  "skip": "Skip to content",
  "title": "Lemvo — AI research in two loops",
  "desc": "An open-source research agent for Claude Code and Codex CLI. Lemvo turns papers into experiments and uses the results to shape the next idea.",
  "eyebrow": "Open-source research agent",
  "line1": "Run experiments.",
  "line2": "Refine the idea.",
  "sub": "Leave an experiment running. Come back to a better question. Start with a paper, an idea or your own code in Claude Code or Codex CLI.",
  "start": "Get started",
  "watch": "Explore the studies",
  "figure": [
    "Inner loop",
    "Outer loop"
  ],
  "motion": [
    "Pause animation",
    "Play animation"
  ],
  "figalt": "Two moving loops. The inner loop tests a change. The outer loop uses the results to rethink the next experiment.",
  "studyTitle": "Did the model learn to see?",
  "studyDesc": "After post-training, the gap between answers with and without images can grow. Did the model get better at reading images, or worse at guessing from text?",
  "studySteps": [
    [
      "Question",
      "A good guess or a good look?",
      "Ask the model what color the apple is. It could say “red” without ever seeing the picture. How can we tell which clue it used?"
    ],
    [
      "With images",
      "Start with what improved.",
      "Give the model the same images and questions before and after post-training. Compare accuracy and look for questions it now answers correctly."
    ],
    [
      "Text only",
      "A wider gap can be misleading.",
      "Take away the images and repeat the comparison. If text-only accuracy falls, the gap grows even when accuracy with images stays exactly the same."
    ],
    [
      "Next test",
      "Change only the color.",
      "Keep the question, framing and background fixed. Swap the red apple for a green one. Does the answer follow the change more reliably after training?"
    ]
  ],
  "next": "Next",
  "restart": "Replay",
  "modeTitle": "Step in whenever you like.",
  "modeText": "Both modes share the same project. Switch at a safe handoff while training continues. Follow multiple sessions on a server or coordinate registered SSH projects from Windows.",
  "modes": [
    [
      "Guided",
      "Decide the direction at key handoffs. Lemvo finishes the experiments you have approved."
    ],
    [
      "Unattended",
      "A persistent Linux controller waits for jobs and resumes on results. It works within the scope you authorize."
    ]
  ],
  "console": "Server console",
  "windows": "Windows dispatch",
  "library": "Explore the skill library",
  "skillsDesc": "Choose a CLI and search by topic to open the corresponding implementation on GitHub.",
  "search": "Find a skill",
  "all": "All topics",
  "show": "Show all",
  "less": "Show fewer",
  "none": "No matching skills. Try a different term.",
  "match": "matches",
  "source": "Source snapshot",
  "setup": "Quickstart",
  "setupTitle": "Ask your first question.",
  "setupText": "Sign in to your chosen CLI. Run the installer in Bash on Linux or WSL2. It backs up matching files before installing skills and user-level instructions.",
  "copy": "Copy",
  "copied": "Copied",
  "copyFail": "Select the commands to copy",
  "say": "Open your CLI in the project and ask",
  "prompt": "I want to study how post-training affects a multimodal model’s use of images. Find the closest work and design a comparison that separates visual reasoning from guessing by text alone.",
  "long": "Run across turns on Linux",
  "longText": "Initialize the project, finish the interactive turn, then run one controller from the project directory in a persistent terminal such as tmux. Installation alone leaves the controller off.",
  "guide": "Read the guide",
  "optional": "Optional retrieval tools",
  "optionalText": "Lens sends public academic search terms to external services. Peers uses a separately installed local catalog of accepted papers. See the guide for setup and data sharing.",
  "top": "Back to top",
  "explain": "How to use",
  "sourcelabel": "Sources & acknowledgements",
  "change": "Choose an engine",
  "measure": [
    "The same question",
    "Image and question",
    "Question only",
    "Color change only"
  ],
  "parts": [
    "Original",
    "Control"
  ],
  "scope": "MLLM post-training · Illustrated study design",
  "history": "Study design",
  "proposal": "Proposed experiment",
  "notes": "How to read the comparison",
  "studyNote": "The apple illustrates the research question. No project data or model predictions are shown.",
  "dataNote": "The gap is accuracy with images minus accuracy without them. Inspect both changes separately, then test whether answers track the visual cue that matters.",
  "animation": "Play case study",
  "pauseCase": "Pause case study",
  "question": "What color is the apple?",
  "section": "Case studies",
  "pick": "Choose a study",
  "postLabel": "MLLM post-training",
  "opdLabel": "Visual OPD",
  "trainingPair": [
    "Before training",
    "After training"
  ],
  "opd": {
    "studyTitle": "Better reasoning or an earlier finish?",
    "studyDesc": "In visual on-policy distillation (OPD), a student generates its own reasoning and a teacher gives feedback along the way. What if the student simply finishes more often before the cutoff?",
    "studySteps": [
      [
        "Question",
        "An unfinished answer can look like a wrong one.",
        "Consider two responses to the same image. One runs out of room before the final answer. The other reaches it. A single score can hide the difference between reasoning and finishing on time."
      ],
      [
        "Fair test",
        "Give both models the same room to answer.",
        "Hold the images, questions, length limit and answer extraction fixed. Compare completion rates before and after distillation, then check accuracy on questions both models finished."
      ],
      [
        "Teacher signal",
        "What can a teacher teach?",
        "Take a prefix generated by the student. Separate the teacher’s probability of stopping from its preferences over what to write if the student continues."
      ],
      [
        "Next test",
        "Change just one kind of feedback.",
        "With matched training data and compute, teach stopping alone, content alone or both. Compare which feedback changes completion and which helps the student answer correctly."
      ]
    ],
    "measure": [
      "Same question, two responses",
      "Matched generation limits",
      "One prefix, two signals",
      "Compare training objectives"
    ],
    "diagrams": [
      [
        "Cut off",
        "Answered"
      ],
      [
        "Before OPD",
        "After OPD"
      ],
      [
        "When to stop",
        "What to say"
      ],
      [
        "Stopping only",
        "Content only",
        "Full OPD"
      ]
    ],
    "captions": [
      "Is finishing the same as reasoning?",
      "Completion and accuracy",
      "Stopping and content",
      "Which signal makes the difference?"
    ],
    "scope": "Visual OPD · Illustrated study design",
    "notes": "How to read the comparison",
    "dataNote": "The paths illustrate a cutoff and a completed answer. Questions both models finish may be easier, so always compare performance on the complete set as well.",
    "studyNote": "This illustration shows a proposed experiment. No project data or model predictions are shown."
  },
  "opdPrompt": "I want to study visual on-policy distillation (OPD). Does the student reason more accurately, or does it control the length of its answers better? Find related work and design an experiment that can tell the two apart.",
  "strap": [
    "Coordinate the two loops",
    "Find mechanisms in papers",
    "Compare with accepted work"
  ],
  "overview": "One project, two decisions.",
  "lead": "Orchestrator starts with your question, code and existing results. It chooses a route, sends a concrete task to the inner loop and brings the evidence back to the outer loop.",
  "loops": [
    [
      "Inner loop",
      "Did the change work?",
      "Reproduce the baseline and test a change under the same conditions. Compare performance and cost before keeping or reverting it."
    ],
    [
      "Outer loop",
      "What did we learn?",
      "Weigh the original hypothesis against other explanations. Refine the method, test it more broadly or change course. A failure stays tied to the conditions that produced it."
    ]
  ],
  "routeTitle": "Where are you starting?",
  "routes": [
    [
      "A question",
      "Find the disagreement.",
      "Compare nearby work, develop competing explanations and choose a question an experiment can settle.",
      "Hypotheses and a test that separates them"
    ],
    [
      "A paper",
      "Find a change you can implement.",
      "Read the method, experiments and relevant code. Trace how inputs and feedback shape the decision, then turn a key assumption into a concrete change.",
      "An edit, a comparison and a prediction"
    ],
    [
      "A codebase",
      "Build on what runs.",
      "Reproduce the baseline using the original entry point. Keep the same data split and evaluation, then test the change inside your existing project.",
      "A reproducible baseline and a comparable candidate"
    ],
    [
      "Prior results",
      "Continue an existing project.",
      "Read the record of what finished, what’s running and what remains open. Pick up at the gap that matters most to your conclusion.",
      "Findings so far and the next research task"
    ]
  ],
  "delivers": "What you get",
  "literature": "Literature and ideation",
  "litTitle": "How it works. How it compares.",
  "litLead": "Read the nearest work for what it establishes and which assumptions still need a test.",
  "tools": [
    [
      "Find the mechanism",
      "Lens searches recent papers and structured research cards for related methods within and across fields. Source links let you check why a method might work, where it was tested and where it falls short.",
      [
        "Paper search",
        "Mechanisms and limits",
        "Sources"
      ]
    ],
    [
      "Choose a fair comparison",
      "Peers ranks papers from a local catalog of accepted work by relevance, with filters for venue and year. Use it offline to select baselines and align evaluation conditions. Full manuscript comparison requires separate setup and permission.",
      [
        "Accepted papers",
        "Relevance ranking",
        "Peer comparison"
      ]
    ]
  ],
  "method": "From paper to method",
  "experiment": "Experiment design",
  "experimentTitle": "Change the method. Keep the test.",
  "experimentLead": "Run a self-contained experiment or work in the repository you already use. Both routes preserve what changed, how it was tested and why it was kept.",
  "forge": "Package the goal, data split, scoring function and run instructions together. Specify what can change and what keeps comparisons fair.",
  "auto": "Change the implementation, run a comparison and weigh quality against cost. Keep useful changes or revert the code while preserving the result.",
  "notebook": "Experiment package",
  "files": [
    [
      "Evaluation",
      "Data split, metrics and scoring"
    ],
    [
      "Method",
      "Training, inference and model design"
    ],
    [
      "Protocol",
      "Goal, constraints and run commands"
    ],
    [
      "Results",
      "Configuration, observations and decisions"
    ]
  ],
  "fileTags": [
    "Fixed",
    "Editable",
    "Run",
    "Record"
  ],
  "continuity": "Continuous research",
  "continueTitle": "A project that outlasts a session.",
  "continueLead": "Run the persistent controller on Linux. Tasks, results and decisions live in your project directory, so a new session can pick up where the last one left off.",
  "events": [
    [
      "Dispatch",
      "Give the agent one concrete objective, relevant files and the evidence so far."
    ],
    [
      "Wait quietly",
      "A local process watches registered background jobs. The model can sit out routine log checks."
    ],
    [
      "Collect results",
      "When a job finishes or fails, return its outcome alongside the task that produced it."
    ],
    [
      "Pick up the thread",
      "Carry progress, findings and experimental conditions forward into the next turn."
    ]
  ],
  "memoryTitle": "The record stays with your project.",
  "memory": [
    "Project state and next action",
    "Findings and their scope",
    "Configurations and measurements"
  ],
  "writing": "From experiments to a paper",
  "writingTitle": "Which experiment backs that claim?",
  "writingLead": "Lemvo connects the argument to figures and experiment records. A gap in the draft can become the next question to test.",
  "paper": [
    [
      "Shape the argument",
      "Choose a narrative that fits the contribution and order the sections and figures around it."
    ],
    [
      "Connect claims to evidence",
      "Separate observations from explanations. Link key claims to experiments, analyses or proofs."
    ],
    [
      "Bring open questions back",
      "Check citations, review the draft and turn unresolved alternatives into targeted analyses or new controls."
    ]
  ],
  "paperLabels": [
    "Claim",
    "Figure",
    "Run record"
  ],
  "paperLinks": [
    "Narrative",
    "Paper production",
    "Pre-submission review"
  ],
  "protocol": "Orchestrator guide",
  "handoff": "Task handoff",
  "recovery": "Recovery guide",
  "nextRoute": "Choose a starting point",
  "shell": "User guide",
  "extra": [
    "Related work is a starting point",
    "Start from the closest implementation. Identify an assumption you can change, design a test that separates competing explanations and keep the original method as a direct comparison."
  ],
  "checks": [
    [
      "Compare what actually ran",
      "Distinguish requested settings from the configuration that took effect. Keep differences in splits, metrics and compute visible when interpreting results."
    ],
    [
      "Learn from a failed run",
      "Separate implementation errors and measurement issues from limits of the method. Reverting the code keeps the observation available for the next experiment."
    ]
  ],
  "art": [
    "Hypothesis",
    "Change",
    "Test",
    "Decision"
  ],
  "forkLabel": "Outer loop · Research decisions",
  "forkTitle": "The score can stand still while the research moves on.",
  "forkIntro": "In open research, a plan can change. Orchestrator weighs new results against the original question. Here are a few paths the work can take.",
  "forks": [
    [
      "Same quality, lower cost",
      "Measure efficiency again at matched quality on the same hardware."
    ],
    [
      "Same average, different errors",
      "Compare cases that improved with those that regressed to find when the method works."
    ],
    [
      "A stronger baseline closes the gap",
      "Keep useful components and design a test that separates competing explanations."
    ],
    [
      "The finding holds up",
      "Broaden the test or build the paper around the evidence already in hand."
    ]
  ]
};
