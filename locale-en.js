window.LEMVO_EN = {
  "nav": [
    "Research engine",
    "Case studies",
    "Run modes",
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
  "sub": "Give Lemvo a question in Claude Code or Codex CLI. It finds methods in papers, runs experiments on your hardware and uses the results to decide what to try next.",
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
  "modeTitle": "Choose when to step in.",
  "modeText": "Switch at a handoff and keep your results, project history and running jobs.",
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
  "control": "How to run",
  "sourcelabel": "Sources & acknowledgements",
  "change": "Choose an engine",
  "engineNav": "Explore the research engine",
  "modules": [
    [
      "Plan and run experiments",
      "One question, two loops.",
      "Give Orchestrator a problem, a paper or a project in progress. The inner loop changes the code and measures the effect. The outer loop looks at what changed and decides whether to refine the method, test another explanation or write up the evidence.",
      "Does post-training make a model rely more on the image? Compare answers to the same questions with and without the image.",
      [
        "Research question",
        "Experiment",
        "Next idea"
      ]
    ],
    [
      "Find mechanisms in papers",
      "Borrow a mechanism from a paper.",
      "Lemvo Lens searches papers and research cards for how a method works and where it breaks. It can bring in an idea from another field and point you back to the source.",
      "Borrow a counterfactual test. Keep the question and background fixed. Change only the visual cue that determines the answer.",
      [
        "Papers",
        "Mechanism",
        "New test"
      ]
    ],
    [
      "Choose a fair comparison",
      "Find the right baseline.",
      "Lemvo Peers searches a local catalog of accepted papers by venue, year and topic. Compare the closest studies to find a stronger baseline or spot a missing control.",
      "When comparing distillation methods, match the length limit and answer extraction first. Then ask whether the student actually reasons better.",
      [
        "Related work",
        "Conditions",
        "Baseline"
      ]
    ]
  ],
  "exampleLabel": "Example",
  "readSource": "View source",
  "caseLink": "See the study design",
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
  "by": [
    "Look for alternative explanations in papers",
    "Check how related work sets up the test",
    "Compare both explanations under one protocol",
    "Turn the new hypothesis into an experiment"
  ],
  "opdPrompt": "I want to study visual on-policy distillation (OPD). Does the student reason more accurately, or does it control the length of its answers better? Find related work and design an experiment that can tell the two apart."
};
