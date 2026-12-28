window.LEMVO_EN = {
  "loopSteps": [
    "Build → Test",
    "Interpret → Decide"
  ],
  "researchMap": [
    "Research map",
    "How do the loops work together?",
    "The inner loop tests changes. The outer loop uses the evidence to choose what to pursue. Select a role to explore.",
    "Next role",
    [
      "Research direction",
      "Which question is worth a run?",
      "The Orchestrator weighs the goal, evidence and available resources. It chooses an experiment that can distinguish competing explanations and revisits the plan when results arrive."
    ],
    [
      "Explore directions",
      "Turn a question into a method.",
      "Lens Discovery surveys the problem, drafts a testable change and checks it against related work. If the premise changes, it can reopen the question and keep the evidence."
    ],
    [
      "Refine methods",
      "What did this result change?",
      "Lens Evolution compares new results with earlier runs on the same branch. It uses the conditions where a method works or fails to suggest a change or a control that separates rival explanations."
    ],
    [
      "Compare prior work",
      "What would convince a peer?",
      "Peers surfaces closely related papers to help assess the contribution, identify strong baselines and find evidence still missing from the argument."
    ],
    [
      "Independent review",
      "Does the experiment explain the result?",
      "In a separate context, Supervisor checks selected code and results. When evidence conflicts or work stalls, it can flag a rival explanation or suggest a recovery. Orchestrator coordinates the next step."
    ],
    [
      "Run and recover",
      "Who waits during training?",
      "The controller tracks resources and jobs. While a job runs, code listens for events. When results arrive it gathers receipts, updates the record and wakes the research session. Saved state supports recovery."
    ]
  ],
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
  "title": "Lemvo 4.1.7 · AI research in two loops",
  "desc": "Give Claude Code or Codex CLI a research question. Lemvo builds on the literature, tests ideas against controls and brings in an independent Supervisor to spot blind spots. Lessons you choose to share can inform the next project.",
  "eyebrow": "v4.1.7 · Open-source research agent",
  "line1": "Run experiments.",
  "line2": "Refine the idea.",
  "sub": "Give Claude Code or Codex CLI a research question. Lemvo builds on the literature, tests ideas against controls and brings in an independent Supervisor to spot blind spots. Lessons you choose to share can inform the next project.",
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
  "studyDesc": "After training, a model might improve with or without images. What happens when the visual evidence changes but the question stays the same?",
  "studySteps": [
    [
      "Question",
      "Change one clue in the image.",
      "Keep the question, framing and background fixed. Swap a red apple for a green one. Count a pair as correct only if both answers are right. Which answer does the model prefer without the image?"
    ],
    [
      "Literature",
      "Find a comparison that separates the explanations.",
      "Use Lens to connect visual counterfactuals with work on language bias. Use Peers to find studies with similar models and training budgets. How do they rule out gains from seeing more examples?"
    ],
    [
      "Method",
      "Train on the relationship between images.",
      "Keep the question-answering loss and add a paired objective. For each image, the correct answer should score above the answer to its partner. Both images contribute to the same update."
    ],
    [
      "Controls",
      "Keep the data fixed. Change the loss.",
      "Train one model on the images independently and another with the added pair loss. Match training steps. On unseen pairs, measure joint accuracy alongside accuracy with images and with text alone."
    ],
    [
      "Interpret"
    ],
    [
      "Redesign"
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
  "opd": {
    "studyTitle": "Better reasoning or earlier stops?",
    "studyDesc": "In visual on-policy distillation, a teacher guides the student as it generates. A higher score could simply mean that more responses fit the length limit.",
    "studySteps": [
      [
        "Question",
        "Separate finishing from getting it right.",
        "Fix the token limit and answer extraction. Compare completion, overall accuracy and accuracy on questions both models finish. Fewer cutoffs alone cannot establish better reasoning."
      ],
      [
        "Literature",
        "What does a teacher convey at each step?",
        "Use Lens to compare objectives for length control and on-policy distillation. Use Peers to find studies with similar generation budgets. How do they score unfinished responses?"
      ],
      [
        "Method",
        "Split the teacher signal in two.",
        "At the same student prefix, first match the teacher’s probability of stopping. Remove the end token and renormalize the remaining probabilities to teach what to write if generation continues."
      ],
      [
        "Controls",
        "Switch off one signal at a time.",
        "Compare stop-only, content-only and full distillation with the same data and training budget. Keep the original student as a reference. Repeat at different generation limits."
      ],
      [
        "Interpret"
      ],
      [
        "Redesign"
      ]
    ],
    "scope": "Visual OPD · Illustrated study design",
    "notes": "How to read the comparison",
    "dataNote": "The paths illustrate a cutoff and a completed answer. Questions both models finish may be easier, so always compare performance on the complete set as well.",
    "studyNote": "This illustration shows a proposed experiment. No project data or model predictions are shown.",
    "diagramLabels": [
      [
        "Distillation",
        "Length control",
        "Token budget"
      ],
      [
        "Teacher",
        "Stop probability",
        "Content"
      ],
      [
        "Stop only",
        "Content only",
        "Full signal"
      ]
    ],
    "outcomes": [
      {
        "label": "More completions",
        "title": "Does the gain vanish with a longer budget?",
        "body": "If the original student catches up, earlier stopping may explain the gain. Check which short answers omitted repetition and which lost essential evidence.",
        "proposal": "Condition stopping on the remaining budget.",
        "method": "Feed the remaining length to a stopping head. Keep the content loss unchanged. Compare accuracy and generation cost with a fixed stopping weight across several length limits.",
        "nodes": [
          "Tokens left",
          "Stop head",
          "Quality & cost"
        ]
      },
      {
        "label": "Better content",
        "title": "Does the teacher use the image?",
        "body": "Keep the prefix fixed. Compare the teacher’s distribution with the original image and with a key region masked. Use random masks to check which changes are specific to the evidence.",
        "proposal": "Focus distillation on visually sensitive tokens.",
        "method": "Weight the content loss by the extra distribution shift under targeted versus random masking. Compare with uniform distillation at the same total weight on unseen images.",
        "nodes": [
          "Mask regions",
          "Token weights",
          "Transfer"
        ]
      },
      {
        "label": "Vision declines",
        "title": "Where do teacher and student disagree?",
        "body": "Inspect answers that the original student got right and the distilled model missed. At visually decisive steps, does the teacher favor an answer that could be guessed from text alone?",
        "proposal": "Preserve the student’s visual judgments.",
        "method": "Freeze the original student. Reduce imitation where the teacher ignores the image but the student distinguishes the pair. Compare with randomly skipping as many positions. Measure retention and new gains.",
        "nodes": [
          "Old student",
          "Selective loss",
          "Retention"
        ]
      }
    ],
    "initialPaths": [
      "Cut off",
      "Answered"
    ],
    "firstCaption": "Is finishing the same as reasoning?"
  },
  "opdPrompt": "I want to study visual on-policy distillation (OPD). Does the student reason more accurately, or does it control the length of its answers better? Find related work and design an experiment that can tell the two apart.",
  "strap": [
    "Coordinate the two loops",
    "Design from evidence",
    "Find comparable work"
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
  "litTitle": "Turn an idea into a testable method.",
  "litLead": "Lens works from the question and the measurements. Peers helps find the closest method and the conditions under which the two make different predictions.",
  "tools": [
    [
      "From papers to a testable method",
      "Discovery surveys the problem from several angles, sketches a method, then compares it with the closest work. Evolution revises the approach as results arrive. When an assumption breaks, Discovery can revisit the question with the evidence intact.",
      [
        "Explore",
        "Design",
        "Test and revise"
      ]
    ],
    [
      "Choose a revealing comparison",
      "Peers searches a local catalog of accepted papers. With methods and scope from the texts you have read, it helps identify shared assumptions, stronger baselines and missing evidence.",
      [
        "Find neighbors",
        "Read the source",
        "Pick a baseline"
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
      "Check each job in a batch. Keep completed results and track failures and missing outputs separately."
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
  "writingTitle": "Lead with the discovery.",
  "writingLead": "Paper Story connects your research question to the finding that changes how readers see it. Paper Production builds the argument, figures and manuscript around that evidence.",
  "paper": [
    [
      "Choose the decisive comparison",
      "Consider a competing explanation. Put the experiment that separates the two accounts in the main text and keep supporting analyses in proportion."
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
  ],
  "caseUI": [
    "Try an outcome",
    "See the next method",
    "Change outcome",
    "Illustration · Hypothetical results"
  ],
  "diagramLabels": [
    [
      "Image pairs",
      "Matched data",
      "Visual cue"
    ],
    [
      "Image pair",
      "Score gap",
      "Pair loss"
    ],
    [
      "Independent",
      "Paired",
      "Both correct"
    ]
  ],
  "outcomes": [
    {
      "label": "More correct pairs",
      "title": "Does the gain transfer beyond color?",
      "body": "Better scores on color swaps could reflect a narrow shortcut. Hold out a spatial relation and test whether answers track the movement of an object.",
      "proposal": "Train across visual relations.",
      "method": "Build pairs that differ in color, location or count. Hold out each relation in turn. Compare mixed and single-relation training on the held-out pairs, using equal amounts of data.",
      "nodes": [
        "Color pairs",
        "Mixed relations",
        "Held-out cues"
      ]
    },
    {
      "label": "Text only improves",
      "title": "Did training reinforce a favorite answer?",
      "body": "Group examples by the text-only model’s preferred answer. If errors persist when the image contradicts that preference, adding more of the same data could amplify the bias.",
      "proposal": "Weight pairs by the strength of the prior.",
      "method": "Freeze a text-only model. Upweight training pairs where it confidently prefers the wrong answer. Compare with randomly assigned weights on conflict cases and ordinary questions.",
      "nodes": [
        "Text prior",
        "Pair weights",
        "Conflict cases"
      ]
    },
    {
      "label": "Vision declines",
      "title": "Is the model reacting to irrelevant changes?",
      "body": "Replace the background while keeping the apple’s color fixed. If the answer changes, training exclusively on pairs with different answers may have taught the model to react to any edit.",
      "proposal": "Teach the model when to stay consistent.",
      "method": "Add same-answer pairs with different backgrounds and penalize disagreement. Compare against an equal amount of ordinary augmentation. Test both sensitivity to relevant edits and stability under irrelevant ones.",
      "nodes": [
        "New backdrop",
        "Consistency",
        "Stable answers"
      ]
    }
  ],
  "lab": {
    "link": "How research evolves",
    "tag": "Research that evolves",
    "heading": [
      "One discovery.",
      "A new starting point."
    ],
    "lead": "Lemvo revises a method as results come in. With your permission, it can also carry a useful question from one project into another.",
    "steps": [
      [
        "Notice a surprise",
        "A vision model sees the same bird against snow and then against trees. It changes its answer."
      ],
      [
        "Keep the useful comparison",
        "Hold the subject fixed and change only the background. Does the prediction still hold?"
      ],
      [
        "Try it on a new problem",
        "For a birdsong classifier, Lens can adapt the comparison. Keep the same call and replace the sound of wind with rain."
      ]
    ],
    "example": "Across projects",
    "illustration": "Interactive example",
    "labels": [
      "Bird images",
      "Bird calls"
    ],
    "question": "With rain in the background, the prediction…",
    "choices": [
      "Changes",
      "Stays the same"
    ],
    "next": "Next experiment",
    "responses": [
      [
        "Change the training objective",
        "Mix the same call with different backgrounds. Train for consistent predictions across the mixes, then test on sounds from unfamiliar environments."
      ],
      [
        "Test a different explanation",
        "This change had no effect. Keep the background fixed and swap in two similar calls from different species. Can the model pick up the difference?"
      ]
    ],
    "note": "Illustration only. Cross-project experience is off by default. Only approved material is eligible when enabled.",
    "guide": "Share experience",
    "more": "See the two loops"
  },
  "patrol": {
    "batchTitle": "Did every job finish when the script exited?",
    "label": "Independent review · Interactive example",
    "title": "What if the method wins for the wrong reason?",
    "lead": "As the researcher works, Supervisor can review key evidence in a separate context. Switch scenarios to see how its advice can change the next step.",
    "roles": [
      "Observation",
      "Supervisor · Independent view",
      "Orchestrator · Next step"
    ],
    "examples": [
      [
        "Ambiguous gain",
        "The new method beat the baseline. It also saw the training data twice.",
        "Could a second pass alone explain the gain?",
        "Give the baseline a second pass too. Match the number of updates and compare again."
      ],
      [
        "Incomplete batch",
        "The batch script exited successfully, but one control has no results.",
        "The job waited for a GPU until it timed out. Inference never started.",
        "Keep the completed runs. Confirm the original job exited, then rerun only the missing control on authorized resources."
      ]
    ]
  }
};
