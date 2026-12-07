"""Benchmark & evaluation (owner: bench). See CONTRACT.md §7 and HANDOFF.md.

- ``python -m app.eval.validate_questions``  check benchmark/questions.jsonl + fewshot_seed.jsonl
- ``python -m app.eval.run_benchmark``       run the AI engine on the benchmark, write results
- ``python -m app.eval.compare``             comparative study (spec §6.4 ablations)
"""
