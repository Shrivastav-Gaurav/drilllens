from src.eval.compare import metrics_table, question_table

RUN = {"summary": {"n": 1, "recall@5": 1.0, "refusal_accuracy": 1.0, "citation_validity": 1.0,
                   "cost_usd_mean": 0.01, "latency_s_p50": 2.0, "latency_s_p95": 3.0},
       "results": [{"id": "q1", "expected_report_ids": ["B"], "retrieved_report_ids": ["A", "B"],
                    "refused": False}]}


def test_metrics_table_computes_mrr_for_runs_saved_before_the_metric():
    row = metrics_table([("old", RUN)]).splitlines()[-1]
    assert row.startswith("| old | 1 | 1.000 | 0.500 |")


def test_question_table_lists_retrieved_ids_and_scores():
    row = question_table([("old", RUN)], ["q1"]).splitlines()[-1]
    assert row == "| q1 | old | A, B | 1.00 | 0.50 | False |"
