"""Site Foresight: Amber looks ahead on site. It tells the team the last day they can still fix a problem, what each
option costs, and what doing nothing costs, and puts a HOLD on covering work before unfinished work gets buried.

Three layers (docs/site-foresight/ARCHITECTURE.md):
1. simulator.py, a hand-written synthetic site (stand-in for company logs; also the ground truth for evaluation);
2. model.py, the learned world model (an ensemble of gradient-boosted transition models), trained by train.py;
3. planner.py, search inside the world model (rollout.py), MPC-style.
Around them: graph.py (depends_on / covers links and coverage), gate.py (HOLD / UNVERIFIED / CLEAR), extraction.py (the
only model call: candidate links from documents, validated by code), report.py, engine.py and cli.py.

The LLM extracts, code decides: no language model predicts, schedules, scores, costs or gates anything here.
"""
